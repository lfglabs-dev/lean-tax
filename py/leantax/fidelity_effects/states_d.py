"""States OH, OR, RI, SC, VA, VT, WI, WV: why the model's state income tax differs from PolicyEngine-US 2.235.1.

Conventions of the grid (oracles/INTERFACE.md, oracles/run_grid.py): ages are ages at the end of the law year (2026);
household totals without a `by_person` split (qualified dividends, long-term gains) belong to the first person
(Jack); taxable Social Security is allocated between the spouses in proportion to their benefits (the federal
taxable amount is a household figure; the state worksheets cited below split it by each spouse's SSA-1099 box 5).
"""
import json
from fractions import Fraction as F
from math import ceil, floor

from leantax.fidelity import ROOT, sched
from leantax.fidelity_effects import effect

PEOPLE = ("jack", "jill")


# ---------------------------------------------------------------- shared helpers

def _dti(x, d):
    """Change of the model's (floored) state taxable income when the unfloored one moves by d."""
    d = F(d)
    if x.ti > 0 or d <= 0:
        return {"ti": d} if d else None
    # taxable income was floored at 0: only the part of d above the unused deductions counts
    raw = x.o["state_base_floored"] - x.st["deduction"]
    new = max(F(0), raw + d)
    return {"ti": new} if new else None


def _tss_pp(x):
    """Household taxable Social Security split in proportion to each spouse's benefits."""
    tss, tot = x.o["taxable_social_security"], x.ss
    if tot == 0 or tss == 0:
        return {p: F(0) for p in PEOPLE}
    return {p: tss * x.ss_pp[p] / tot for p in PEOPLE}


def _taxable_wages(x, p):
    """W-2 box 1 wages: gross wages less the elective 401(k) deferral."""
    return x.wages[p] - x.k401[p]


def _retirement_income(x, p, conv=True):
    """Pension + taxable IRA distributions (+ Jack's Roth conversion, an IRA distribution) of one spouse."""
    return x.pension[p] + x.ira[p] + (x.conv if (conv and p == "jack") else F(0))


def _std_kept(x):
    """The model's standard deduction after its AGI phase-out (as LeanTax.stateTax)."""
    st = x.st
    amt = st["stdAmt"]
    if st["stdPhaseThr"] is None:
        return amt
    return amt - min(st["stdPhaseRate"] * max(F(0), x.o["agi"] - st["stdPhaseThr"]), amt)


# ================================================================ Ohio

OH_RIC_TABLE = [(500, 0), (1500, 25), (3000, 50), (5000, 80), (8000, 130)]   # above $8,000: $200


def _oh_exemption(magi):
    """2026 IT 1040 instructions p.20 (R.C. 5747.025): exemption per person by Ohio MAGI."""
    if magi <= 40000:
        return F(2400)
    if magi <= 80000:
        return F(2150)
    if magi < 500000:
        return F(1900)
    return F(0)


def _oh_stat(x):
    """Statutory Ohio taxable income, tax, Schedule of Credits lines 2-8 (retirement income, senior citizen,
    exemption credits) and the joint filing credit, for this case."""
    magi = x.o["state_base_floored"]                    # Ohio AGI = federal AGI - Social Security (no other adj.)
    ti = max(F(0), magi - 2 * _oh_exemption(magi))      # "MAGI less exemptions" = Ohio income tax base here
    tax = F(0) if ti <= 26050 else F(332) + F("0.0275") * (ti - 26050)
    credits = F(0)
    if ti < 100000:
        ret = sum(_retirement_income(x, p, conv=False) for p in PEOPLE)
        ric = next((amt for top, amt in OH_RIC_TABLE if ret <= top), 200)
        credits += ric + (50 if x.n_age(65) > 0 else 0)
    if ti < 30000:
        credits += 2 * 20
    credits = min(credits, tax)
    jfc = F(0)
    qual = {p: _taxable_wages(x, p) + _retirement_income(x, p) for p in PEOPLE}
    if all(v >= 500 for v in qual.values()) and magi < 500000:
        pct = F("0.20") if ti <= 25000 else F("0.15") if ti <= 50000 else F("0.10") if ti <= 75000 else F("0.05")
        jfc = min(F(650), pct * (tax - credits))
    return ti, tax, credits, jfc


