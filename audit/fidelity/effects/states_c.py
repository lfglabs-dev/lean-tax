"""State income tax vs PolicyEngine: MN, MO, MS, MT, ND, NE, NJ, NM.

Each effect computes one piece of the exact statute (or of the oracle's departure from it) from the law and the
case. Where several pieces interact (an exclusion that changes the base of a later percentage or floor), each
effect evaluates its own piece at the statutory values of the others, so that the set of effects that applies to
a case adds up to the statutory computation.
"""
from __future__ import annotations

import math
from fractions import Fraction as F
from pathlib import Path

from fidelity.harness import sched
from fidelity.effects import effect
from fidelity.effects.premium import model_premium, pe_premiums

PEOPLE = ("jack", "jill")
ROOT = Path(__file__).resolve().parents[3]


# ---------------------------------------------------------------- shared helpers

def _tss_pp(x) -> dict:
    """Taxable Social Security per spouse, in proportion to each spouse's benefits (the allocation rule of the
    MO-1040 AGI worksheet; any proportional rule gives the same totals)."""
    t = x.o["taxable_social_security"]
    return {p: (t * x.ss_pp[p] / x.ss if x.ss else F(0)) for p in PEOPLE}


def _fagi_pp(x) -> dict:
    """Federal AGI per spouse. Dividends and gains are Jack's (a bare grid number belongs to the first person,
    oracles/INTERFACE.md); the Roth conversion is Jack's."""
    t = _tss_pp(x)
    out = {p: x.wages[p] - x.k401[p] - x.hsa[p] + x.pension[p] + x.ira[p] + t[p] for p in PEOPLE}
    out["jack"] += x.conv + x.qd + x.lt
    return out


# ================================================================ Minnesota

MN_SINGLE_2026 = [(0, "0.0535"), (33310, "0.068"), (109430, "0.0785"), (203150, "0.0985")]


def _mn_single(x):
    """Minn. Stat. 290.06 subd. 2c(b) single schedule, 2026 thresholds (MN DOR 'Tax Year 2026 Inflation-Adjusted
    Amounts'), indexed like the joint schedule of the law file."""
    k = F(x.st["brackets"][1][0]) / 48700
    return [[F(0) if lo == 0 else F(round(lo * k)), F(r)] for lo, r in MN_SINGLE_2026]


def _mn_ss_exact(x) -> F:
    """Minn. Stat. 290.0132 subd. 26: the greater of the simplified subtraction (all taxable benefits, reduced by
    10% for each $4,000 or fraction of AGI over $110,780 MFJ) and the alternate subtraction ($5,840 less 20% of
    provisional income over $88,630), never more than the taxable benefits."""
    tss = x.o["taxable_social_security"]
    if tss <= 0:
        return F(0)
    over = x.o["agi"] - x.st["ssLimit"]
    steps = 0 if over <= 0 else math.ceil(over / 4000)
    simplified = tss * max(F(0), 1 - F(steps, 10))
    prov = x.o["agi"] - tss + x.ss / 2
    alternate = max(F(0), 5840 - F(1, 5) * max(F(0), prov - 88630))
    return min(tss, max(simplified, alternate))


def _mn_ss_model(x) -> F:
    tss = x.o["taxable_social_security"]
    return max(F(0), tss - min(tss, x.st["ssRate"] * max(F(0), x.o["agi"] - x.st["ssLimit"])))


@effect("MN", "MN-SS-SUBTRACTION-STEPS", "simplification", text="""
    Minn. Stat. 290.0132 subd. 26: the simplified Social Security subtraction loses 10% of the taxable benefit for
    each $4,000 (or fraction) of AGI over $110,780 MFJ (2026), and the alternate subtraction ($5,840 less 20% of
    provisional income over $88,630) applies when larger. MN.json unmodeled documents the linear encoding
    (taxable SS - 0.35 x (AGI - 110,780), tuned to the household's ~$12,600 taxable benefit; error at most ~10% of
    the benefit, ~$90/yr). For the grid's larger benefits ($17,000-$47,600 taxable) the linear form reaches 0 far
    later than the statute ($146,780), so the error grows to ~$2,200 (outside the household's range).""")
