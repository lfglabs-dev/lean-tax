"""Federal quantities (Tax-Calculator 6.9.1 and PolicyEngine-US 2.235.1)."""
from fractions import Fraction as F

from leantax.fidelity_effects import effect
from leantax.fidelity import sched


@effect("federal", "FED-AMT", "simplification", quantity="federal_income_tax", oracle="any", text="""
    Alternative minimum tax (Form 6251) is not modeled (docs/RULES.md section 4, 'Not modeled: ... AMT'). Both
    oracles add Tax-Calculator's AMT (TC extra.amt). It only binds here at very large capital gains ($1.29M).""")
def _amt(x):
    amt = x.tcx.get("amt") or F(0)
    return {"tax": amt} if amt > 0 else None


@effect("federal", "FED-QDCG-SMALLER-OF", "model_bug", quantity="federal_income_tax", oracle="any", text="""
    IRC 1(h)(1) caps the tax at the regular-schedule tax on all taxable income ('shall not exceed'); the
    Qualified Dividends and Capital Gain Tax Worksheet (Form 1040 instructions, line 25) takes the SMALLER of
    the preferential computation and the regular tax on taxable income. docs/RULES.md section 4 and
    LeanTax.federalTax always use Brackets(ord) + F(TI) - F(ord). The two differ when gains sit above the 0%
    capital-gains breakpoint ($98,900 in 2026) but inside the 12% ordinary bracket (up to $100,800): there 15%
    exceeds 12%. In TY2026 the maximum is 3% x $1,900 = $57. Projected bracket indexing raises it to $66 in 2031.""")
def _qdcg_min(x):
    regular = sched(x.fed["brackets"], x.o["taxable_income"])
    ours = x.o["federal_income_tax"]
    return {"tax": regular - ours} if regular < ours else None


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
