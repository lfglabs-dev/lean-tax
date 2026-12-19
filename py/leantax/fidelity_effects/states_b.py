"""States GA, HI, IA, ID, KY, MA, MD, ME: why our one-year state income tax differs from PolicyEngine-US 2.235.1.

Conventions shared by the effects below:
- "Grid attribution": oracles/INTERFACE.md gives qualified dividends and long-term gains as bare numbers, so they
  belong to the first person (Jack) in PolicyEngine's input; the model splits them 50/50 (SCHEMA.md
  'investment_income' = the person's half). Per-spouse tests (GA exclusion, KY standard deduction per spouse, MD
  two-income subtraction) are computed with the grid attribution, as PolicyEngine received the case.
- A change of the state base or deduction is returned as the change of the FLOORED taxable income
  (max(0, U + d) - max(0, U), U = base - deductions), so an effect never lifts a zero-tax case by itself.
"""
from __future__ import annotations

import json
from fractions import Fraction as F
from pathlib import Path

from leantax.fidelity_effects import effect
from leantax.fidelity import sched

PEOPLE = ("jack", "jill")
_ROOT = Path(__file__).resolve().parents[3]


# ---------------------------------------------------------------- helpers (mirror LeanTax.stateTax)

def _ded(x) -> F:
    """The model's deductions after the standard-deduction phase-out (RULES section 7)."""
    st, agi = x.st, x.o["agi"]
    std = st["stdAmt"]
    kept = std
    if st["stdPhaseThr"] is not None:
        kept = std - min(st["stdPhaseRate"] * max(F(0), agi - st["stdPhaseThr"]), std)
    return st["deduction"] - std + kept


def _u(x) -> F:
    """Unfloored state taxable income U = base - deductions (the base is never negative in these states)."""
    return x.o["state_base_floored"] - _ded(x)


def _dti(x, d) -> F:
    """Change of the floored state taxable income when U changes by d."""
    u = _u(x)
    return max(F(0), u + F(d)) - max(F(0), u)


def _ti(x, d):
    v = _dti(x, d)
    return {"ti": v} if v else None


def _inc(x, grid: bool) -> dict:
    """Per-person income seen by the retirement exclusions; investment income split 50/50 (model) or all
    Jack's (grid attribution)."""
    inv = x.qd + x.lt
    out = {}
    for p in PEOPLE:
        out[p] = {"pension": x.pension[p], "ira": x.ira[p], "conv": x.conv if p == "jack" else F(0),
                  "invest": (inv if p == "jack" else F(0)) if grid else inv / 2}
    return out


def _excl(x, inc: dict, extra: dict | None = None) -> dict:
    """Per-person exclusions of the compiled entries (stacked per person, AGI tiers), as LeanTax.stateTax."""
    agi = x.o["agi"]
    used = {p: F(0) for p in PEOPLE}
    for e in x.st["excls"]:
        assert not e["jointCap"]
        cap = e["cap"]
        if cap is not None and e["capRedThr"] is not None:
            cap = cap - min(e["capRedRate"] * max(F(0), agi - e["capRedThr"]), cap)
        for p, elig in (("jack", e["eligJack"]), ("jill", e["eligJill"])):
            if not elig:
                continue
            i = inc[p]
            tot = ((i["pension"] if e["pension"] else 0) + (i["ira"] if e["ira"] else 0)
                   + (i["conv"] if e["conv"] else 0) + (i["invest"] if e["invest"] else 0)
                   + (extra or {}).get(p, 0))
            avail = max(F(0), tot - used[p])
            capped = avail if cap is None else min(avail, cap)
            kept = capped
            for thr, share in e["tiers"]:
                if agi > thr:
                    kept -= share * capped
            used[p] += kept
    return used


def _person_agi(x, p, grid=True) -> F:
    """The person's share of federal AGI (grid attribution of dividends/gains), Social Security excluded."""
    inv = (x.qd + x.lt) if (p == "jack") else F(0)
    if not grid:
        inv = (x.qd + x.lt) / 2
    return (x.wages[p] - x.k401[p] - x.hsa[p] + x.pension[p] + x.ira[p]
            + (x.conv if p == "jack" else F(0)) + inv)


# ---------------------------------------------------------------- Georgia