def _mn_ss(x):
    d = _mn_ss_model(x) - _mn_ss_exact(x)
    return {"ti": d} if d else None


def _mn_earned_pp(x) -> dict:
    """Minn. Stat. 290.0675 subd. 1(b) earned income, to the extent included in MN taxable income: wages (net of
    401(k) deferrals), pensions/IRA distributions/conversions, and taxable Social Security left after the MN
    subtraction (allocated by benefits)."""
    tss = x.o["taxable_social_security"]
    kept = (tss - _mn_ss_exact(x)) / tss if tss else F(0)
    t = _tss_pp(x)
    out = {p: x.wages[p] - x.k401[p] + x.pension[p] + x.ira[p] + t[p] * kept for p in PEOPLE}
    out["jack"] += x.conv
    return out


def _mn_std_limit(x):
    """(exact reduction of the standard deduction, the model's reduction, the model's recapture).
    Minn. Stat. 290.0123 subd. 5(a): reduced by the lesser of 3% of AGI over $244,400 'but not over $337,800',
    plus 10% of AGI over $337,800, or 80% of the standard deduction (2026 thresholds, MN DOR)."""
    agi, std = x.o["agi"], x.st["stdAmt"]
    t1 = x.st["stdPhaseThr"]
    if t1 is None:
        return F(0), F(0), F(0)
    t2 = x.st["recaptures"][0][0] if x.st["recaptures"] else None
    model_red = min(std, x.st["stdPhaseRate"] * max(F(0), agi - t1))
    model_rec = sum((min(cap, rate * max(F(0), agi - thr)) for thr, (rate, cap) in x.st["recaptures"]), F(0))
    if t2 is None:
        return model_red, model_red, model_rec
    exact = min(F(4, 5) * std, F(3, 100) * max(F(0), min(agi, t2) - t1) + F(1, 10) * max(F(0), agi - t2))
    return exact, model_red, model_rec


@effect("MN", "MN-STD-DEDUCTION-LIMITATION", "simplification", text="""
    Minn. Stat. 290.0123 subd. 5(a): the standard deduction is reduced by the lesser of 3% of AGI over $244,400
    'but not over' $337,800 plus 10% of AGI over $337,800, or 80%. MN.json unmodeled documents the encoding:
    the 3% phase-out is 'exact up to $337,800' (it continues above), and the 10% is a recapture valued at the
    9.85% top rate instead of the taxpayer's marginal rate. Only at AGI over $337,800 (never for the household).""")
def _mn_std(x):
    exact, red, rec = _mn_std_limit(x)
    if exact == red and not rec:
        return None
    d = {"ti": exact - red, "recap": -rec}
    return d if any(d.values()) else None


@effect("MN", "MN-MARRIAGE-CREDIT", "simplification", text="""
    Minn. Stat. 290.0675 (Schedule M1MA): a joint return gets a credit equal to the tax on joint taxable income
    minus the sum of the SINGLE-schedule taxes on (a) the lesser-earning spouse's earned income less half the MFJ
    standard deduction ($15,300 in 2026) and (b) joint taxable income minus (a); 2026 single thresholds $33,310 /
    $109,430 / $203,150 (MN DOR 2026 inflation-adjusted amounts). Not modeled: MN.json unmodeled 'Marriage credit
    for two-earner couples (2026-2028 wage years ...) - a few hundred dollars' (here $100-$534/yr). Computed at
    the statutory taxable income (exact Social Security subtraction and standard deduction limitation). Earned
    income per subd. 1 includes retirement plan income and taxable Social Security in MN taxable income; the MN
    DOR marriage-credit page lists IRA distributions, so a Roth conversion counts. PolicyEngine omits IRA and
    conversion income here (MN-CW-002: the statute gives ~$77 of credit; PE gives none).""")
def _mn_marriage(x):
    if x.ti <= 0:
        return None
    exact, red, _ = _mn_std_limit(x)
    ti = max(F(0), x.ti + _mn_ss_model(x) - _mn_ss_exact(x) + exact - red)
    e = _mn_earned_pp(x)
    el = min(ti, max(F(0), min(e.values()) - x.st["stdAmt"] / 2))    # stdAmt = MFJ standard deduction
    single = _mn_single(x)
    c = sched(x.st["brackets"], ti) - sched(single, el) - sched(single, ti - el)
    return {"credit": c} if c > F(1, 100) else None


