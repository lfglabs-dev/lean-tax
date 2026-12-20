"""The detailed states of the grid (CA, TX, FL, WA, PA, IL, NY): CA, TX, FL and WA match PolicyEngine exactly."""
from fractions import Fraction as F

from fidelity.effects import effect
from fidelity.harness import sched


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