@effect("OH", "OH-EXEMPTION-MAGI-TIERS", "simplification", text="""
    R.C. 5747.025 and 2026 IT 1040 instructions p.20: the personal exemption is $2,400 per person at Ohio MAGI
    up to $40,000, $2,150 up to $80,000, $1,900 up to $499,999, $0 at $500,000+ (Ohio MAGI excludes Social
    Security). The law file uses $1,900 (OH.json unmodeled: 'Personal exemption is tiered by Ohio MAGI ... The
    file uses $1,900').""")
def _oh_exemption_tiers(x):
    magi = x.o["state_base_floored"]
    d = -2 * (_oh_exemption(magi) - F(x.law["deductions"]["personal_exemption_per_person"]))
    return _dti(x, d) if d else None


@effect("OH", "OH-RETIREMENT-SENIOR-CREDITS", "simplification", text="""
    Ohio Schedule of Credits (2026 IT 1040 instructions pp.34-35): retirement income credit R.C. 5747.055(B) (up to
    $200 per return by the Table 2 bands of pension/IRA income, MAGI less exemptions < $100,000), senior citizen
    credit R.C. 5747.055(F) ($50 PER RETURN if 65+, same test), exemption credit R.C. 5747.022 ($20 per exemption,
    MAGI less exemptions < $30,000). The model has $50 per person 65+ cut off at federal AGI $103,800 and no
    retirement income credit (OH.json unmodeled: 'Senior citizen credit is $50 per return, not per person ...',
    'Retirement income credit is up to $200 per return'). Delta = statutory credits - the model's credits.""")
def _oh_ric_senior(x):
    _, _, credits, _ = _oh_stat(x)
    d = credits - x.credits
    return {"credit": d} if d else None


@effect("OH", "OH-JOINT-FILING-CREDIT", "simplification", text="""
    R.C. 5747.05(E), 2026 IT 1040 instructions p.35: joint filers where each spouse has at least $500 of
    qualifying income (Ohio AGI other than interest, dividends, capital gains, rents; Social Security is not in
    Ohio AGI) get 20% / 15% / 10% / 5% (MAGI less exemptions up to $25,000 / $50,000 / $75,000 / $499,999) of the
    tax remaining after the earlier Schedule of Credits lines, at most $650; none at MAGI $500,000+. Not modeled
    (OH.json unmodeled: 'Joint filing credit is 5% of tax (10-20% at MAGI less exemptions of $75k or less),
    capped at $650 ... about $150-$400/yr'). Computed on the statutory tax after the statutory credits (combines
    with OH-EXEMPTION-MAGI-TIERS and OH-RETIREMENT-SENIOR-CREDITS).""")
def _oh_jfc(x):
    _, _, _, jfc = _oh_stat(x)
    return {"credit": jfc} if jfc else None


# ================================================================ Oregon

# 2026 withholding formulas / OR-40 Table 4 (MFJ, federal AGI bands not indexed): maximum subtraction
OR_FED_SUB_BANDS = [(250000, F(8750)), (260000, F(7000)), (270000, F(5250)), (280000, F(3500)), (290000, F(1750))]


@effect("OR", "OR-FED-TAX-SUBTRACTION-BANDS", "simplification", text="""
    ORS 316.680(1)(b), 316.685; 2025 OR-40 instructions line 10 and Table 4, 2026 amounts from the 2026 withholding
    formulas: the federal tax subtraction (at most $8,750) is limited to $7,000 / $5,250 / $3,500 / $1,750 for
    federal AGI in [$250k,$260k) / [$260k,$270k) / [$270k,$280k) / [$280k,$290k), $0 from $290,000. The model
    replaces the steps by a linear recapture valued at 9.9% (1.7325% of AGI over $245,000, cap $866.25)
    (OR.json unmodeled: 'Federal tax subtraction phase-out ... encoded as a recapture ... max error ~$90').
    Delta: drop the recapture and subtract the statutory step amount instead.""")
