# Deltas: where this model differs from Owl's case and from the law

The Lean proofs are about the model written in `docs/RULES.md`. This file lists every known way that model differs
from (1) the base case it is anchored on, (2) the tax law, and (3) what the statutory audit found.

## 1. Base case vs Owl's `Case_jack+jill`

Values come from Owl's `examples/Case_jack+jill.toml` and `HFP_jack+jill.xlsx` at commit 3220bc1. Only the values
were used; no Owl code. All of them are editable in `inputs/household.json` and `inputs/assumptions.json`.

| Item | Owl's case | This model | Why |
|---|---|---|---|
| Home state | TN | CA | The mission asks for a California household that may move |
| Horizon | Lifetime plan | TY2026–2031 (6 years) | Mission scope |
| Objective | Maximize spending or bequest | Maximize terminal wealth (RULES §8), above a fixed after-tax spending floor ($100,000 in 2026, inflated) | Mission scope |
| Returns | Owl's "conservative" fixed rates with a glide path | The same fixed rates blended at the initial allocations (Jack 60/40 → 5.2%, Jill 50/50 → 5.0%); no glide path | Deterministic and short horizon |
| Wages | 2026–2028 | 2026–2028 (unchanged); `multi_move_col` ties the 2026–2027 wages to living in CA | Mission's optional CA-wage rule |
| Moves | Not modeled | 0, 1 or several moves among 50 states + DC, move cost, optional cost-of-living scaling | Mission scope |
| Terminal value | — | Lots + Roth + 70% of IRA and HSA (heirs' rate 30%); the vacation condo and remaining mortgage are constant and reported apart | Makes the objective a single number |

## 2. Simplifications of the law (documented in RULES.md and in each state file's `unmodeled` list)

- Jack's $100,000 annual Roth conversion cap is an editable household constraint from Owl.
- Social Security uses the annual earnings test with even wages and inflation as a proxy for wage growth.
  The special monthly retirement rule and benefit recalculation at full retirement age are outside this case.
  Medicare enrollment and age 65 coincide for both spouses, who have January birthdays.
- Federal: no itemized deductions, credits, or AMT; no Tax Table rounding below $100,000 (the rate-schedule
  formula is used, as in Tax-Calculator and PolicyEngine); all gains are long-term.
- State: residence-based only (the old state taxes nothing after a move); no local income taxes; each state's
  `unmodeled` list in `inputs/law/2026/states/<XX>.json` names what is left out.
- End of horizon: Medicare premiums for 2032–2033 depend on 2030–2031 MAGI but fall outside the horizon, so the
  model never charges them. Plans can therefore put more income into 2030–2031 than a longer horizon would allow.
- Senior deduction (OBBBA §70103) applies to TY2025–2028 only, as enacted.
- Law after 2026 is the 2026 law indexed by the inflation assumption (`index_law_after_2026`).

## 3. Model bugs found by the statutory audit (not fixed)

Source: `evidence/fidelity/README.md` (5,668 one-year cases vs Tax-Calculator and PolicyEngine). These one-year discrepancies remain after the household corrections.

| Bug | Direction | Size |
|---|---|---|
| Federal: capital-gains tax not capped at the regular tax on all income (IRC §1(h)(1), "smaller of") | tax too high | $57 maximum in 2026, rising to $66 in projected 2031 |
| NY supplemental tax keyed on federal AGI instead of NY AGI | too high | ~$175–$3,071/yr |
| AL: no itemized deduction for employee FICA | too high | $439–$458/yr, wage years only |
| CO: Social Security does not use up the pension cap | too low | $400–$1,550/yr from 2031 |
| DC: no "married filing separately on the same return" | too high | ~$750–$1,600/yr |
| ID: no Medicare premium deduction | too high | $140–$400/yr |
| MO: tax not figured per spouse; no health/Medicare premium subtraction | too high | ≤ $181/yr and $115–$230/yr |
| NJ: pension exclusion tiers in the wrong order; no medical-expense deduction | too high | ~$276/yr and ~$100/yr |
| WI: no Medicare premium or IRMAA subtraction | too high | $130–$310/yr |

The household's home state, CA, has no difference over $1. Two notes in the law files are wrong and were left
as they are, so the certified inputs stay byte-identical: `CO.json` `unmodeled` item 2 calls 2031 exact (see the CO
row), and `NY.json` calls its recapture encoding "exact otherwise" (see the NY row).

The `multi_move_col` optimum ends in Mississippi. MS had only 46 fidelity cases, and its state file documents that
the model applies one $10,000 zero bracket where Mississippi gives each spouse one, which overstates the tax by up to $400 a
year when both spouses have taxable income (`inputs/law/2026/states/MS.json`, `evidence/fidelity/summary_states.csv`).
That error overstates tax, so it lowers the model's value of Mississippi; as explained below, one-year differences still do not bound the gap to a fully statutory optimum.

### What the audit can establish

The missing federal cap can overstate tax when the 15% gains rate overlaps the 12% ordinary bracket.
In 2026 the overlap is $100,800 − $98,900, giving $57 at 3%. In projected 2031 it is
$115,700 − $113,500, giving $66. These are annual tax differences. The audit establishes no bound
on the difference between the model optimum and a full statutory optimum. A changed tax payment
can alter future balances, the choice of residence and subsequent exposure to cliffs.