# ================================================================ Missouri

def _model_premiums_pp(x) -> dict:
    """The model's household premiums (Part B + D) split evenly between the spouses 65+."""
    n = x.n_age(65)
    return {p: (model_premium(x) / n if x.ages[p] >= 65 else F(0)) for p in PEOPLE}


def _mo_premium_pp(x, prem=None) -> dict:
    """RSMo 143.121.7 / Form 5695: qualified health insurance premiums (default: PolicyEngine's, as the oracle's
    number is the target); premiums withheld from Social Security count only in the taxable share of the benefits
    (Form 5695 lines 1-5), the total is limited to federal taxable income (lines 15-16) and allocated to the spouse
    who paid them (line 9)."""
    prem = pe_premiums(x) if prem is None else prem
    share = x.o["taxable_social_security"] / x.ss if x.ss else F(0)
    pp = {p: prem[p] * (share if x.ss_pp[p] > 0 else 1) for p in PEOPLE}
    tot = sum(pp.values())
    cap = min(tot, max(F(0), x.o["taxable_income"]))
    return {p: (pp[p] * cap / tot if tot else F(0)) for p in PEOPLE}


def _mo_agi_pp(x) -> dict:
    """MO-1040 line 5 per spouse: federal AGI less the capital gain subtraction (RSMo 143.121.3(14), Form MO-A
    line 18) and the health insurance premium subtraction (Form MO-A line 13)."""
    a = _fagi_pp(x)
    a["jack"] -= x.lt
    pr = _mo_premium_pp(x)
    return {p: a[p] - pr[p] for p in PEOPLE}


def _mo_fed_rate(moagi: F) -> F:
    for top, r in ((25000, "0.35"), (50000, "0.25"), (100000, "0.15"), (125000, "0.05")):
        if moagi <= top:
            return F(r)
    return F(0)


def _fed_credits(x) -> F:
    """Federal nonrefundable credits the model does not compute (docs/RULES.md section 4 'Not modeled: ...
    credits'; federal effect FED-PE-CREDITS): the Form 8880 saver's credit PolicyEngine applies to 401(k)
    deferrals at low AGI, as PolicyEngine reports it (income tax before credits minus income tax)."""
    before, after = x.pex.get("income_tax_before_credits"), x.pe.get("federal_income_tax")
    if before is None or after is None or sum(x.k401.values()) == 0:
        return F(0)
    return max(F(0), before - after)


def _mo_fed_ded(x) -> F:
    """RSMo 143.171.2: a percentage of the federal income tax liability under chapter 1 of the IRC (after
    credits), by Missouri AGI (35% up to $25,000 ... 0% above $125,000), at most $10,000 on a combined return."""
    moagi = sum(_mo_agi_pp(x).values())
    return min(F(10000), _mo_fed_rate(moagi) * max(F(0), x.o["federal_income_tax"] - _fed_credits(x)))


def _mo_model_sub(x) -> F:
    """What the model subtracts for premiums (`premDed` x premiums not paid from HSAs)."""
    return x.st["premDed"] * model_premium(x)


def _mo_ti_exact(x) -> F:
    """Missouri taxable income under the statute (PolicyEngine's premiums): the model's, with its premium
    subtraction replaced by the statutory one, less the federal income tax deduction."""
    return max(F(0), x.ti + _mo_model_sub(x) - sum(_mo_premium_pp(x).values()) - _mo_fed_ded(x))


def _mo_dti(x, d):
    """Change of the model's floored taxable income when the unfloored one moves by d (MO: no phase-out)."""
    d = F(d)
    raw = x.o["state_base_floored"] - x.st["deduction"]
    new = max(F(0), raw + d) - max(F(0), raw)
    return {"ti": new} if new else None