def _or_fed_bands(x):
    agi, fit = x.o["agi"], max(F(0), x.o["federal_income_tax"])
    cap = next((c for top, c in OR_FED_SUB_BANDS if agi < top), F(0))
    rate, mcap = x.st["fedDedRate"], x.st["fedDedCap"]
    model_sub = min(rate * fit, mcap) if mcap is not None else rate * fit
    stat_sub = min(fit, cap)
    dti, drec = model_sub - stat_sub, -x.recap
    if dti == 0 and drec == 0:
        return None
    return {"ti": dti, "recap": drec}


# ================================================================ Rhode Island

def _ri_ss_applies(x):
    """The model's SS modification applies (federal AGI at most the indexed limit)."""
    return x.st["ssMode"] == 2 and x.o["agi"] <= x.st["ssLimit"] and x.o["taxable_social_security"] > 0


RI_FRA_AGE = 67   # FRA 67 for anyone born 1960+; 2026 RI-1040 Schedule M: born on or before Jan 1, 1960 qualify


@effect("RI", "RI-SS-FULL-RETIREMENT-AGE", "simplification", text="""
    R.I. Gen. Laws 44-30-12(c) Social Security modification, 2026 RI-1040 instructions Schedule M line 1q: for
    TY2026 only a spouse who has reached full retirement age (67 for anyone born 1960+; in 2026 only taxpayers
    born on or before January 1, 1960, i.e. 67+ at year end) may subtract his or her taxable benefits (household
    taxable SS split by benefits). The model subtracts all taxable SS (RI.json unmodeled: 'SS modification in
    2026 also requires full retirement age ... the age test is not encoded. No effect in 2026 (no SS yet). The
    FY2027 budget removes the age test from TY2027').""")
def _ri_ss_fra(x):
    if not _ri_ss_applies(x):
        return None
    tpp = _tss_pp(x)
    d = sum(tpp[p] for p in PEOPLE if x.ages[p] < RI_FRA_AGE)
    return _dti(x, d) if d else None


@effect("RI", "RI-PE-SS-FRA-AT-66", "oracle_quirk", text="""
    PolicyEngine grants the RI Social Security modification to a spouse aged 66 at the end of 2026 (born 1960,
    full retirement age 67, reached only in 2027). The 2026 RI-1040 instructions (Schedule M, line 1q; RI.json
    sources) limit TY2026 to taxpayers who have reached full retirement age (born on or before January 1,
    1960). Delta: that spouse's share of taxable SS is subtracted as PolicyEngine does.""")
def _ri_pe_ss66(x):
    if not _ri_ss_applies(x):
        return None
    tpp = _tss_pp(x)
    d = -sum(tpp[p] for p in PEOPLE if x.ages[p] == RI_FRA_AGE - 1)
    return _dti(x, d) if d else None


@effect("RI", "RI-PE-PENSION-BELOW-FRA", "oracle_quirk", text="""
    PolicyEngine applies the RI pension/annuity modification (R.I. Gen. Laws 44-30-12(c), up to $50,000 per
    person, federal AGI at most $138,100) to the pension of a spouse below full retirement age (Jill at 63 or
    65). The 2026 RI-1040 instructions (Schedule M line 1r) and RI Pub 2026-01 apply it per individual and only
    to taxpayers born on or before January 1, 1960 (67+), which the model encodes (min_age 67). Delta: the
    pension of the under-67 spouse is subtracted as PolicyEngine does.""")
def _ri_pe_pension(x):
    lim = next((e for e in x.law["income_base"]["retirement_exclusions"] if "pension" in e["applies_to"]), None)
    if lim is None or x.o["agi"] > lim["agi_limit"]:
        return None
    d = -sum(min(x.pension[p], F(lim["cap_per_person"])) for p in PEOPLE if x.ages[p] < lim["min_age"])
    return _dti(x, d) if d else None


@effect("RI", "RI-DEDUCTION-PHASEOUT-STEPS", "simplification", text="""
    R.I. Gen. Laws 44-30-2.6(c)(3), ADV 2025-22: the standard deduction ($22,400) and exemptions (2 x $5,250) lose
    20% per $7,450 step (a partial step counts as a step) of modified federal AGI over $261,000, nothing left over
    $290,800. The model folds both into one $32,900 deduction phased out linearly from $257,275 through the step
    middles (RI.json unmodeled: 'Standard deduction + exemptions phase-out ... linear ramp through the middle of
    the 20% steps ... Max error half a step: $3,290 of deduction (~$200/yr)').""")