@effect("GA", "GA-EXCLUSION-INVEST-OWNER", "simplification", text="""
    O.C.G.A. 48-7-27(a)(5) / IT-511 retirement income worksheet: each spouse 62+ excludes his or her OWN retirement
    income (interest, dividends, capital gains, IRA, pension) up to $35,000 (62-64) / $65,000 (65+) for 2026; joint
    income is split 50/50. The model always splits dividends and gains 50/50 (GA.json unmodeled: 'Dividends/LTCG ...
    split 50/50 between spouses regardless of the actual owner of the lot'); the grid gives them all to Jack
    (oracles/INTERFACE.md: a bare number belongs to the first person), so Jill (62+) loses her half and Jack's cap
    may already be full. Household lots are ~60/40 Jack/Jill, so the model's 50/50 is off by ~10% of the
    investment income (< ~$100/yr).""")
def _ga_owner(x):
    d = sum(_excl(x, _inc(x, False)).values()) - sum(_excl(x, _inc(x, True)).values())
    return _ti(x, d)


@effect("GA", "GA-EXCLUSION-EARNED-5000", "simplification", text="""
    O.C.G.A. 48-7-27(a)(5) / 2025 IT-511 retirement income exclusion worksheet: retirement income of a person 62+
    includes up to $5,000 of earned income (wages); not expressible in the schema (GA.json unmodeled: 'up to $5,000 of earned
    income per qualifying person ... up to $5,000 x 4.99% = ~$250/yr in 2026-2028 when Jack's cap is not
    filled').""")
def _ga_earned(x):
    inc = _inc(x, False)
    first = x.st["excls"][0]
    elig = {"jack": first["eligJack"], "jill": first["eligJill"]}
    extra = {p: min(F(5000), max(F(0), x.wages[p] - x.k401[p])) for p in PEOPLE if elig[p]}
    if not any(extra.values()):
        return None
    d = sum(_excl(x, inc, extra).values()) - sum(_excl(x, inc).values())
    return _ti(x, -d)


# ---------------------------------------------------------------- Hawaii

@effect("HI", "HI-CAPITAL-GAIN-ALTERNATIVE-TAX", "simplification", text="""
    HRS 235-51(f) (N-11 Capital Gains Tax Worksheet): with a net capital gain, tax = the smaller of the regular tax
    and [regular rates on the greater of (taxable income - net capital gain) or the taxable income taxed below
    7.25% ($96,000 MFJ in 2026)] + 7.25% of the rest. Qualified dividends are not net capital gain. Not modeled
    (HI.json unmodeled: 'Alternative tax on net capital gain ... Saves 0.35% of LTCG in the 7.6% bracket ...,
    0.65% in the 7.9% bracket ... ~$100-$350/yr at $50k of gains').""")
def _hi_altcg(x):
    g = min(x.lt, x.ti)
    if g <= 0:
        return None
    brs = x.st["brackets"]
    low = next((lo for lo, r in brs if r >= F("0.0725")), None)
    if low is None:
        return None
    first = max(x.ti - g, min(x.ti, low))
    alt = sched(brs, first) + F("0.0725") * (x.ti - first)
    d = alt - sched(brs, x.ti)
    return {"tax": d} if d < 0 else None


# ---------------------------------------------------------------- Iowa

@effect("IA", "IA-FEDERAL-SENIOR-DEDUCTION", "simplification", text="""
    Iowa starts from federal taxable income (Iowa Code 422.7, TY2023+; IDR OBBBA guidance), which includes the
    federal enhanced senior deduction (OBBBA s.70103, Schedule 1-A: $6,000 per person 65+, reduced 6% of MAGI over
    $150,000). The model's 'federal' standard deduction excludes it (IA.json unmodeled: '... up to ~$228 in 2028
    for Jack').""")
def _ia_senior(x):
    sd = x.o["senior_deduction"]
    return _ti(x, -sd) if sd else None


# ---------------------------------------------------------------- Idaho

@effect("ID", "ID-FEDERAL-SENIOR-DEDUCTION", "simplification", text="""
    Idaho Code 63-3022 as amended by HB 559 (2026) / 2025 Form 40 line 18: the federal Schedule 1-A deductions
    (incl. the OBBBA senior deduction, $6,000 per person 65+, reduced 6% of MAGI over $150,000) reduce Idaho
    taxable income; the model's 'federal' standard deduction excludes it (ID.json unmodeled: '... up to ~$318 in
    2028 for Jack').""")
