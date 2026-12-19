"""States AL, AR, AZ, CO, CT, DC, DE: why the model's TY2026 state income tax differs from PolicyEngine-US 2.235.1.

Conventions of this module:
- Per-person income follows the grid case (oracles/INTERFACE.md): wages, 401(k), HSA, pension, IRA and Social
  Security per person; the Roth conversion is Jack's; qualified dividends and long-term gains given as a bare number
  belong to the first person (Jack).
- Effects that recompute a whole state return under the exact statute (CT, DC, DE, AR) return {"tax": d}, chained in
  a fixed order (documented simplification first, then the oracle's departure), so each combination telescopes.
- Effects that raise state taxable income return a floor-aware delta (the model floors taxable income at 0, so a
  positive change must start from the unfloored value); effects that lower it return the plain delta (the harness
  floors the sum).
"""
from __future__ import annotations

from fractions import Fraction as F

from leantax.fidelity import per_person, sched
from leantax.fidelity_effects import effect

P = ("jack", "jill")


# ---------------------------------------------------------------- shared helpers

def _earn(x, p) -> F:
    """Wages after the person's 401(k) deferral and HSA contribution (both excluded federally)."""
    return x.wages[p] - x.k401[p] - x.hsa[p]


def _ret(x, p) -> F:
    """Pension + IRA distributions + Roth conversion (Jack's) of one person."""
    return x.pension[p] + x.ira[p] + (x.conv if p == "jack" else F(0))


def _qd_lt(x):
    """Per-person qualified dividends and long-term gains as the grid case attributes them."""
    return per_person(x.case, "qualified_dividends"), per_person(x.case, "long_term_gains")


def _tss_pp(x) -> dict:
    """Taxable Social Security apportioned by each spouse's gross benefits (the usual state worksheet rule)."""
    tss = x.o["taxable_social_security"]
    if x.ss == 0:
        return {p: F(0) for p in P}
    return {p: tss * x.ss_pp[p] / x.ss for p in P}


def _raw_ti(x) -> F:
    """The model's state taxable income before its floor at 0 (base - deductions after the std phase-out)."""
    st = x.st
    ded = st["deduction"]
    if st["stdPhaseThr"] is not None:
        ded -= min(st["stdAmt"], st["stdPhaseRate"] * max(F(0), x.o["agi"] - st["stdPhaseThr"]))
    return x.o["state_base_floored"] - ded


