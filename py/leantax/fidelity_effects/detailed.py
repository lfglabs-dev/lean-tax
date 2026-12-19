"""The detailed states of the grid (CA, TX, FL, WA, PA, IL, NY): CA, TX, FL and WA match PolicyEngine exactly."""
from fractions import Fraction as F

from leantax.fidelity_effects import effect
from leantax.fidelity import sched


# ---------------------------------------------------------------- Illinois

@effect("IL", "IL-SENIOR-EXEMPTION-ABOVE-500K", "simplification", text="""
    35 ILCS 5/204(g): no exemption allowance at all when federal AGI exceeds $500,000 (MFJ). The model encodes the
    loss of the two $2,925 basic allowances as a $289.58 recapture but keeps the $1,000 additional allowance per
    spouse 65+ (IL.json unmodeled: '+$49.50 per 65+ spouse ... only in $500k+ years').""")
def _il_senior(x):
    if x.o["agi"] <= 500000:
        return None
    n = x.n_age(65)
    return {"tax": F("0.0495") * 1000 * n} if n else None


# ---------------------------------------------------------------- Pennsylvania

@effect("PA", "PA-HSA-DEDUCTION", "oracle_quirk", text="""
    PA allows HSA contributions (PA-40 Schedule O, deductions for MSA/HSA contributions; employer/payroll HSA
    contributions are excluded from compensation), so the model has no HSA add-back (PA.json). PolicyEngine taxes
    the contributions: its PA tax is exactly 3.07% x HSA contributions higher.""")
def _pa_hsa(x):
    h = sum(x.hsa.values())
    return {"ti": h} if h else None