def _id_senior(x):
    sd = x.o["senior_deduction"]
    return _ti(x, -sd) if sd else None


def _medicare_law():
    med = json.loads((_ROOT / "inputs/law/2026/medicare.json").read_text())
    infl = F(json.loads((_ROOT / "inputs/assumptions.json").read_text())["inflation"])
    return med, infl


_MED, _INFL = _medicare_law()


def _part_b_annual(magi: F) -> F:
    """CMS 2026 Part B premium (standard + IRMAA) for a joint return with this lookback MAGI, per person/yr."""
    tier = 0
    for th, incl in zip(_MED["irmaa_thresholds_mfj"], _MED["threshold_inclusive"]):
        if magi >= th if incl else magi > th:
            tier += 1
    return 12 * F(_MED["part_b_monthly_by_tier"][tier])


@effect("ID", "ID-MEDICARE-PREMIUM-DEDUCTION", "model_bug", text="""
    Idaho Code 63-3022P, Form 39R Part B line 18 'Health insurance premiums' (2025 Form 39R instructions: 'You can
    deduct the premiums for Medicare B, D, or both if you voluntarily enrolled'): premiums paid with after-tax money
    are subtracted from Idaho taxable income. Neither ID.json nor its `unmodeled` list has this subtraction, and
    the schema has no field for it, although the model computes the household's Medicare premiums (RULES section
    5). Here: CMS 2026 Part B premium ($202.90/month standard, IRMAA tiers of inputs/law/2026/medicare.json) for
    each spouse 65+; the case has no 2024 MAGI, so the IRMAA lookback MAGI is the case's MAGI in 2024 dollars
    (AGI / (1 + inflation)^2, inputs/assumptions.json). PolicyEngine subtracts Part B only (no Part D). Size for
    this household as Idaho residents: Part B (+ Part D, + IRMAA on the MAGI two years earlier) ~$2.6k-$3.8k per
    enrolled spouse, i.e. ~$140-$200/yr of Idaho tax in 2028-2030 (Jack) and ~$280-$400/yr from 2031 (both).""")
def _id_medicare(x):
    n = x.n_age(65)
    if not n:
        return None
    magi_lookback = x.o["agi"] / (1 + _INFL) ** 2
    return _ti(x, -n * _part_b_annual(magi_lookback))


# Idaho 2026 zero-rate amount (Idaho Code 63-3024, indexed; 2025 MFJ $9,622) estimated with the 2026 federal
# inflation adjustment: Rev. Proc. 2025-32 / Rev. Proc. 2024-40 MFJ 37% bracket start 768,700 / 751,600.
ID_ZERO_2025 = F(9622)
ID_ZERO_2026_EST = F(round(ID_ZERO_2025 * F(768700, 751600)))
ID_PBF_TAX = F(10)


@effect("ID", "ID-ZERO-RATE-PBF-FOOD-CREDIT", "param_estimate", text="""
    Three Form 40 items, merged because the harness combines at most 3 effects: (1) param_estimate: the 2026
    zero-rate amount (Idaho Code 63-3024, inflation-indexed; tax = 5.3% x (taxable income - amount)) is not yet
    published; the model keeps 2025's $9,622 (ID.json unmodeled: '~$10-$20/yr'); estimate here $9,622 x the 2026
    federal inflation factor (Rev. Proc. 2025-32 vs 2024-40, 768,700/751,600) = $9,841. (2) simplification: the $10
    permanent building fund tax (Idaho Code 63-3082, Form 40 line 31; ID.json unmodeled '$10/yr'). (3) the Food Tax
    Credit ($155 per person, Idaho Code 63-3024A, Form 40 line 43) is refundable; the model takes it as
    nonrefundable (ID.json unmodeled: 'matters only if Idaho tax before credits < $310'), and PolicyEngine's
    state_income_tax is after refundable credits.""")
def _id_form40(x):
    dz = ID_ZERO_2026_EST - ID_ZERO_2025
    cr = x.credits
    return {"ti": _dti(x, -dz), "credit": -cr, "tax": -cr + ID_PBF_TAX}


# ---------------------------------------------------------------- Kentucky