def _ri_steps(x):
    st, agi = x.st, x.o["agi"]
    if st["stdPhaseThr"] is None or agi <= st["stdPhaseThr"]:
        return None
    total = st["stdAmt"]
    step = total * F(1, 5) / st["stdPhaseRate"]           # $7,450 in 2026
    start = st["stdPhaseThr"] + step / 2                    # $261,000 in 2026
    lost = F(0) if agi <= start else min(F(1), F(ceil((agi - start) / step), 5))
    d = _std_kept(x) - total * (1 - lost)
    return _dti(x, d) if d else None


# ================================================================ South Carolina

def _sc_twec(x, gross):
    q = {p: (x.wages[p] if gross else _taxable_wages(x, p)) for p in PEOPLE}
    if min(q.values()) <= 0:
        return F(0)
    return F("0.007") * min(F(50000), min(q.values()))


@effect("SC", "SC-TWO-WAGE-EARNER-CREDIT", "simplification", text="""
    S.C. Code 12-6-3330, SC1040 instructions line 12: two-wage-earner credit = 0.7% of the lower-earning spouse's
    SC qualified earned income (wages taxed to SC less SE tax, SE plans, SE health insurance, IRA deduction),
    at most $50,000 ($350). Not modeled (SC.json unmodeled: 'Two-wage-earner credit: 0.7% of the lower-earning
    spouse's SC earned income up to $50,000. Impact: up to $350/yr').""")
def _sc_twec_eff(x):
    c = _sc_twec(x, gross=False)
    return {"credit": c} if c else None


@effect("SC", "SC-PE-TWEC-GROSS-WAGES", "oracle_quirk", text="""
    PolicyEngine's SC two-wage-earner credit uses gross wages. SC1040 instructions line 12 worksheet line 1 takes
    'wages, salaries, and tips taxed to South Carolina', i.e. W-2 box 1 wages, which exclude the elective 401(k)
    deferral (SC starts from federal AGI). Delta: credit on gross wages minus credit on taxable wages.""")
def _sc_pe_twec(x):
    d = _sc_twec(x, gross=True) - _sc_twec(x, gross=False)
    return {"credit": d} if d else None


@effect("SC", "SC-AGE65-DEDUCTION-FLOOR", "simplification", text="""
    S.C. Code 12-6-1170(A)(2)/(B), SC1040 instructions Schedule ADJ lines h and i: a person 65+ gets $15,000 in
    total (retirement deduction up to $10,000 plus the age-65 deduction reduced by it), against any income. The
    model gives $12,000 plus the $3,000 retirement deduction, so a 65+ spouse with less than $3,000 of
    retirement income gets less (SC.json unmodeled: 'Otherwise it understates the deduction by up to $3,000 (at
    most about $156/yr)').""")
def _sc_age65(x):
    d = -sum(F(3000) - min(F(3000), _retirement_income(x, p)) for p in PEOPLE if x.ages[p] >= 65)
    return _dti(x, d) if d else None


# ================================================================ Virginia

def _va_age_stat(x):
    """Va. Code 58.1-322.03(5)(b), 2025 Form 760 instructions, Age 65 and Older Deduction Worksheet: joint
    deduction n x $12,000 less joint AFAGI (federal AGI - taxable SS) over $75,000; half to each spouse."""
    n = x.n_age(65)
    if n == 0:
        return F(0), {p: F(0) for p in PEOPLE}
    afagi = x.o["agi"] - x.o["taxable_social_security"]
    joint = max(F(0), 12000 * n - max(F(0), afagi - 75000))
    return joint, {p: (joint / n if x.ages[p] >= 65 else F(0)) for p in PEOPLE}


def _va_model_excl(x):
    return x.o["agi"] - x.o["taxable_social_security"] - x.o["state_base_floored"]


@effect("VA", "VA-AGE-DEDUCTION-JOINT-AFAGI", "simplification", text="""
    Va. Code 58.1-322.03(5)(b), 2025 Form 760 instructions (Age 65 and Older Deduction Worksheet): married
    taxpayers reduce the combined $12,000-per-spouse deduction $1 for $1 of JOINT adjusted federal AGI (federal
    AGI minus taxable Social Security) over $75,000 and split it in half. The model reduces each spouse's $12,000
    by federal AGI over $75,000 (VA.json unmodeled: 'Age deduction phase-out is tested on adjusted federal AGI
    ... the model tests federal AGI ... with both 65+ ... reduces the couple's $24,000 twice as fast').""")
