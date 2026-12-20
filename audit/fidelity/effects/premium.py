"""Medicare premiums as the model and as PolicyEngine see them (shared by the ID, MO, NJ and WI effects).

The model charges the household Part B + Part D premiums (docs/RULES.md section 5) at the IRMAA tier of the MAGI
two years earlier; a one-year case has no such MAGI, so `LeanTax.Fidelity` uses this year's AGI
(`medicare_premiums_household`). PolicyEngine imputes only the Part B premium (the case does not give premiums), at
the tier of this year's MAGI deflated by two years of inflation, which is the grid's guess for the lookback.
The difference is an oracle difference, never a law difference: the state laws subtract premiums actually paid.
"""
from __future__ import annotations

from fractions import Fraction as F

from leantax.compile_case import load, q
from fidelity.harness import ROOT

_MED = load(ROOT / "inputs/law/2026/medicare.json")
_INFL = q(load(ROOT / "inputs/assumptions.json")["inflation"])


def pe_part_b_each(x) -> F:
    """Annual Part B premium (standard + IRMAA) PolicyEngine imputes to one person 65+ (CMS 2026 amounts of
    inputs/law/2026/medicare.json), at the tier of this year's AGI deflated by two years of inflation."""
    magi = x.o["agi"] / (1 + _INFL) ** 2
    k = 0
    for i, (thr, inc) in enumerate(zip(_MED["irmaa_thresholds_mfj"], _MED["threshold_inclusive"])):
        if (magi >= thr) if inc else (magi > thr):
            k = i + 1
    return 12 * q(_MED["part_b_monthly_by_tier"][k])


def pe_premiums(x) -> dict:
    """PolicyEngine's premium per spouse (0 below 65)."""
    each = pe_part_b_each(x)
    return {p: (each if x.ages[p] >= 65 else F(0)) for p in ("jack", "jill")}


def model_premium(x) -> F:
    """The household's Medicare premiums in the model's state input `prem`: Part B + D at the IRMAA tier of the
    lookback MAGI (this year's AGI here). No HSA withdrawals in a grid case, so all of it is out of pocket."""
    return x.o["medicare_premiums_household"]