@effect("KY", "KY-STD-DEDUCTION-PER-SPOUSE", "simplification", text="""
    KRS 141.081 / 2025 Form 740 instructions: the model gives 2 x $3,360 (Filing Status 2, married filing
    separately on a combined return); each spouse's deduction only helps up to that spouse's own Kentucky income, and
    a joint return (status 3) has one $3,360 (KY.json unmodeled: 'Needs each spouse to have >= $3,360 of KY income
    - $118/yr difference'). In retirement cases the grid gives all dividends/gains to Jack, so Jill's KY income
    (pension after the $31,110 exclusion; Social Security exempt) is 0 and her $3,360 is lost.""")
def _ky_std(x):
    per = x.st["stdAmt"] / 2
    cap = x.st["excls"][0]["cap"]
    lost = F(0)
    for p in PEOPLE:
        ret = x.pension[p] + x.ira[p] + (x.conv if p == "jack" else F(0))
        kyagi = _person_agi(x, p) - min(cap, ret)
        lost += per - min(per, max(F(0), kyagi))
    lost = min(lost, per)
    return _ti(x, lost) if lost else None


# ---------------------------------------------------------------- Massachusetts

@effect("MA", "MA-FICA-DEDUCTION", "simplification", text="""
    M.G.L. c. 62 s. 3(B)(a), 2025 Form 1 line 11 and instructions: amounts paid to Social Security and Medicare
    (FICA withheld) are deductible up to $2,000 per working spouse. Not modeled (MA.json unmodeled: 'Deduction for Social
    Security/Medicare (FICA) withheld, up to $2,000 per working spouse (Form 1 line 11) - ~$100-$200/yr in
    2026-2028'). FICA = 6.2% (to the 2026 wage base) + 1.45% of gross wages.""")
def _ma_fica(x):
    fed = x.fed
    d = F(0)
    for p in PEOPLE:
        w = x.wages[p]
        if w > 0:
            fica = fed["ssRate"] * min(w, fed["ssWageBase"]) + fed["medRate"] * w
            d += min(F(2000), fica)
    return _ti(x, -d) if d else None


# ---------------------------------------------------------------- Maryland

def _md_pension_exact(x, p) -> F:
    """Tax-General 10-209: 65+, employee-plan pension, cap (2026: $40,600) less Social Security received."""
    e = x.st["excls"][0]
    if not (e["eligJack"] if p == "jack" else e["eligJill"]):
        return F(0)
    return min(x.pension[p], max(F(0), e["cap"] - x.ss_pp[p]))


@effect("MD", "MD-PENSION-CAP-LESS-SOCIAL-SECURITY", "simplification", text="""
    Tax-General 10-209: the pension exclusion cap ($40,600 for 2026) is reduced by the Social Security / Railroad
    Retirement benefits the person received; the model applies the full cap (MD.json unmodeled: 'Pension exclusion
    cap is reduced dollar-for-dollar by the person's Social Security/RR benefits ... ~$300-$600/yr').""")
def _md_pension(x):
    model = sum(_excl(x, _inc(x, False)).values())
    exact = sum(_md_pension_exact(x, p) for p in PEOPLE)
    return _ti(x, model - exact) if model != exact else None


@effect("MD", "MD-TWO-INCOME-SUBTRACTION", "simplification", text="""
    Tax-General 10-207(r): a two-income married couple filing jointly subtracts the lesser of $1,200 or the
    'modified Maryland adjusted gross income' (Maryland AGI determined separately for each spouse) of the spouse
    with the lesser one; any income counts, not only earnings (here: pension after the exclusion with its Social
    Security offset, Social Security exempt, dividends and gains Jack's as in the grid). Not modeled (MD.json
    unmodeled: 'Two-income married couple subtraction (up to $1,200 ...) ... ~$0-$60/yr'; the file's 'earned
    income, 2026-2028' is narrower than 10-207(r), which applies in every year both spouses have Maryland AGI, at
    most $1,200 x 5.25% = $63/yr).""")
def _md_two_income(x):
    inc = {p: _person_agi(x, p) - _md_pension_exact(x, p) for p in PEOPLE}
    if min(inc.values()) <= 0:
        return None
    return _ti(x, -min(F(1200), min(inc.values())))