def _va_age(x):
    joint, _ = _va_age_stat(x)
    d = _va_model_excl(x) - joint
    return _dti(x, d) if d else None


def _va_sta(x):
    """2025 Form 760 instructions, Spouse Tax Adjustment Worksheet (rate schedule, Va. Code 58.1-320)."""
    brs = x.st["brackets"]
    joint, age = _va_age_stat(x)
    tpp = _tss_pp(x)
    fagi = {p: _taxable_wages(x, p) - x.hsa[p] + _retirement_income(x, p) + tpp[p] for p in PEOPLE}
    fagi["jack"] += x.qd + x.lt                       # grid convention: household investment income is Jack's
    line3 = {p: fagi[p] - tpp[p] - age[p] - (930 + (800 if x.ages[p] >= 65 else 0)) for p in PEOPLE}
    if min(line3.values()) <= 0:
        return F(0)
    ti = max(F(0), x.o["agi"] - x.o["taxable_social_security"] - joint - x.st["deduction"])
    if ti <= 3000:
        return F(0)
    l5 = min(line3.values())
    l6, l7 = max(F(0), ti - l5), ti / 2
    sta = sched(brs, ti) - sched(brs, min(l5, l7)) - sched(brs, max(l6, l7))
    return min(F(259), max(F(0), sta))


@effect("VA", "VA-SPOUSE-TAX-ADJUSTMENT", "simplification", text="""
    Va. Code 58.1-324, Form 760 line 17 and the Spouse Tax Adjustment Worksheet (2025 instructions p.12): when
    both spouses have Virginia income, joint tax minus the tax on the lower spouse's income (VAGI less own
    exemptions) and on the rest, at most $259 ($257.50 with the rate schedule when both exceed $17,000). Not
    modeled (VA.json unmodeled: 'Spouse tax adjustment credit (up to $259/yr) when both spouses have Virginia
    taxable income'). Computed on the statutory age deduction (combines with VA-AGE-DEDUCTION-JOINT-AFAGI).""")
def _va_sta_eff(x):
    c = _va_sta(x)
    return {"credit": c} if c else None


# ================================================================ Vermont

@effect("VT", "VT-CAPITAL-GAINS-FLAT-EXCLUSION", "simplification", text="""
    32 V.S.A. 5811(21)(C), 2025 Schedule IN-153: flat exclusion of the lesser of net capital gain or $5,000
    (the 40% exclusion does not cover publicly traded stock), total capped at 40% of federal taxable income.
    Not modeled (VT.json unmodeled: 'Capital gains flat exclusion: lesser of net capital gain or $5,000 ...
    ~$170-$440/yr').""")
def _vt_cg(x):
    d = min(F(5000), max(F(0), x.lt), F(2, 5) * max(F(0), x.o["taxable_income"]))
    return _dti(x, -d) if d > 0 else None


@effect("VT", "VT-SS-EXEMPTION-PHASEOUT-SHAPE", "simplification", text="""
    32 V.S.A. 5811(21)(B), 2025 IN-112 Retirement Income Exemption Worksheet (Act 71 of 2025 thresholds): joint
    filers exempt all taxable SS at federal AGI up to $70,000, taxable SS x (80,000 - AGI)/10,000 between
    $70,000 and $80,000, nothing from $80,000. The model uses the linear form taxable SS - 1.27 x (AGI -
    70,000) (VT.json unmodeled: 'Social Security exemption: a percentage-of-benefit phase-out ... encoded in
    the LINEAR form ... error <= ~$1,000 of income (~$35-$65/yr)' for the household's ~$12,700 benefit).""")
def _vt_ss(x):
    if x.st["ssMode"] != 3:
        return None
    tss, agi = x.o["taxable_social_security"], x.o["agi"]
    if tss == 0:
        return None
    model = tss - min(x.st["ssRate"] * max(F(0), agi - x.st["ssLimit"]), tss)
    stat = tss if agi <= 70000 else (tss * (80000 - agi) / 10000 if agi < 80000 else F(0))
    d = model - stat
    return _dti(x, d) if d else None