@effect("MO", "MO-COMBINED-RETURN-RATIO", "simplification", text="""
    RSMo 143.031.2-3 (Form MO-1040 lines 5-7 and 26-30): on a combined return each spouse's Missouri taxable
    income is the couple's taxable income times that spouse's share of Missouri AGI, and the tax is the sum of
    the schedule applied to each. A share is a ratio of two plan-dependent values, which the model's program
    (var, lin, relu, step, gate) cannot compute; MO.json `brackets_doubled_for_combined_return` uses 2 x
    schedule(TI / 2) instead, i.e. every bracket bound doubled. That is exact when each spouse's share of taxable
    income is above the top bracket start ($9,436, the schedule then being linear), and otherwise at most
    $181/yr too low. Computed at the statutory taxable income, with the exact (unrounded) statutory shares; the
    form rounds them to whole percent. Delta = sum of the schedule on each spouse's share - the doubled schedule.""")
def _mo_split(x):
    ti = _mo_ti_exact(x)
    if ti <= 0:
        return None
    a = {p: max(F(0), v) for p, v in _mo_agi_pp(x).items()}      # a spouse without Missouri AGI has no share
    tot = a["jack"] + a["jill"]
    if tot <= 0:
        return None
    brs = [(F(lo) / 2, r) for lo, r in x.st["brackets"]]       # the statutory schedule (the model's, bounds halved)
    split = sum(sched(brs, ti * a[p] / tot) for p in PEOPLE)
    d = split - sched(x.st["brackets"], ti)
    return {"tax": d} if d else None


@effect("MO", "MO-FEDERAL-TAX-DEDUCTION", "simplification", text="""
    RSMo 143.171.2 (MO-1040 lines 9-13): deduction of 35%/25%/15%/5%/0% of the federal income tax for Missouri
    AGI up to $25,000/$50,000/$100,000/$125,000/above, at most $10,000. Not modeled: MO.json unmodeled 'Federal
    income tax deduction (...) - $0 in wage years, ~$20-$80/yr in retirement years'. Missouri AGI here includes
    the health insurance premium subtraction (Form MO-A line 13), which can move it into a lower bracket. The
    federal tax is after federal credits (143.171.1), which the model does not compute either (docs/RULES.md
    section 4): the Form 8880 saver's credit PolicyEngine applies at low AGI is taken from its federal result.""")
def _mo_fed(x):
    d = _mo_fed_ded(x)
    return {"ti": -d} if d and x.ti > 0 else None


@effect("MO", "MO-PREMIUM-TAXABLE-SHARE", "simplification", text="""
    RSMo 143.121.7 and Form MO-A line 13 / Form 5695: 100% of qualified health insurance premiums (incl. Medicare
    premiums) are subtracted, but premiums withheld from Social Security only in the taxable share of the benefits,
    the total limited to federal taxable income. The model subtracts 17/20 (85%, the top taxable share of benefits)
    of the premiums not paid from HSAs (MO.json `medicare_premium_deduction`): too little when no benefits are
    paid (premiums paid directly, 100% deductible), too much when the taxable share is below 85% and the premiums
    are withheld. At most 4.7% x 15% of the premiums (~$17 per enrollee) one way, and 4.7% x premiums x (85% -
    share) the other. Delta = statutory subtraction of the model's premiums - the model's 85%.""")
def _mo_premium_share(x):
    d = sum(_mo_premium_pp(x, _model_premiums_pp(x)).values()) - _mo_model_sub(x)
    return _mo_dti(x, -d) if d else None


@effect("MO", "MO-PE-PART-B-ONLY", "oracle_quirk", text="""
    The Missouri premium subtraction is of premiums actually paid. The model charges the household's Medicare Part
    B and Part D premiums at the IRMAA tier of this year's AGI (the one-year case has no MAGI of two years
    earlier); PolicyEngine imputes only the Part B premium, at the tier of this year's AGI deflated by two years of
    inflation (the case gives no premiums). Delta = statutory subtraction of PolicyEngine's premiums - of the
    model's.""" )
def _mo_pe_premium(x):
    d = sum(_mo_premium_pp(x).values()) - sum(_mo_premium_pp(x, _model_premiums_pp(x)).values())
    return _mo_dti(x, -d) if d else None


@effect("MO", "MO-PE-NIIT-IN-FEDERAL-TAX-DEDUCTION", "oracle_quirk", text="""
    RSMo 143.171.2 limits the federal tax deduction to the federal income tax liability 'under Chapter 1 of the
    Internal Revenue Code' (MO-1040 line 9: Form 1040 line 22; line 10 lists the other federal taxes that count,
    not the net investment income tax). The net investment income tax (IRC 1411) is in chapter 2A, yet
    PolicyEngine adds it to the federal tax it multiplies by the percentage.""")
