# Deltas: where this model differs from Owl's case and from the law

The Lean proofs are about the model written in `docs/RULES.md`. This file lists the known ways that model differs
from (1) the base case it is anchored on, (2) the tax law, and (3) what the statutory audit found.

## 1. Base case vs Owl's `Case_jack+jill`

Values come from Owl's `examples/Case_jack+jill.toml` and `HFP_jack+jill.xlsx` at commit 3220bc1. Only the values
were used; no Owl code. All of them are editable in `inputs/household.json` and `inputs/assumptions.json`.

| Item | Owl's case | This model | Why |
|---|---|---|---|
| Home state | TN | CA | The question is whether a California household should move |
| Horizon | Lifetime plan | TY2026–2031 (6 years) | Small enough to prove, long enough for conversions, IRMAA lookback and moves to interact |
| Objective | Maximize spending or bequest | Maximize terminal wealth (RULES §8), above a fixed after-tax spending floor ($100,000 in 2026, inflated) | One number to optimize, with a fixed standard of living |
| Returns | Owl's "conservative" fixed rates with a glide path | The same fixed rates blended at the initial allocations (Jack 60/40 → 5.2%, Jill 50/50 → 5.0%); no glide path | Deterministic and short horizon |
| Wages | 2026–2028 | 2026–2028 (unchanged); `multi_move_col` ties the 2026–2027 wages to living in CA | A job that cannot move: leaving early costs the wages |
| Moves | Not modeled | 0, 1 or several moves among 50 states + DC, move cost, optional cost-of-living scaling | The choice this model is about |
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

## 3. Remaining known differences (from the statutory audit)

Source: `evidence/fidelity/README.md` (5,668 one-year cases vs Tax-Calculator and PolicyEngine). The model errors that
audit first found are fixed (RULES §4 and §7). The audit now lists no model bug. What is left that could touch this household:

| Difference | Direction | Size |
|---|---|---|
| MO: tax by each spouse's share of income is replaced by 2 × schedule(TI/2) | too low | at most $181/yr; 0 when each spouse's share of taxable income is above $9,436 (the top bracket start) |
| MO: the premium subtraction is 85% of the premiums | too high when no benefits are withheld, too low when the taxable share of the benefits is below 85% | too high by about $17 per enrollee-year; too low by 4.7% × premiums × (85% − share), about $100 at most |
| DC, MS: investment income is split 50/50 between the spouses (the household owns it about 60/40 for Jack) | too low | about $45/yr in DC in retirement years, under $100/yr in MS |
| AL: the mortgage interest is not itemized (the loan's use is not stated, RULES §10) | too high | about $275-$310/yr in 2026-2028 |
| CA: earnings inside an HSA are taxed by California, not by the model | too low | roughly $50-$150/yr while living in CA |
| AR: 46 audit cases differ from PolicyEngine for a reason we did not find, on top of the simplifications in `AR.json` | unknown | $6-$84/yr unexplained; `AR.json` itself is off by about -$370 to +$290/yr |
| OR: two low-income audit cases (AGI about $70,000) where PolicyEngine subtracts no federal tax | likely the oracle | $63 and $217 |
| MN: the credit for two-earner couples is not modeled | too high | $77 in the audit's case, at most a few hundred dollars in 2026-2028 |

**What these can change.** In `free_1_move` and `high_gain_shock` the winner lives in Florida from 2026. Florida has no
income tax, a legal plan never pays a negative state tax, and neither the cost of living nor the federal tax depends on
the state there. So moving to any other state can at best tie with moving to Florida in the same year, and an error in
another destination's rules cannot change the winner. In `multi_move_col` the winner lives in Mississippi, so errors in the
states with a similar cost of living could. In `stay_ca` only California's rules matter.

Everything else the state files list in `unmodeled` still applies (for example NIIT and credits in Alabama's federal
tax deduction, Wisconsin's married couple credit, Colorado's senior deduction, NJ line 28b). Colorado's Social Security
above the pension cap for a spouse 55-64 with AGI over $95,000 is not reachable before 2033. The household's home state,
CA, has no difference over $1 with PolicyEngine, which does not tax HSA earnings either.

These are one-year differences. They do not bound the gap between the model optimum and a fully statutory optimum: a
changed tax payment can alter future balances, the choice of residence and later exposure to cliffs.