# ================================================================ Wisconsin

_MED = json.load(open(ROOT / "inputs/law/2026/medicare.json"))
_PARTB = [F(v) for v in _MED["part_b_monthly_by_tier"]]
_IRMAA_THR = [F(v) for v in _MED["irmaa_thresholds_mfj"]]
_IRMAA_INCL = _MED["threshold_inclusive"]


def _wi_formula(x, inc):
    """Wis. Stat. 71.05(22): sliding-scale standard deduction on Wisconsin income (2026: $25,840 less 19.778% of
    Wisconsin income over $29,040)."""
    st = x.st
    return max(F(0), st["stdAmt"] - st["stdPhaseRate"] * max(F(0), F(inc) - st["stdPhaseThr"]))


def _wi_partb_tier(agi):
    tier = 0
    for i, (thr, incl) in enumerate(zip(_IRMAA_THR, _IRMAA_INCL)):
        if agi > thr or (incl and agi >= thr):
            tier = i + 1
    return tier


def _wi_medicare_dti(x, prem):
    """Change of WI taxable income from subtracting `prem` of medical care insurance (Schedule SB line 6): lower
    Wisconsin income and a larger sliding-scale standard deduction."""
    inc = x.o["state_base_floored"]
    sub = min(F(prem), inc)                         # worksheet line 9: not more than Wisconsin income
    return -sub - (_wi_formula(x, inc - sub) - _wi_formula(x, inc))


def _wi_credits_allowed(x):
    """Wis. Stat. 71.05(6)(b)54m: claiming the 67+ retirement subtraction bars all Wisconsin credits."""
    return not any(x.ages[p] >= 67 and _retirement_income(x, p) > 0 for p in PEOPLE)


@effect("WI", "WI-MARRIED-COUPLE-CREDIT", "simplification", text="""
    Wis. Stat. 71.07(6), 2026 Form 1 instructions line 19 and Schedule 2: 3% of the lower-earning spouse's
    qualified earned income (taxable wages less IRA/SE-plan adjustments), at most $16,000 ($480); not allowed in a
    year the 67+ retirement subtraction is claimed. Not modeled (WI.json unmodeled: 'Married couple credit: 3% of
    the lower-earning spouse's qualified earned income up to $16,000 (max $480) - ~$480/yr in 2026-2028').""")
def _wi_mcc(x):
    q = [_taxable_wages(x, p) for p in PEOPLE]
    if min(q) <= 0 or not _wi_credits_allowed(x):
        return None
    return {"credit": F("0.03") * min(F(16000), min(q))}


# The 2026 Form 1 Standard Deduction Table (instructions p.35) gives the deduction at the middle of $500 bins of
# Wisconsin income, in whole dollars: at most 19.778% x $250 + $0.50 = $49.95 away from the statutory formula, i.e.
# $2.65 of tax at 5.3%. PolicyEngine reads that table; the model and these effects use the formula.
WI_STD_TABLE_TOL = F("2.65")


@effect("WI", "WI-STD-DEDUCTION-ON-WI-INCOME", "simplification", tol=WI_STD_TABLE_TOL, text="""
    Wis. Stat. 71.05(22), 2026 Form 1-ES/Form 1 instructions: the sliding-scale standard deduction ($25,840 less
    19.778% of Wisconsin income over $29,040) is computed on WISCONSIN income (federal AGI less Social Security,
    the 30% capital-gain exclusion and retirement subtractions); the model tests federal AGI (WI.json unmodeled:
    'Sliding-scale standard deduction ... the model tests federal AGI ... up to ~$400/yr overstated'). tol: the
    official Standard Deduction Table (midpoints of $500 bins, whole dollars), which PolicyEngine uses, is up to
    $49.95 of deduction ($2.65 of tax) away from the formula.""")
def _wi_std(x):
    d = _std_kept(x) - _wi_formula(x, x.o["state_base_floored"])
    return _dti(x, d) if d else None