def _mo_niit(x):
    niit = x.o["niit"]
    if not niit or x.ti <= 0:
        return None
    moagi = sum(_mo_agi_pp(x).values())
    base = _mo_fed_ded(x)
    fed = max(F(0), x.o["federal_income_tax"] - _fed_credits(x))
    extra = min(F(10000), _mo_fed_rate(moagi) * (fed + niit)) - base
    return {"ti": -extra} if extra else None


# ================================================================ Mississippi

@effect("MS", "MS-INVESTMENT-INCOME-OWNER", "simplification", text="""
    Miss. Code 27-7-5 and Form 80-100 instructions (line 17, Tax Computation Schedule): on a combined return each
    spouse's column is taxed separately, so each spouse has the $10,000 zero bracket, and the exemptions and
    deductions 'may be divided in any manner you choose'. The model does this (MS.json `spouses_taxed_separately`):
    it splits taxable income as evenly as the spouses' own Mississippi income allows. Pensions, IRAs, conversions
    and Social Security are exempt, so a spouse's Mississippi income is wages less 401(k) and HSA contributions
    plus his or her dividends and gains. The model gives each spouse half of the dividends and long-term gains
    (SCHEMA.md 50/50 convention, MS.json unmodeled); the grid case gives all of them to Jack (INTERFACE.md: a bare
    number belongs to the first person). Not a law difference: an input-attribution difference. Delta =
    Mississippi tax with the case's ownership minus with half each.""")
def _ms_owner(x):
    d = x.bracket_tax(x.ti, True) - x.bracket_tax(x.ti)
    return {"tax": d} if abs(d) > F(1, 100) else None


# ================================================================ Montana

MT_CG_LOW, MT_CG_HIGH = F("0.03"), F("0.041")
# BLS CPI-U, U.S. city average, all items, not seasonally adjusted (series CUUR0000SA0): June 2024 and June 2025
CPI_U_JUNE_2024, CPI_U_JUNE_2025 = F("314.175"), F("322.561")


def _mt_senior_extra(x) -> F:
    """2026 65+ subtraction indexed from the law file's $5,660 (the 2025 amount) with June CPI-U, rounded to $10,
    minus the law file's amount, times the number of spouses 65+."""
    n = x.n_age(65)
    if not n:
        return F(0)
    base = (x.st["deduction"] - x.st["stdAmt"]) / n          # the law file's per-person amount
    est = F(round(base * CPI_U_JUNE_2025 / CPI_U_JUNE_2024 / 10) * 10)
    return (est - base) * n


def _mt_ti_full_stat(x) -> F:
    """Montana taxable income (unfloored) without the model's 27.43% gain exclusion and with the federal senior
    deduction: federal AGI - federal standard deduction (incl. 65+ add-on) - OBBBA senior deduction - $5,660 per
    spouse 65+ (15-30-2110 / 2026 Form 2)."""
    return x.o["agi"] - x.st["deduction"] - x.o["senior_deduction"] - _mt_senior_extra(x)


@effect("MT", "MT-SENIOR-DEDUCTION-FLOWTHROUGH", "simplification", text="""
    Montana taxable income starts from federal taxable income (MCA 15-30-2101, HB 337 (2025)), so the OBBBA senior
    deduction (IRC 151(d)(5)(C): $6,000 per spouse 65+, less 6% of MAGI over $150,000, TY2025-2028) flows through;
    the model starts from AGI minus the federal standard deduction. Documented in MT.json unmodeled ('... flows
    through - Jack in 2028 only: ~$340').""")
def _mt_senior(x):
    s = x.o["senior_deduction"]
    return {"ti": -s} if s and x.ti > 0 else None


@effect("MT", "MT-CAPITAL-GAIN-RATES", "simplification", text="""
    MCA 15-30-2103 (as amended by HB 337, 2025): net long-term capital gain is taxed at 3.0% on the part that fits
    under $95,000 of taxable income (MFJ, 2026) after ordinary income and 4.1% above, not at the ordinary rates.
    MT.json unmodeled documents the approximation (exclusion of 27.43% of the gains, exact only when ordinary
    income exceeds $95,000; 'Error ~$0-$300/yr'). Evaluated at the statutory taxable income (with the senior
    deduction).""")