def _ceil_steps(over, step) -> int:
    """Number of `step`s 'or fraction thereof' in `over` (0 when over <= 0)."""
    over = F(over)
    return 0 if over <= 0 else int(-((-over) // step))


# ---------------------------------------------------------------- Alabama

@effect("AL", "AL-FICA-ITEMIZED", "model_bug", text="""
    Alabama lets a resident itemize on Schedule A independently of the federal return, and Schedule A line 6 deducts
    'the FICA tax (Social Security and Medicare) withheld on your income by your employer' (2025 Form 40 booklet,
    Schedule A instructions, 'Taxes (Other than Federal Income Tax) You CAN Deduct', p.18; https://www.revenue.
    alabama.gov/wp-content/uploads/2026/01/25f40bk.pdf). Mortgage interest and real estate taxes are also
    Schedule A items.
    Employee FICA on $80k+ of wages exceeds the $5,000 MFJ standard deduction, so every wage year itemizes. AL.json
    has only standard_deduction_mfj = 5000 and its unmodeled list does not mention itemizing; docs/RULES.md section 4
    drops itemized deductions because 'the standard deduction always wins here', which is false for Alabama. For
    this household (wages $180k-$185k in 2026-28): FICA alone gives $13,770-$14,153 instead of $5,000, Alabama
    tax overstated by $439-$458/yr; with the ~$5.5k-$6.2k of mortgage interest the household pays in those years
    (outside the oracle interface) ~$720-$750/yr; small or 0 once wages stop. Delta = employee Social Security +
    Medicare (incl. Additional Medicare Tax, a FICA tax under IRC 3101(b)(2), never reached by this household)
    minus the standard deduction, when larger.""")
def _al_fica(x):
    fica = x.o["payroll_tax_employee"] + x.o["additional_medicare_tax"]
    std = x.st["stdAmt"]
    return {"ti": -(fica - std)} if fica > std else None


@effect("AL", "AL-NIIT-DEDUCTION", "simplification", text="""
    Alabama's federal income tax deduction (Form 40 line 12) includes the net investment income tax (Federal Income
    Tax Deduction Worksheet line 2, Form 8960 line 17; 2025 Form 40 booklet p.31); the model deducts income tax
    only. AL.json unmodeled: 'Alabama tax is overstated by 5% of NIIT - about $0-$100/yr at AGI <= $300k'.""")
def _al_niit(x):
    n = x.o["niit"]
    return {"ti": -n} if n > 0 else None


@effect("AL", "AL-FED-TAX-AFTER-CREDITS", "simplification", text="""
    The Alabama federal income tax deduction starts from Form 1040 line 22, i.e. after nonrefundable credits
    (Federal Income Tax Deduction Worksheet line 1, 2025 Form 40 booklet p.31). Documented: AL.json unmodeled
    item 2 ('federal tax after nonrefundable credits (Form 1040 line 22)') and docs/RULES.md section 4 (federal
    credits not modeled); PolicyEngine applies the Form 8880 saver's credit for
    the 401(k) deferral at low AGI (see FED-PE-CREDITS), which lowers the Alabama deduction by the same amount.
    Not reachable for this household (AGI far above the Form 8880 limit in wage years).""")
def _al_fed_credit(x):
    before = x.pex.get("income_tax_before_credits")
    fit = x.pe.get("federal_income_tax")
    if before is None or fit is None or sum(x.k401.values()) == 0:
        return None
    credit = before - fit
    return {"ti": credit} if credit > 0 and x.ti > 0 else None


# ---------------------------------------------------------------- Arizona

@effect("AZ", "AZ-SENIOR-DEDUCTION", "simplification", text="""
    A.R.S. 43-1022(35) (Laws 2026 ch. 140): Arizona subtracts the federal OBBBA senior deduction (IRC 151(d)(5)(C):
    $6,000 per spouse 65+, reduced by 6% of MAGI over $150,000 each, TY2025-2028). Not modeled (AZ.json unmodeled:
    'up to $150 per person-year (Jack in 2028 only within its window)'). Delta = the model's federal senior
    deduction.""")
def _az_senior(x):
    s = x.o["senior_deduction"]
    return {"ti": -s} if s > 0 else None


# ---------------------------------------------------------------- Colorado

CO_SS_FULL_AGI_JOINT = F(95000)   # C.R.S. 39-22-104(4)(f), TY2025+: full SS subtraction at 55-64 if AGI <= $95,000


def _co_parts(x):
    """(bug delta, documented delta) of Colorado taxable income per the pension/annuity + Social Security rules."""
    tss = _tss_pp(x)
    agi = x.o["agi"]
    bug = doc = F(0)
    for p in P:
        age = x.ages[p]
        if age < 55:
            continue
        cap = F(24000) if age >= 65 else F(20000)
        pens = _ret(x, p)
        model = tss[p] + min(pens, cap)                       # model: SS fully exempt + separate pension cap
        if age >= 65 or agi <= CO_SS_FULL_AGI_JOINT:
            law = tss[p] + min(pens, max(F(0), cap - tss[p]))  # SS in full, but it uses up the cap
            bug += model - law
        else:
            law = min(tss[p] + pens, F(20000))               # 55-64 above $95k: SS only within the $20k cap
            doc += model - law
    return bug, doc


def _co_positive(x, which):
    bug, doc = _co_parts(x)
    if x.ti > 0:
        d = bug if which == "bug" else doc
        return {"ti": d} if d else None
    raw = _raw_ti(x)                                         # model's taxable income floored at 0: start below 0
    if which == "bug":
        d = max(F(0), raw + bug) - x.ti
    else:
        d = max(F(0), raw + bug + doc) - max(F(0), raw + bug)
    return {"ti": d} if d else None


@effect("CO", "CO-SS-USES-PENSION-CAP", "model_bug", text="""
    Colorado's Social Security subtraction (full amount at 65+, and at 55-64 when AGI <= $95,000 joint) is part of
    the pension and annuity subtraction: 'Any subtraction claimed for Social Security benefits will reduce the
    subtraction an individual can claim for any other pension and annuity income' (CDOR Income Tax Topics: Social
    Security, Pensions, and Annuities, rev. Jan 2025, p.3; C.R.S. 39-22-104(4)(f)). CO.json encodes Social
    Security as 'exempt' plus a separate $20,000/$24,000 per-person pension cap, and its unmodeled list calls the
    65+ case exact ('exact in 2031, when Jill is 65'). Per person with taxable SS t and pension/IRA income y the
    model subtracts t + min(y, cap), the statute t + min(y, max(0, cap - t)). For this household: 2031-32, Jill
    65 with ~$12,750 taxable SS and her pension -> subtraction overstated by ~$10,750, Colorado tax understated by
    ~$400-$470/yr; from 2033 Jack's taxable SS (> $24,000) also wipes out his $24,000 cap on IRA withdrawals and
    conversions -> ~$35,000 overstated, ~$1,300-$1,550/yr (4.4%, less under the 2027+ Amendment 87 bands).""")
def _co_bug(x):
    return _co_positive(x, "bug")


@effect("CO", "CO-SS-55-64-AGI-TEST", "simplification", text="""
    C.R.S. 39-22-104(4)(f) (TY2025+): a spouse aged 55-64 subtracts Social Security in full only if AGI <=
    $95,000 (joint); above that the taxable benefits share his/her $20,000 pension cap (CDOR Income Tax Topics:
    Social Security, Pensions, and Annuities, Jan 2025, p.3). CO.json unmodeled: 'File treats SS as fully exempt,
    overstating subtractions by up to ~$880/yr in 2028-2030 when AGI > $95k'.""")
def _co_doc(x):
    return _co_positive(x, "doc")


@effect("CO", "CO-SENIOR-DEDUCTION", "simplification", text="""
    Colorado starts from federal taxable income (C.R.S. 39-22-104(1.7)), which is reduced by the OBBBA senior
    deduction (IRC 151(d)(5)(C), $6,000 per spouse 65+, phased out 6% of MAGI over $150k, TY2025-2028) with no
    Colorado addback. CO.json unmodeled: ''federal' standard deduction here omits it - up to $264 per person-year
    (Jack in 2028)'. Delta = the model's federal senior deduction.""")
def _co_senior(x):
    s = x.o["senior_deduction"]
    return {"ti": -s} if s > 0 else None


@effect("CO", "CO-HIGH-INCOME-ADDBACK-KEEPS-2000", "simplification", text="""
    C.R.S. 39-22-104(3)(p) (CDOR Individual Income Tax Guide, Jan 2026): above $300,000 of AGI only the standard
    deduction in excess of $2,000 (joint, TY2026+) is added back; the model removes the whole deduction. CO.json
    unmodeled: 'High-income add-back keeps $2,000 in law but the model drops the whole deduction above $300,000
    AGI: ~$88/yr overstated'.""")
def _co_addback(x):
    st, agi = x.st, x.o["agi"]
    if st["stdPhaseThr"] is None or agi <= st["stdPhaseThr"]:
        return None
    model_std = max(F(0), st["stdAmt"] - st["stdPhaseRate"] * (agi - st["stdPhaseThr"]))
    law_std = min(st["stdAmt"], F(2000))
    d = model_std - law_std
    return {"ti": d} if d else None


# ---------------------------------------------------------------- Connecticut (2026 Form CT-1040 instructions)

def _ct_tab_a(a) -> F:       # Table A, MFJ: $24,000 less $1,000 per $1,000 or fraction of CT AGI over $48,000
    return max(F(0), F(24000) - 1000 * _ceil_steps(a - 48000, 1000))


def _ct_tab_c(a) -> F:       # Table C, MFJ: $50 per $5,000 or fraction of CT AGI over $100,500, max $500
    return min(F(500), F(50 * _ceil_steps(a - 100500, 5000)))


def _ct_tab_d(a) -> F:       # Table D, MFJ
    if a <= 210000:
        return F(0)
    if a <= 300000:
        return F(50 * _ceil_steps(a - 210000, 10000))
    if a <= 400000:
        return F(500)
    if a <= 690000:
        return F(500 + 180 * _ceil_steps(a - 400000, 10000))
    if a <= 1000000:
        return F(5900)
    return min(F(6800), F(5900 + 100 * _ceil_steps(a - 1000000, 10000)))


# Table E, MFJ: (CT AGI more than, less than or equal to, decimal)
_CT_TAB_E = [(24000, 30000, "0.75"), (30000, 30500, "0.70"), (30500, 31000, "0.65"), (31000, 31500, "0.60"),
             (31500, 32000, "0.55"), (32000, 32500, "0.50"), (32500, 33000, "0.45"), (33000, 33500, "0.40"),
             (33500, 40000, "0.35"), (40000, 40500, "0.30"), (40500, 41000, "0.25"), (41000, 41500, "0.20"),
             (41500, 50000, "0.15"), (50000, 50500, "0.14"), (50500, 51000, "0.13"), (51000, 51500, "0.12"),
             (51500, 52000, "0.11"), (52000, 96000, "0.10"), (96000, 96500, "0.09"), (96500, 97000, "0.08"),
             (97000, 97500, "0.07"), (97500, 98000, "0.06"), (98000, 98500, "0.05"), (98500, 99000, "0.04"),
             (99000, 99500, "0.03"), (99500, 100000, "0.02"), (100000, 100500, "0.01")]


def _ct_tab_e(a) -> F:
    for lo, hi, d in _CT_TAB_E:
        if lo < a <= hi:
            return F(d)
    return F(0)


def _ct_share(agi) -> F:     # Pension and Annuity Phase-Out Table, MFJ, by federal AGI
    for below, sh in [(100000, "1"), (105000, "0.85"), (110000, "0.70"), (115000, "0.55"), (120000, "0.40"),
                      (125000, "0.25"), (130000, "0.10"), (140000, "0.05"), (150000, "0.025")]:
        if agi < below:
            return F(sh)
    return F(0)


def _ct_law(x, conv_subtracted: bool) -> F:
    agi, tss, ben = x.o["agi"], x.o["taxable_social_security"], x.ss
    if agi >= 100000 and ben > 0:             # line 41 worksheet: taxable SS less 25% x min(benefits, line 9)
        l9 = max(F(0), (agi - tss) + ben / 2 - 32000)
        ss_sub = max(F(0), tss - min(ben, l9) / 4)
    else:
        ss_sub = tss
    ret = sum(x.pension.values()) + sum(x.ira.values()) + (x.conv if conv_subtracted else F(0))
    cagi = agi - ss_sub - ret * _ct_share(agi)
    ti = max(F(0), cagi - _ct_tab_a(cagi))
    t7 = sched(x.st["brackets"], ti) + _ct_tab_c(cagi) + _ct_tab_d(cagi)
    return t7 * (1 - _ct_tab_e(cagi))


@effect("CT", "CT-TAX-SCHEDULE-ON-CT-AGI", "simplification", text="""
    The exact 2026 CT-1040 Tax Calculation Schedule (instructions rev. 12/26, pp.19-25): Table A exemption, Table C
    2% add-back, Table D recapture and Table E personal credit are all looked up on CONNECTICUT AGI (after the
    line 41 Social Security adjustment and the line 48b pension/IRA subtraction), in steps 'or fraction thereof';
    Social Security is only partly exempt when federal AGI >= $100,000 (line 41 worksheet: taxable SS less 25% x
    min(benefits, worksheet line 9)). The model keys Tables A/C/D on federal AGI with linear ramps, exempts all
    Social Security and has no Table E. All documented: CT.json unmodeled items 1-3 (Tables A/C/D on CT AGI, up to
    ~$1,080/yr of exemption and $500 of add-back; Social Security above $100k AGI, ~$300-$600/yr; Table E personal
    credit, ~$100-$300/yr) and the CT.json source note on step schedules (half a step: $25/$25/$90). One effect
    because the items interact (Table E is a share of the tax after Tables C/D) and offset each other in matching
    cases. Roth conversions subtracted as IRA distributions (Form 1040 line 4b), as the model does.""")
def _ct_schedule(x):
    d = _ct_law(x, True) - x.o["state_income_tax"]
    return {"tax": d} if abs(d) > F(1, 100) else None


@effect("CT", "CT-PE-ROTH-CONVERSION-NOT-SUBTRACTED", "oracle_quirk", text="""
    CT-1040 line 48b / Pension and Annuity Worksheet line 2 (2026 instructions p.24): 'Enter 100% of the amount of
    IRA (other than a Roth IRA), reported on federal Form 1040 ... Line 4b', subject to the MFJ federal-AGI
    phase-out table (CGS 12-701(a)(20)(B), 100% of IRA distributions from 2026). A traditional-to-Roth conversion is
    a distribution from a traditional IRA reported on Form 1040 line 4a/4b, so it qualifies. PolicyEngine does not
    subtract taxable_roth_conversions: its alternative run with the conversion entered as an IRA distribution
    (extra.alt_conversion_as_ira_distribution) equals the statutory computation. Delta = CT-1040 schedule with the
    conversion left in CT AGI minus with it subtracted.""")
def _ct_conv(x):
    if x.conv == 0:
        return None
    d = _ct_law(x, False) - _ct_law(x, True)
    return {"tax": d} if abs(d) > F(1, 100) else None


# ---------------------------------------------------------------- District of Columbia

DC_PE_BASIC_STD_GAP = F(650)   # see DC-PE-STANDARD-DEDUCTION


def _dc_income(x) -> dict:
    """Each spouse's DC AGI: federal AGI items of that spouse, Social Security excluded (DC exempts it)."""
    qd, lt = _qd_lt(x)
    return {p: _earn(x, p) + _ret(x, p) + qd[p] + lt[p] for p in P}


def _dc_law(x, extra_ded=F(0)) -> F:
    """D-40 line 20: joint return, or Calculation J (separately on the same return, deduction allocated freely)."""
    brs = x.st["brackets"]
    inc = _dc_income(x)
    total = inc["jack"] + inc["jill"] - x.st["deduction"] - extra_ded
    if total <= 0:
        return F(0)
    joint = sched(brs, total)
    if min(inc.values()) <= 0:                       # both spouses must have income
        return joint
    lo, hi = max(F(0), total - inc["jill"]), min(inc["jack"], total)
    a = min(max(total / 2, lo), hi)                  # schedule is convex: split taxable income as evenly as allowed
    return min(joint, sched(brs, a) + sched(brs, total - a))


@effect("DC", "DC-SEPARATE-ON-SAME-RETURN", "model_bug", text="""
    DC lets a married couple file separately on the same return (2025 D-40 booklet, filing status instructions:
    'Using this filing status may reduce the amount of tax you owe by allowing each spouse ... to take advantage of
    lower tax brackets'; Schedule S Calculation J: each spouse's own federal AGI, and the standard deduction 'You may
    allocate this amount as you wish'), each spouse using the full rate schedule (D.C. Code 47-1806.03). The
    model taxes the couple's combined income on one schedule and DC.json does not mention the option. For this
    household: wage years 2026-2028 (two earners) -> DC tax overstated by ~$1,600/yr; 2031+ (Jill's $22k-24k
    pension) ~$750-800/yr; 0 when only Jack has DC-taxable income. Delta = min(joint, best separate split) - joint,
    with the published $30,000 basic deduction plus $1,650 per spouse 65+.""")
def _dc_sep(x):
    d = _dc_law(x) - x.o["state_income_tax"]
    return {"tax": d} if abs(d) > F(1, 100) else None


@effect("DC", "DC-PE-STANDARD-DEDUCTION", "oracle_quirk", text="""
    OTR Notice of Oct. 1, 2026 Tax Changes (FY2027 Budget Support Act): for TY2026 the DC basic standard deduction
    is $30,000 for married filing jointly and for married filing separately on a combined return (COLA only from
    2027; D.C. Code 47-1801.04(44)). PolicyEngine uses $30,650 (DC taxable income $650 lower in every DC case of
    the grid, with or without spouses 65+), i.e. the 2025 $30,000 uprated like the federal standard deduction
    (x 32,200/31,500, rounded down to $50). Delta = statutory DC tax with a $650 larger deduction minus without.""")
def _dc_std(x):
    d = _dc_law(x, DC_PE_BASIC_STD_GAP) - _dc_law(x)
    return {"tax": d} if abs(d) > F(1, 100) else None


# ---------------------------------------------------------------- Delaware (30 Del. C. 1102, 1106, 1108, 1110)

def _de_returns(x, by_case: bool):
    """(joint tax, combined-separate tax) after credits. by_case: dividends/gains owned as in the grid case (Jack);
    else half each, as the model's 'investment_income' (SCHEMA.md)."""
    law = x.law
    ex = law["income_base"]["retirement_exclusions"][0]
    cap, min_age = F(ex["cap_per_person"]), F(str(ex["min_age"]))
    ded = law["deductions"]
    std_joint, senior = F(ded["standard_deduction_mfj"]), F(ded["senior_exemption_per_person"])
    cr = law["credits"]
    pcred, scred, sage = F(cr["personal_credit_per_person"]), F(cr["senior_credit_per_person"]), cr["senior_age"]
    qd, lt = _qd_lt(x)
    inv_total = x.qd + x.lt
    inc, excl, d_sep, c_sep = {}, {}, {}, {}
    for p in P:
        inv = qd[p] + lt[p] if by_case else inv_total / 2
        inc[p] = _earn(x, p) + _ret(x, p) + inv
        excl[p] = min(cap, _ret(x, p) + inv) if x.ages[p] >= min_age else F(0)
        d_sep[p] = std_joint / 2 + (senior if x.ages[p] >= int(ded.get("senior_age", 65)) else 0)
        c_sep[p] = pcred + (scred if x.ages[p] >= sage else 0)
    brs = x.st["brackets"]
    ti_joint = max(F(0), sum(inc.values()) - sum(excl.values()) - sum(d_sep.values()))
    joint = max(F(0), sched(brs, ti_joint) - sum(c_sep.values()))
    sep = sum(max(F(0), sched(brs, max(F(0), inc[p] - excl[p] - d_sep[p])) - c_sep[p]) for p in P)
    return joint, sep


@effect("DE", "DE-COMBINED-SEPARATE", "simplification", text="""
    Delaware filing status 4, married filing combined separate (30 Del. C. 1102; 2025 PIT-RES instructions): each
    spouse applies the full rate schedule to his/her own income with a $3,250 standard deduction (+$2,500 if 65+)
    and his/her own $110 (+$110 at 60+) credits; the couple keeps the lower of joint and status 4. DE.json
    unmodeled: 'overstates tax by up to ~$1,000/yr when both spouses have income above ~$9,400' (maximum $1,016.50:
    the 0-$60,000 brackets used twice). Computed with the model's half-each split of dividends and gains.""")
def _de_sep(x):
    joint, sep = _de_returns(x, False)
    d = min(joint, sep) - joint
    return {"tax": d} if abs(d) > F(1, 100) else None


@effect("DE", "DE-INVESTMENT-INCOME-OWNER", "simplification", text="""
    The age-60+ exclusion (30 Del. C. 1106(b)(3); $12,500 per spouse of pensions and eligible retirement income,
    which includes dividends and capital gains) is per person and follows ownership. The model's schema
    (SCHEMA.md 'investment_income' = the person's HALF of dividends and long-term gains; DE.json exclusion note and
    unmodeled item 2 'joint accounts split 1/2 each') assumes joint ownership; the grid case gives all dividends and gains
    to Jack (INTERFACE.md: a bare number belongs to the first person), so PolicyEngine gives Jill no exclusion on
    them. Not a law difference: an input-attribution difference. For this household the taxable accounts are
    individual, ~60/40 Jack/Jill (household.json), so the half-each split gives Jill ~10% too much of the
    dividends+gains: $0 in 2026-28 (both spouses under the cap), ~$90-$150/yr in conversion years (Jack's cap
    already full) - undocumented magnitude, flagged in the audit report.
    Delta = lower of joint/status 4 with the case's ownership minus with the model's half-each split.""")
def _de_owner(x):
    jm, sm = _de_returns(x, False)
    jc, sc = _de_returns(x, True)
    d = min(jc, sc) - min(jm, sm)
    return {"tax": d} if abs(d) > F(1, 100) else None


# ---------------------------------------------------------------- Arkansas (A.C.A. 26-51-201(a)(4), Act 1 of 2026 1st Ex. Sess.)

def _ar_rate_tax(x, ti) -> F:
    """26-51-201(a)(4): (A) table for net income <= $94,700, (B) 2% to $4,700 + 3.7% above, less (C) the bracket
    adjustment ($290 down to $10 in $100 steps) for $94,701-$97,600."""
    if ti <= 0:
        return F(0)
    if ti <= 94700:
        return sched(x.st["brackets"], ti)
    t = F("0.02") * 4700 + F("0.037") * (ti - 4700)
    if ti <= 97600:
        t -= 10 * _ceil_steps(F(97601) - ti, 100)
    return t


def _ar_law(x, hsa_deducted: bool = True) -> F:
    """Lower of the joint return and filing status 4 (separately on the same return), after personal credits."""
    ex = x.law["income_base"]["retirement_exclusions"][0]
    cap, min_age = F(ex["cap_per_person"]), F(str(ex["min_age"]))
    std_each = F(x.law["deductions"]["standard_deduction_mfj"]) / 2
    ltcg_incl = 1 - F(x.law["income_base"]["ltcg_exclusion_rate"])
    qd, lt = _qd_lt(x)
    inc, n_special = {}, 0
    for p in P:
        r = _ret(x, p)
        excl = min(cap, r) if x.ages[p] >= min_age else F(0)
        inc[p] = _earn(x, p) + (0 if hsa_deducted else x.hsa[p]) + r - excl + qd[p] + ltcg_incl * lt[p]
        if x.ages[p] >= 65 and excl == 0:
            n_special += 1                                   # '65 Special' credit
    total = inc["jack"] + inc["jill"]
    joint = _ar_rate_tax(x, total - min(2 * std_each, max(F(0), total)))
    best = joint
    if min(inc.values()) >= 0:                               # a spouse with negative income forces a joint return
        best = min(joint, sum(_ar_rate_tax(x, inc[p] - min(std_each, inc[p])) for p in P))
    return max(F(0), best - x.credits - 29 * n_special)


@effect("AR", "AR-HIGH-INCOME-TABLE-STATUS-4-65-SPECIAL", "simplification", text="""
    Exact Arkansas 2026 tax under A.C.A. 26-51-201(a)(4) (Act 1 of the 2026 First Extraordinary Session): net
    income > $94,700 uses 2% on the first $4,700 and 3.7% above, less the $290-$10 bracket adjustment up to $97,600;
    filing status 4 (married filing separately on the same return, $2,470 standard deduction each, each spouse's
    own table; 2025 AR1000F instructions p.14) when lower; the '65 Special' $29 credit for a spouse 65+ claiming no
    retirement exemption. The model uses the (a)(4)(A) table for any joint net income and no status 4 or 65 Special
    credit. AR.json unmodeled items 1-2 ('net error of this file roughly -$370 to +$290/yr'; '65 Special ... at
    most $58/yr'). One effect because the items interact (status 4 changes which table applies).""")
def _ar_exact(x):
    d = _ar_law(x) - x.o["state_income_tax"]
    return {"tax": d} if abs(d) > F(1, 100) else None


@effect("AR", "AR-PE-NO-HSA-ADJUSTMENT", "oracle_quirk", text="""
    Arkansas allows the HSA contribution adjustment (2025 AR1000F/AR1000NR instructions, line 24 adjustments:
    'Payments to HSA', Form AR1000ADJ). PolicyEngine does not subtract the HSA contribution (entered as
    health_savings_account_ald) from Arkansas income, on joint or status-4 returns: e.g. AR-TL-2029 (Jill's $4,000
    HSA, joint return forced) is $148 x 3.7% higher. Delta = statutory tax with the HSA contribution added back
    minus without.""")
def _ar_hsa(x):
    if sum(x.hsa.values()) == 0:
        return None
    d = _ar_law(x, False) - _ar_law(x, True)
    return {"tax": d} if abs(d) > F(1, 100) else None