@effect("WI", "WI-MEDICARE-PREMIUM-SUBTRACTION", "model_bug", text="""
    Wis. Stat. 71.05(6)(b)28, 2026 Schedule SB instructions line 6: medical care insurance premiums, expressly
    including Medicare Parts B and D premiums deducted from Social Security benefits, are subtracted from income
    (not if paid with tax-free HSA distributions). Neither WI.json nor SCHEMA.md has it, and WI.json's unmodeled
    list does not mention it. Delta: the standard Part B premium ($202.90/month, CMS 2026, medicare.json) for each
    spouse 65+, subtracted from Wisconsin income (which also raises the sliding-scale standard deduction).""")
def _wi_medicare(x):
    n = x.n_age(65)
    if n == 0:
        return None
    d = _wi_medicare_dti(x, 12 * _PARTB[0] * n)
    return _dti(x, d) if d else None


@effect("WI", "WI-MEDICARE-IRMAA-SUBTRACTION", "model_bug", text="""
    Same subtraction (Wis. Stat. 71.05(6)(b)28, Schedule SB line 6) for the Part B income-related surcharge: the
    Part B premium of each spouse 65+ by CMS 2026 IRMAA tier (MFJ: > $218,000 / > $274,000 / ...), with this year's
    federal AGI standing in for the MAGI of two years earlier (unknown in a one-year case). Part D premiums would
    also qualify but are not in the grid. PolicyEngine applies no surcharge at AGI $222,000-$226,600 (its own
    lookback); there WI-MEDICARE-PREMIUM-SUBTRACTION alone explains the case.""")
def _wi_irmaa(x):
    n = x.n_age(65)
    tier = _wi_partb_tier(x.o["agi"])
    if n == 0 or tier == 0:
        return None
    base, full = 12 * _PARTB[0] * n, 12 * _PARTB[tier] * n
    d = _wi_medicare_dti(x, full) - _wi_medicare_dti(x, base)
    return _dti(x, d) if d else None


@effect("WI", "WI-PE-IRMAA-LOOKBACK-TIER", "oracle_quirk", text="""
    The Part B surcharge is set by the MAGI of two years earlier (42 CFR 418.1135; CMS 2026 tiers), which a
    one-year case does not give (outside oracles/INTERFACE.md). PolicyEngine's own lookback puts the couple one tier
    below the tier of this year's federal AGI just above the CMS thresholds (no surcharge at $222,000-$226,600,
    tier 1 at $276,600). Delta: the WI subtraction with the Part B premium of the next lower tier instead of
    the tier used by WI-MEDICARE-IRMAA-SUBTRACTION (only when that tier is 2 or more; one tier below tier 1 is
    WI-MEDICARE-PREMIUM-SUBTRACTION alone).""")
def _wi_pe_irmaa_tier(x):
    n = x.n_age(65)
    tier = _wi_partb_tier(x.o["agi"])
    if n == 0 or tier < 2:
        return None
    d = _wi_medicare_dti(x, 12 * _PARTB[tier - 1] * n) - _wi_medicare_dti(x, 12 * _PARTB[tier] * n)
    return _dti(x, d) if d else None


# ================================================================ West Virginia

@effect("WV", "WV-SENIOR-MODIFICATION-NET-OF-SS", "simplification", text="""
    W. Va. Code 11-21-12(c)(9), IT-140 Schedule M line 47: the $8,000 modification for a person 65+ is limited to
    that person's income and reduced by his or her own Social Security (and public pension) modifications
    (household taxable SS split by benefits). The model gives every 65+ spouse $8,000 (WV.json unmodeled: 'Senior
    $8,000 modification is per person, limited to that person's income and reduced by that person's own Social
    Security ... overstates relief by ~$366 in 2031 only').""")
def _wv_senior(x):
    amt = F(x.law["deductions"]["senior_exemption_per_person"])
    tpp = _tss_pp(x)
    d = F(0)
    for p in PEOPLE:
        if x.ages[p] < x.law["deductions"].get("senior_age", 65):
            continue
        own = _taxable_wages(x, p) - x.hsa[p] + _retirement_income(x, p) + tpp[p] \
            + ((x.qd + x.lt) if p == "jack" else F(0))
        d += amt - max(F(0), min(amt, own) - tpp[p])
    return _dti(x, d) if d else None
