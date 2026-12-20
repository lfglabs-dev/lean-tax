"""Federal quantities (Tax-Calculator 6.9.1 and PolicyEngine-US 2.235.1)."""
from fractions import Fraction as F

from fidelity.effects import effect


@effect("federal", "FED-AMT", "simplification", quantity="federal_income_tax", oracle="any", text="""
    Alternative minimum tax (Form 6251) is not modeled (docs/RULES.md section 4, 'Not modeled: ... AMT'). Both
    oracles add Tax-Calculator's AMT (TC extra.amt). It only binds here at very large capital gains ($1.29M).""")
def _amt(x):
    amt = x.tcx.get("amt") or F(0)
    return {"tax": amt} if amt > 0 else None


@effect("federal", "FED-PE-CREDITS", "simplification", quantity="federal_income_tax", oracle="pe", text="""
    Credits are not modeled (docs/RULES.md section 4, 'Not modeled: ... credits'). PolicyEngine applies a
    nonrefundable credit here (income tax before credits minus income tax): the retirement savings
    contributions credit (Form 8880, 'Saver's credit') for 401(k) deferrals at AGI below the 2026 Form 8880 limit.
    Tax-Calculator 6.9.1 does not compute it (its credit is 0 in every case). Not reachable for this household
    (AGI far above the Form 8880 limit in wage years).""")
def _pe_credits(x):
    before = x.pex.get("income_tax_before_credits")
    fit = x.pe.get("federal_income_tax")
    if before is None or fit is None or sum(x.k401.values()) == 0:
        return None
    credit = before - fit      # both exclude NIIT; before-credits includes AMT
    return {"tax": -credit} if credit > 0 else None