def _md_exemption(agi: F) -> F:
    """Tax-General 10-211(b), joint return: personal exemption per spouse by federal AGI."""
    if agi <= 150000:
        return F(3200)
    if agi <= 175000:
        return F(1600)
    if agi <= 200000:
        return F(800)
    return F(0)


@effect("MD", "MD-EXEMPTION-INCOME-LIMITS", "simplification", text="""
    Tax-General 10-211(b): on a joint return each $3,200 personal exemption is $1,600 / $800 / $0 for federal AGI
    over $150,000 / $175,000 / $200,000 (the $1,000 65+ exemptions are not limited). The model keeps the full
    exemptions and adds near-cliff recaptures of $152/$80/$84 valued at assumed marginal rates (MD.json unmodeled:
    '... encoded as three near-cliff recapture amounts ... error a few $/yr'). Exact: lost exemptions back in
    taxable income, model recapture removed.""")
def _md_exempt(x):
    full = F(x.law["deductions"]["personal_exemption_per_person"])
    lost = 2 * (full - _md_exemption(x.o["agi"]))
    dti = _dti(x, lost)
    if not dti and not x.recap:
        return None
    return {"ti": dti, "recap": -x.recap}


@effect("MD", "MD-SENIOR-CREDIT-JOINT", "simplification", text="""
    Tax-General 10-754: senior tax credit for a joint return with federal AGI <= $150,000: $1,750 if both spouses
    are 65+, $1,000 if one; none above $150,000 (cliff). The model has $1,000 per 65+ spouse with a $1-per-$1
    phase-out above $150,000 (MD.json unmodeled: 'Senior credit is $1,750 (not 2 x $1,000) when both spouses are
    65+ and is lost entirely (cliff) above FAGI $150,000 ... overstates by $250 in 2031 only').""")
def _md_senior(x):
    n = x.n_age(65)
    exact = F(0) if x.o["agi"] > 150000 else (F(1750) if n == 2 else F(1000) if n == 1 else F(0))
    d = exact - x.credits
    return {"credit": d} if d else None


# ---------------------------------------------------------------- Maine

# 36 M.R.S. 5122(2)(M-3): pension deduction reduced by (federal AGI - applicable amount) / $100,000; the 2026
# applicable amount ($250,000 for 2025, indexed) is not yet published: ME.json uses ~$255,750 (its agi_tiers are
# the midpoints of five $20,000 steps from that amount).
ME_PENSION_PHASE_START = F(255750)


def _me_pension_exact(x, start=None) -> F:
    """36 M.R.S. 5122(2)(M-2)/(M-3), Schedule 1S line 4: per person min(pension + IRA distributions (not Roth
    conversions), cap - Social Security received), total reduced in proportion to federal AGI over the applicable
    amount per $100,000."""
    e = x.st["excls"][0]
    tot = F(0)
    for p, elig in (("jack", e["eligJack"]), ("jill", e["eligJill"])):
        if elig:
            tot += min(x.pension[p] + x.ira[p], max(F(0), e["cap"] - x.ss_pp[p]))
    start = ME_PENSION_PHASE_START if start is None else start
    frac = min(F(1), max(F(0), x.o["agi"] - start) / 100000)
    return tot * (1 - frac)


@effect("ME", "ME-PENSION-DEDUCTION-EXACT", "simplification", text="""
    36 M.R.S. 5122(2)(M-2), (M-3), Schedule 1S line 4: each spouse's pension deduction cap ($49,824 for 2026) is
    reduced by the Social Security he or she received, and the deduction is phased out in proportion to federal AGI
    over the applicable amount per $100,000. The model uses the full cap and five 20% AGI steps (ME.json unmodeled:
    'Pension deduction cap is reduced dollar-for-dollar by the person's Social Security received ...' and
    'Pension deduction phase-out ... encoded as five 20% agi_tiers ... max error 10% of the deduction'). In the
    grid Jack has $36,000 of Social Security, so his cap falls to $13,824 (the household's Jack has none in the
    horizon: the documented magnitude concerns Jill).""")
def _me_pension(x):
    model = sum(_excl(x, _inc(x, False)).values())
    exact = _me_pension_exact(x)
    return _ti(x, model - exact) if model != exact else None