def _mt_cg(x):
    lt = x.lt
    if lt <= 0:
        return None
    full = _mt_ti_full_stat(x)
    ti = max(F(0), full)
    model_ti = max(F(0), full - x.st["ltcgExcl"] * lt)
    gain = min(lt, ti)
    ordi = ti - gain
    thr = F(x.st["brackets"][1][0])
    low = min(gain, max(F(0), thr - ordi))
    exact = sched(x.st["brackets"], ordi) + MT_CG_LOW * low + MT_CG_HIGH * (gain - low)
    d = exact - sched(x.st["brackets"], model_ti)
    return {"tax": d} if abs(d) > F(1, 100) else None


@effect("MT", "MT-SENIOR-SUBTRACTION-2026", "param_estimate", text="""
    Montana subtraction for taxpayers 65 and older (2026 Montana Publication 1: '$5,660 for taxpayers 65 and
    older', the 2025 amount; the subtraction is inflation-indexed each year). MT.json uses $5,660 and says so in
    its unmodeled list ('the statute indexes it, so the final 2026 Form 2 amount may be slightly higher -
    ~$10/yr'). Estimate: $5,660 x June 2025 / June 2024 CPI-U (BLS CUUR0000SA0: 322.561 / 314.175), rounded to
    $10 = $5,810, i.e. $150 more per spouse 65+ (~$7-$8.50 of tax each); PolicyEngine uses this larger amount.""")
def _mt_senior_sub(x):
    d = _mt_senior_extra(x)
    return {"ti": -d} if d and x.ti > 0 else None


# ================================================================ North Dakota

ND_SINGLE_2026 = [(0, "0"), (49575, "0.0195"), (250400, "0.025")]
ND_CREDIT_MAX_2025 = F(312)
ND_MFJ_2025_THRESHOLD = F(80975)


@effect("ND", "ND-QUALIFIED-DIVIDEND-EXCLUSION", "simplification", text="""
    Form ND-1 line 13 (N.D.C.C. 57-38-01.33): 40% of qualified dividends are subtracted. Documented in ND.json
    unmodeled ('40% qualified dividend exclusion ... about 0.78% of qualified dividends').""")
def _nd_qd(x):
    return {"ti": -F(2, 5) * x.qd} if x.qd and x.ti > 0 else None


def _nd_senior(x) -> F:
    return x.o["senior_deduction"] if not x.st["excls"] else F(0)


@effect("ND", "ND-SENIOR-DEDUCTION", "simplification", text="""
    ND taxable income starts from federal taxable income (Form ND-1 line 1b), which carries the OBBBA senior
    deduction (IRC 151(d)(5)(C), TY2025-2028). ND.json encodes it only in by_year 2028 ('Jack is the only spouse
    65+ in TY2025-2028'), so a 2026-law case with a spouse 65+ lacks it; documented in ND.json unmodeled.""")
def _nd_sen(x):
    s = _nd_senior(x)
    return {"ti": -s} if s and x.ti > 0 else None


@effect("ND", "ND-MARRIAGE-PENALTY-CREDIT", "simplification", text="""
    N.D.C.C. 57-38-01.28 (Form ND-1 line 22): credit = joint-schedule tax on joint taxable income minus the
    single-schedule taxes on (a) the lesser-earning spouse's qualifying income (earned income and pension/IRA
    income in ND taxable income) less half the MFJ standard deduction ($16,100 in 2026) and (b) joint taxable
    income minus (a); at most $300 indexed like the brackets ($312 in 2025, x 82,800/80,975 for 2026). 2026
    single schedule from the 2026 Form ND-1ES (0% to $49,575, 1.95% to $250,400). Documented in ND.json unmodeled
    ('Marriage penalty credit ... maximum $312 ... <= $312/yr'). Evaluated at the statutory taxable income.""")