def _pa_forgiven(e: F) -> F:
    """Share of PA tax forgiven (Schedule SP, married couple, no dependents): 100% up to $13,000 of eligibility
    income, then 10 points less per $250 step, nothing above $15,250."""
    if e <= 13000:
        return F(1)
    steps = -((-(e - 13000)) // 250)          # ceil
    return max(F(0), 1 - F(steps, 10))


@effect("PA", "PA-TAX-FORGIVENESS", "simplification", text="""
    PA tax forgiveness (Schedule SP, 72 P.S. 7304) is not modeled (PA.json unmodeled: 'a married couple with
    eligibility income up to $13,000 is fully forgiven, with 10% steps to $15,250 ... at most about $468/yr').
    Eligibility income here = PA-taxable income (dividends, gains); retirement income (IRA distributions, Roth
    conversions, pensions, Social Security) is not counted, as in PolicyEngine and the state file.""")
def _pa_sp(x):
    f = _pa_forgiven(x.ti)
    return {"tax": -f * x.o["state_income_tax"]} if f > 0 and x.o["state_income_tax"] > 0 else None


# ---------------------------------------------------------------- New York

NY_T1, NY_T2, NY_T3, NY_TOP = F(107650), F(161550), F(323200), F(2155350)


def _ny_rate_at(brs, ti):
    r = F(0)
    for lo, rt in brs:
        if ti > lo:
            r = F(rt)
    return r


def _ny_phase(over) -> F:
    """Phase-in fraction of the IT-201 tax computation worksheets: (NYAGI - threshold) / 50,000, 4 decimals."""
    if over <= 0:
        return F(0)
    if over >= 50000:
        return F(1)
    return F(round(over / 50000 * 10000), 10000)


def ny_supplemental_exact(brs, nyagi, ti) -> F:
    """Tax Law 601(d-5)(1) as computed by the 2026 IT-201-I MFJ tax computation worksheets 1-3, which test line 33
    (NEW YORK AGI) and line 38 (NY taxable income): worksheet 1 (TI <= $161,550): (5.4% x TI - T(TI)) x phase;
    worksheet 2 (TI $161,550-$323,200, NY AGI > $161,550): $333 + $807 x phase; worksheet 3 (TI $323,200-
    $2,155,350, NY AGI > $323,200): $1,140 + $3,071 x phase; phase = min(NY AGI - threshold, 50,000) / 50,000
    rounded to 4 decimals. Returns the amount added to the rate-schedule tax T(TI)."""
    if nyagi <= NY_T1 or ti > NY_TOP:
        return F(0)
    if ti <= NY_T2:                                   # worksheet 1, flat rate of the $27,900-$161,550 band
        r4 = _ny_rate_at(brs, F(27901))
        return (ti * r4 - sched(brs, ti)) * _ny_phase(nyagi - NY_T1)
    if ti <= NY_T3:                                   # worksheet 2
        return F(333) + F(807) * _ny_phase(nyagi - NY_T2)
    return F(1140) + F(3071) * _ny_phase(nyagi - NY_T3)  # worksheet 3


def _ny_model_recap(x, ti_test: bool) -> F:
    agi, out = x.o["agi"], F(0)
    for thr, (rate, cap) in x.st["recaptures"]:
        if ti_test and thr > NY_T1 and x.ti <= thr:   # tiers 2 and 3 need taxable income above their threshold
            continue
        out += min(cap, rate * max(F(0), agi - thr))
    return out


@effect("NY", "NY-SUPPLEMENTAL-TI-TEST", "simplification", text="""
    NY supplemental tax (Tax Law 601(d-5)(1); IT-201-I worksheets 2 and 3): tiers 2 and 3 apply only when NY
    taxable income (line 38) exceeds $161,550 /
    $323,200; the model keys every tier on AGI alone. NY.json unmodeled documents this ('overstates NY tax by
    min($807, ...)') for tier 2; the same holds for tier 3 (up to $3,071) when AGI > $323,200 >= taxable
    income.""")
def _ny_ti_test(x):
    d = _ny_model_recap(x, True) - _ny_model_recap(x, False)
    return {"tax": d} if d else None


@effect("NY", "NY-SUPPLEMENTAL-ON-NY-AGI", "model_bug", text="""
    NY supplemental tax (Tax Law 601(d-5)(1)) phases in on NEW YORK AGI (2026 IT-201-I line 39: 'Is line 33 (your
    New York adjusted gross income) $107,650 or less?'; worksheets 1-3 test line 33), i.e. after the Social
    Security subtraction and the $20,000 pension/IRA exclusion; the model's recapture entries use FEDERAL AGI
    (SCHEMA.md 'recapture' is keyed on AGI), and NY.json calls the encoding 'exact otherwise'. Whenever NY AGI <
    federal AGI (taxable Social Security, pension/IRA/Roth-conversion exclusions: every retirement year) the model
    starts the phase-in too early: NY tax overstated by up to $333 (tier 1), $807 (tier 2) or $3,071 (tier 3).
    Delta = statutory worksheets on (NY AGI = model's NY base, NY taxable income) minus the model's AGI-keyed
    recapture with the taxable-income tests applied.""")
def _ny_nyagi(x):
    nyagi = x.o["state_base_floored"]
    exact = ny_supplemental_exact(x.st["brackets"], nyagi, x.ti)
    d = exact - _ny_model_recap(x, True)
    return {"tax": d} if abs(d) > F(1, 100) else None


# IT-201 instructions, household credit Table 2 (married filing jointly), column '2' (dependents plus one for you
# and one for your spouse: a couple, no dependents): (federal AGI up to, credit)
NY_HOUSEHOLD_CREDIT_MFJ_2 = [(5000, 105), (6000, 90), (7000, 80), (20000, 75), (22000, 70), (25000, 60),
                             (28000, 45), (32000, 25)]


@effect("NY", "NY-HOUSEHOLD-CREDIT", "simplification", text="""
    NY household credit (Tax Law 606(b), IT-201 line 40, Table 2 for married filing jointly: $105 down to $25 for
    a couple without dependents at federal AGI up to $32,000) is not modeled (NY.json unmodeled: 'NY household credit (federal
    AGI <= $32,000) ... $0 for this household').""")
def _ny_household(x):
    for top, amt in NY_HOUSEHOLD_CREDIT_MFJ_2:
        if x.o["agi"] <= top:
            return {"credit": amt}
    return None