@effect("ME", "ME-STD-PHASEOUT-ON-MAINE-AGI", "simplification", text="""
    36 M.R.S. 5124-C(2): the standard deduction (basic $31,400 plus the IRC 63(c)(3) additional amount for 65+,
    $1,650 each in 2026) is reduced by deduction x (MAINE AGI - $204,550) / $150,000. Maine AGI excludes taxable
    Social Security and the pension deduction (here the exact one, see ME-PENSION-DEDUCTION-EXACT). The model
    phases only the basic amount out on FEDERAL AGI (ME.json unmodeled: 'Standard deduction phase-out ... is
    encoded on the basic $31,400 for 2026 ... the model tests federal AGI ... ~$100-$700/yr in $205k+ AGI
    years').""")
def _me_std(x):
    st, agi = x.st, x.o["agi"]
    if st["stdPhaseThr"] is None:
        return None
    n65 = x.n_age(x.law["deductions"].get("senior_age", 65))
    add = F(x.law["deductions"]["senior_exemption_per_person"]) * n65
    model = st["stdAmt"] - min(st["stdPhaseRate"] * max(F(0), agi - st["stdPhaseThr"]), st["stdAmt"]) + add
    exact = _me_std_exact(x, ME_PENSION_PHASE_START)
    return _ti(x, model - exact) if model != exact else None


# PolicyEngine's 2026 Maine amounts. Exemption: the 2025 amount $5,150 indexed one year by the 2026 federal factor
# (768,700 / 751,600) and rounded down to $50 = $5,250, where Maine Revenue Services published $5,300. Pension
# phase-out applicable amount (unpublished for 2026): $255,800 in PolicyEngine (= $250,000 indexed by ~2.32%,
# rounded down to $50; inferred from its results where the phase-out binds) vs ME.json's estimate $255,750.
ME_EXEMPTION_PE = F(5150 * 768700 // 751600 // 50 * 50)
ME_PENSION_PHASE_START_PE = F(255800)


def _me_std_exact(x, start) -> F:
    """Exact 2026 Maine standard deduction (36 M.R.S. 5124-C(2)) with the pension phase-out start `start`."""
    st, agi = x.st, x.o["agi"]
    n65 = x.n_age(x.law["deductions"].get("senior_age", 65))
    full = st["stdAmt"] + F(x.law["deductions"]["senior_exemption_per_person"]) * n65
    denom = st["stdAmt"] / st["stdPhaseRate"]
    meagi = agi - x.o["taxable_social_security"] - _me_pension_exact(x, start)
    return full * (1 - min(F(1), max(F(0), meagi - st["stdPhaseThr"]) / denom))


@effect("ME", "ME-PE-2026-INDEXED-AMOUNTS", "oracle_quirk", text="""
    PolicyEngine's own indexation of two 2026 Maine amounts (merged into one effect because the harness combines
    at most 3 effects). (1) oracle_quirk: personal exemption. 36 M.R.S. 5126-A; the MRS 2026 individual income tax
    rate schedule (rev. May 20, 2026) and 2026 Form 1040ES-ME give $5,300 per person (consistent with the
    statutory base $4,150 x the 2026 cost-of-living factor 1.2784 that also yields the published $204,550
    standard-deduction phase-out start = $160,000 x 1.2784, rounded down to $50; the same rule gives the published
    2027 $5,450 = $4,150 x 1.318). PolicyEngine's Maine taxable income is exactly $100
    higher in every taxable case, i.e. $5,250 per exemption (2025's $5,150 indexed one year): outdated. (2)
    param_estimate: the 2026 pension phase-out applicable amount (36 M.R.S. 5122(2)(M-3), $250,000 for 2025,
    indexed, not yet published): ME.json estimates $255,750, PolicyEngine uses $255,800 (inferred from its results;
    <= $2/yr of tax).""")
def _me_pe_amounts(x):
    d = 2 * (F(x.law["deductions"]["personal_exemption_per_person"]) - ME_EXEMPTION_PE)
    d += _me_pension_exact(x) - _me_pension_exact(x, ME_PENSION_PHASE_START_PE)
    if x.st["stdPhaseThr"] is not None:
        d += _me_std_exact(x, ME_PENSION_PHASE_START) - _me_std_exact(x, ME_PENSION_PHASE_START_PE)
    return _ti(x, d) if d else None