def _nd_mpc(x):
    ti = max(F(0), x.ti - F(2, 5) * x.qd - _nd_senior(x))
    if ti <= 0:
        return None
    k = F(x.st["brackets"][1][0]) / 82800
    single = [[F(0) if lo == 0 else F(round(lo * k)), F(r)] for lo, r in ND_SINGLE_2026]
    qi = {p: x.wages[p] - x.k401[p] + x.pension[p] + x.ira[p] for p in PEOPLE}
    qi["jack"] += x.conv
    ql = min(ti, max(F(0), min(qi.values()) - x.fed["std"] / 2))
    c = sched(x.st["brackets"], ti) - sched(single, ql) - sched(single, ti - ql)
    cap = ND_CREDIT_MAX_2025 * F(x.st["brackets"][1][0]) / ND_MFJ_2025_THRESHOLD
    c = min(c, cap)
    return {"credit": c} if c > F(1, 100) else None


# ================================================================ Nebraska

@effect("NE", "NE-FEDERAL-TAX-LIMIT", "simplification", text="""
    Form 1040N line 35 and the Federal Tax Liability Worksheet (2025 Nebraska booklet; Neb. Rev. Stat. 77-2715):
    when the net Nebraska adjustments to federal AGI (increasing minus decreasing) are under $5,000 - always here,
    the Social Security subtraction is a decreasing adjustment - Nebraska tax after nonrefundable credits may not
    exceed the federal tax before credits. Documented in NE.json unmodeled ('NE tax is limited to the federal
    income tax ... Matters only in a year with near-zero federal tax: about $0').""")
def _ne_limit(x):
    fed = x.o["federal_income_tax"]
    ours = x.o["state_income_tax"]
    return {"tax": fed - ours} if ours > fed else None


# ================================================================ New Jersey

def _nj_line27(x) -> F:
    """NJ-1040 line 27 (total income): federal AGI without Social Security, HSA contributions not deducted."""
    return x.o["agi"] - x.o["taxable_social_security"] + sum(x.hsa.values())


def _nj_pension_income(x, qualifying_only: bool) -> F:
    tot = F(0)
    for p in PEOPLE:
        if qualifying_only and x.ages[p] < 62:
            continue
        tot += x.pension[p] + x.ira[p] + (x.conv if p == "jack" else 0)
    return tot


def _nj_28a(x, income: F) -> F:
    """NJ-1040 line 28a: the lesser of line A (line-20a income of the spouses 62+) and line B (MFJ chart:
    $100,000 if line 27 <= $100,000, 50% of line 20a to $125,000, 25% of line 20a to $150,000), 0 above."""
    if income > 150000 or max(x.ages.values()) < 62:
        return F(0)
    a = _nj_pension_income(x, True)
    l20a = _nj_pension_income(x, False)
    b = F(100000) if income <= 100000 else (l20a / 2 if income <= 125000 else l20a / 4)
    return min(a, b)


def _nj_model_excl(x) -> F:
    return x.o["agi"] + sum(x.hsa.values()) - x.o["taxable_social_security"] - x.o["state_base_floored"]


def _nj_28b(x) -> F:
    """Worksheet D (other retirement income exclusion): line 27 <= $150,000 and earned income <= $3,000: the
    maximum exclusion ($100,000 / 50% / 25% of line 27) not used on line 28a, against the remaining income of
    the spouses 62+."""
    i27 = _nj_line27(x)
    if i27 > 150000 or max(x.ages.values()) < 62:
        return F(0)
    if sum(x.wages[p] - x.k401[p] for p in PEOPLE) > 3000:
        return F(0)
    mx = F(100000) if i27 <= 100000 else (i27 / 2 if i27 <= 125000 else i27 / 4)
    a28 = _nj_28a(x, i27)
    unclaimed = max(F(0), mx - a28)
    if all(x.ages[p] >= 62 for p in PEOPLE):
        room = i27 - a28
    else:   # only Jack is 62+: his dividends and gains (his pension income is on line 28a)
        room = x.qd + x.lt
    return max(F(0), min(unclaimed, room))


@effect("NJ", "NJ-PENSION-EXCLUSION-INCOME-TEST", "simplification", text="""
    NJ-1040 line 28a: the income test uses line 27 (NJ total income: no Social Security, HSA contributions not
    deducted), not federal AGI. Documented in NJ.json unmodeled ('The cliff test uses NJ total income (line 27),
    not federal AGI ... up to about $1,000-$5,000/yr in years with NJ income near $100k'). Delta = statutory
    line 28a tested on line 27 minus the same tested on federal AGI.""")
def _nj_income_test(x):
    d = _nj_28a(x, _nj_line27(x)) - _nj_28a(x, x.o["agi"])
    return {"ti": -d} if d else None


@effect("NJ", "NJ-OTHER-RETIREMENT-EXCLUSION", "simplification", text="""
    NJ-1040 line 28b and Worksheet D (N.J.S.A. 54A:6-15): with line 27 <= $150,000 and earned income <= $3,000,
    the unused part of the maximum pension exclusion ($100,000, or 50% / 25% of line 27) shelters other income of
    the spouses 62+ (dividends, gains). Documented in NJ.json unmodeled ('Other retirement income exclusion ...
    Relevant only 2029+ (no wages). Up to about $1,500-$4,000/yr').""")
def _nj_28b_eff(x):
    d = _nj_28b(x)
    return {"ti": -d} if d and x.ti > 0 else None


def _nj_line29(x) -> F:
    """NJ-1040 line 29 here = line 27 less the statutory lines 28a and 28b."""
    i27 = _nj_line27(x)
    return max(F(0), i27 - _nj_28a(x, i27) - _nj_28b(x))


def _nj_med(prem: F, base: F) -> F:
    """Medical expenses above 2% of NJ gross income (N.J.S.A. 54A:3-3), floor from the model's `premFloorRate`."""
    return max(F(0), prem - F(2, 100) * base)


@effect("NJ", "NJ-MEDICAL-FLOOR-BASE", "simplification", text="""
    N.J.S.A. 54A:3-3 and NJ-1040 line 31 / Worksheet F (2026 instructions): unreimbursed medical expenses above 2%
    of NJ gross income (line 29) are deductible, explicitly including 'amounts paid as premiums under Part B of
    Title XVIII of the Social Security Act'. NJ taxes HSA contributions (it does not recognize HSAs), so premiums
    paid from an HSA are deductible too. The model deducts the household's Medicare premiums above 2% of its
    income after the pension exclusions (NJ.json `medical_expense_floor_rate`); line 29 is that income less the
    statutory lines 28a and 28b, and the model's exclusions differ from them (NJ-PENSION-EXCLUSION-INCOME-TEST and
    NJ-OTHER-RETIREMENT-EXCLUSION), which moves the 2% floor by 2% of the difference. Delta = the model's premiums
    above 2% of line 29, minus above 2% of the model's income.""")
def _nj_floor_base(x):
    prem = model_premium(x)
    if not prem or x.ti <= 0:
        return None
    d = _nj_med(prem, _nj_line29(x)) - _nj_med(prem, x.o["state_base_floored"])
    return {"ti": -d} if d else None


@effect("NJ", "NJ-PE-PART-B-ONLY", "oracle_quirk", text="""
    The medical expense deduction counts premiums actually paid. The model charges the household's Medicare Part B
    and Part D premiums at the IRMAA tier of this year's AGI (the one-year case has no MAGI of two years earlier);
    PolicyEngine imputes only the Part B premium, at the tier of this year's AGI deflated by two years of
    inflation (the case gives no premiums). Delta = the deduction for PolicyEngine's premiums minus the deduction
    for the model's premiums, both above 2% of line 29.""")
def _nj_pe_premium(x):
    if x.ti <= 0:
        return None
    d = _nj_med(sum(pe_premiums(x).values()), _nj_line29(x)) - _nj_med(model_premium(x), _nj_line29(x))
    return {"ti": -d} if d else None


# ================================================================ New Mexico

@effect("NM", "NM-CAPITAL-GAINS-DEDUCTION", "simplification", text="""
    NMSA 7-2-34 as amended by HB 252 (2024) sec. 8 (PIT-ADJ line 16): deduction of 100% of net capital gain up to
    $2,500. Documented in NM.json unmodeled ('Net capital gains deduction ... about $120/yr (2,500 x 4.9%) in any
    year with >= $2,500 of LTCG').""")
def _nm_cg(x):
    d = min(F(2500), x.lt)
    return {"ti": -d} if d > 0 and x.ti > 0 else None
