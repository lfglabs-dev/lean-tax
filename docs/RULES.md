# Model rules (v1)

This file is the single written specification of the model. The Lean model (`lean/LeanTax/Model/*.lean`) and the
Python interpreter both follow it. Every number lives in `inputs/`; nothing below
hard-codes a dollar amount except where the law itself fixes it and the input file repeats it.

All arithmetic is exact (rationals). No floats anywhere in the model or the proof.

## 1. Horizon and people

- Six tax years, t = 0..5 ↔ TY2026..TY2031. Filing status: married filing jointly every year.
- A person is "65+" in year t if `birth_year + 65 ≤ year`. Medicare covers a person from that year on, for 12 months.

## 2. What the plan chooses (per year t)

| Decision | Symbol | Rule |
|---|---|---|
| State of residence (one of 50 states + DC) | `s_t` | Whole-year residence; a move happens on Jan 1 |
| Roth conversion, Jack's IRA → Jack's Roth | `conv_t ≥ 0` | `conv_t ≤ conversion_cap_t`; only owners listed in `household.json` may convert |
| IRA withdrawal, per spouse | `wira_t[p] ≥ 0` | |
| Roth withdrawal, per spouse | `wroth_t[p] ≥ 0` | tax-free (both spouses are past 59½ and the 5-year rule) |
| HSA withdrawal, per spouse | `whsa_t[p] ≥ 0` | owner must be 65+ to reimburse Medicare premiums, combined withdrawals ≤ premiums |
| Sale from each taxable lot | `sell_t[k] ≥ 0` | specific-lot identification (Treas. Reg. §1.1012-1(c)) |
| Spending | `spend_t` | `spend_t ≥ spending_floor_t` (section 6); spending more is allowed but lowers wealth |
| State tax paid | `stp_t` | `stp_t ≥ state_tax_owed_t` (section 7); paying more is allowed but lowers wealth |

Everything else is derived. The plan is legal when every amount is ≥ 0, no account goes negative, the caps above
hold, `spend_t` and `stp_t` are at least their floors, the number of moves is ≤ `max_moves`, and the year's cash flow
leaves a deposit ≥ 0 (section 6). In a plan file, omitted amounts are 0 and omitted `spending` / `stateTaxPaid` are
their smallest legal values (the floor, the tax owed), which is what an optimal plan pays. Writing the last two as
"at least" keeps the model monotone (more tax or more spending never helps); it does not change the optimum.

## 3. Accounts and timing (one year)

1. **Start of year:** withdrawals, sales and the conversion come out of the start-of-year balances.
   `ira'[p] = ira[p] − wira[p] − conv·[p converts]`, `roth'[p] = roth[p] − wroth[p] + conv·[p converts]`,
   `hsa'[p] = hsa[p] − whsa[p]`, `lot'[k] = lot[k] − sell[k]`. All must be ≥ 0.
2. **During the year:** remainders grow at that account's return for year t. Taxable lots grow at the *price* return
   (total return − dividend yield). Dividends `div = dividend_yield × Σ lot'[k]` are paid in cash.
   401(k) deferrals land in the employee's IRA and HSA contributions in the HSA at year end (no growth that year).
3. **End of year:** the cash surplus (section 6) is deposited as a new taxable lot with basis = deposit.

**Realized gain of a sale:** each lot keeps a basis ratio `ρ = basis/value`. Selling part of a lot leaves `ρ`
unchanged; a year of price growth `g` divides it by `1+g`. So the gain on `sell_t[k]` is `(1 − ρ_k(t)) · sell_t[k]`,
with `ρ_k(t)` known in advance. All gains are treated as long-term.

## 4. Federal tax (year t, parameters from `inputs/law/<year>/federal.json`)

```
wages      = Σ_p wage_t[p]                      (× [s_t = home] when wages are tied to the home state)
k401       = Σ_p k401_t[p]                      (only if that person has wages that year)
hsaC       = Σ_p hsa_contrib_t[p]
ira_dist   = Σ_p wira_t[p] + conv_t
ltcg       = Σ_k (1 − ρ_k(t)) · sell_t[k] + shock_gain_t
other      = wages − k401 − hsaC + pension_t + ira_dist + div + ltcg       (AGI without Social Security)
SS_t       = ssNoWages when location-tied wages are lost, otherwise ss
PI         = other + ½·SS_t                     (provisional income)
taxable SS = min(0.85·SS, 0.85·max(0, PI − 44,000) + min(0.5·SS, 0.5·min(max(0, PI − 32,000), 12,000)))
AGI = MAGI = other + taxable SS
deductions = std + add65·(# people 65+) + senior
senior     = Σ_{p 65+} max(0, 6,000 − 0.06·max(0, MAGI − 150,000))      (TY2025–2028 only; OBBBA §70103)
TI         = max(0, AGI − deductions)
pref       = min(TI, div + ltcg)                (qualified dividends + net capital gain)
ord        = TI − pref
with prefs = Brackets(ord) + [F(TI) − F(ord)]   (F = the 0/15/20% capital-gains schedule, stacked)
regular    = Brackets(TI)
income tax = min(with prefs, regular) = with prefs − max(0, with prefs − regular)    (IRC §1(h)(1); Form 1040 QDCG worksheet)
NIIT       = 0.038 · min(div + ltcg, max(0, MAGI − 250,000))
payroll    = Σ_p [0.062·min(wage_p, wage_base) + 0.0145·wage_p] + 0.009·max(0, wages − 250,000)
```

The "smaller of" matters when gains sit above the 0% capital-gains breakpoint but inside the 12% ordinary bracket:
there the 15% rate exceeds 12%, and the tax may not exceed the regular tax on all taxable income.

Not modeled (see `docs/DELTAS.md`): federal itemized deductions (the standard deduction is always taken), credits,
AMT, the Tax Table rounding below $100k (the rate-schedule formula is used, as in Tax-Calculator and PolicyEngine).
State itemized deductions are modeled only for Alabama (section 7).

**Social Security earnings test.** Before full retirement age (67 here), subtract $1 per $2 of the
claimant's gross wages above $24,480 in 2026, capped at that claimant's benefits. In the year the claimant
turns 67, apply $1 per $3 above $65,160 to wages earned before the birthday month. Assume even monthly
wages. Project both annual limits using inflation and round to the nearest $120. See the
[SSA earnings test](https://www.ssa.gov/oact/cola/rtea.html). Jill earns $85,000 in 2028, so the entire
$13,440.90 is withheld. Her benefits resume in 2029. She reaches 67 outside this horizon.

## 5. Medicare premiums (year t)

For each person 65+ in year t: `12 × (partB_base + partB_irmaa(tier) + partD_irmaa(tier))`, where the tier comes
from **MAGI two years earlier** (MAGI of t−2) against the MFJ thresholds in force in year t. Thresholds use
"greater than" except the top tier, which uses "greater than or equal to" (CMS tables). MAGI before 2026 is an input.

Under [42 USC §1395r(i)(3),(5)](https://www.law.cornell.edu/uscode/text/42/1395r), project the
first four individual thresholds from 2026 using inflation, round to the nearest $1,000, then double.
The highest individual threshold stays at $500,000 through 2027. Index it from 2028 using one year of
inflation in 2028, round to the nearest $1,000, then multiply by 1.5. Future values are projections.
For [IRC §223(d)(2)(C)(iv)](https://www.law.cornell.edu/uscode/text/26/223), this household enrolls
at 65. Only Jack can reimburse premiums in 2028–2030. Both HSAs qualify in 2031.

## 6. Cash flow (year t)

```
cash in  = wages + pension + SS + Σ wira + Σ wroth + Σ whsa + Σ sell + div + shock_proceeds
           (a conversion moves money between accounts; it is not cash)
cash out = spend_t + federal income tax + NIIT + payroll + stp_t (state tax paid) + Medicare premiums
         + mortgage payment + k401 + hsaC
deposit  = cash in − cash out            (must be ≥ 0)
spending_floor_t = spending_floor_2026 × (1+inflation)^t × COL(s_t)/COL(home)      (COL factor = 1 when COL is off)
                 + move_cost_2026 × (1+inflation)^t   if s_t ≠ s_{t−1} (s_{−1} = home state)
```

## 7. State tax (year t, parameters from `inputs/law/<year>/states/<XX>.json`, see `inputs/law/SCHEMA.md`)

The state program for one state and year reads 13 values of the household program, in this order: `agi`, `taxable_ss`,
`conv`, `wira_jack`, `wira_jill`, `ltcg`, `federal_income_tax`, `k401`, `div`, `wages_jack`, `wages_jill`, `prem`
(the year's Medicare premiums, §5) and `prem_oop = prem − whsa_jack − whsa_jill` (the part not paid from HSAs; §2
keeps it ≥ 0). Everything else is a constant of the year.

```
SSsub = taxable SS (exempt) | 0 (taxable) | taxable SS if AGI ≤ L (else 0) | taxable SS − min(taxable SS, r·max(0, AGI − L))
excl  = Σ per person, per entry in file order: the person's retirement income not yet excluded (pension, IRA
        withdrawals, conversion [Jack], half of div + ltcg, as the entry lists), capped, minus AGI tiers
base  = AGI + [addback 401k]·k401 + [addback HSA]·hsaC − SSsub − excl − ltcg_exclusion_rate·ltcg
        − federal tax deduction − premDed·prem_oop
        (NJ: base := base − max(0, prem − 1/50·base), after the exclusions)
ded   = std_kept + personal exemptions + senior exemptions + [AL: max(0, FICA + mortgage interest − std)]
std_kept = max(0, std − rate·max(0, X − thr))   X = federal AGI, or base for Wisconsin
TIs   = max(0, base − ded)
tax   = max(0, Brackets_s(TIs) + recapture − credits)  +  separate capital-gains tax (WA)  +  capital-gains surtax (MD)
        + state payroll tax on wages
```

Residence-based only: after a move, the old state taxes nothing (4 U.S.C. §114 protects retirement income; wages
are earned where the person lives). No local income taxes. State tax is never negative.

**Exclusions.** An entry applies to a person who is old enough, to the part of the person's income that earlier
entries did not exclude. Its cap is per person, or one cap for the couple (`joint_cap`), optionally reduced by
`reduction_per_dollar` of AGI above a threshold. Each AGI tier removes a share of the exclusion once AGI is above
its threshold (a cliff).
- Colorado (`cap_less_social_security`): a person's cap is reduced by that person's taxable Social Security (the
  household's `taxable_ss` times that person's share of the year's benefits), floored at 0. The entries of one
  person share one cumulative cap: the second entry adds `max(0, 24,000 − t) − max(0, 20,000 − t)`.
- New Jersey (`agi_tiers_on_total_income`): up to the first tier the exclusion is `min(income of spouses 62+,
  100,000)`. In a tier that keeps the share q it is `min(income of spouses 62+, q × pension, IRA and conversion
  income of both spouses)`, not capped at $100,000 (NJ-1040 line 28a). The tiers are nested gates on AGI.

**Premiums and itemizing.**
- `premDed`: the share of `prem_oop` subtracted from income. Wisconsin and Idaho 1 (premiums paid with after-tax money
  are deductible). Missouri 17/20: premiums withheld from benefits count only for the taxable share of the
  benefits, 85% at the top. This is a simplification, small in either direction.
- New Jersey `medical_expense_floor_rate` 2%: the premiums (including those paid from HSAs, because NJ taxes the HSA
  contributions) above 2% of the income after the exclusions are deducted.
- Alabama `itemize_fica`: the deduction is the larger of the standard deduction and employee FICA (computed from the
  wages like the payroll tax of §4, including the Additional Medicare Tax) plus the mortgage interest the file
  allows. The mortgage interest is 0 for this household (§10).

**Brackets.**
- Washington has no income tax but taxes capital gains separately. Other states use one schedule.
- Spouses taxed separately on the same return (DC, MS; `spouses_taxed_separately`), deductions divided freely.
  Let `inc_p` be spouse p's state income, floored at 0: wages − 401(k) − HSA contribution (add-backs honoured) +
  pension, IRA and conversion income not excluded + half of div and ltcg (the model's 50/50 convention) + the taxable
  Social Security the state keeps. The tax is `Brackets(a) + Brackets(TIs − a)`, where `a` is the split of TIs
  closest to TIs/2 with `a ≤ inc_jack`, `TIs − a ≤ inc_jill` and `0 ≤ a ≤ TIs`, that is
  `a = min(max(TIs/2, max(0, TIs − inc_jill)), min(inc_jack, TIs))`. The schedule is convex with value 0 at 0, so
  this never exceeds the joint tax.
- Missouri (RSMo 143.031: each spouse is taxed on his or her share of Missouri AGI): a share is a ratio of two
  plan-dependent values, so the model uses `2 × Brackets(TIs/2)`, every bracket bound doubled. It is exact when each
  spouse's share of TIs is above the top bracket start ($9,436 in 2026) and otherwise at most $181 a year too low.

**Recapture (New York).** Entry k adds `min(cap, rate × max(0, A − threshold))`, where `A` is New York AGI =
`max(0, base)` (income before the standard deduction, after the Social Security subtraction and the pension
exclusion), not federal AGI. Entries after the first apply only when `TIs > threshold` (strict).

## 8. Terminal wealth (end of 2031)

```
TW = Σ_k lot_k + Σ_p roth[p] + (1 − heirs_rate)·Σ_p (ira[p] + hsa[p])
```

Taxable lots get a stepped-up basis at death, so no tax is deducted from them. Constant items that no decision can
change (the vacation condo, the remaining mortgage balance) are reported separately and not included in TW.

## 9. What is proved

For each scenario input `I`, with `P*` the solver's plan and `W* = TW(I, P*)`:

```
legal I P* = true ∧ terminalWealth I P* = W* ∧ ∀ P, legal I P = true → terminalWealth I P ≤ W*
```

checked by the Lean kernel, with only the standard axioms.

## 10. The per-year numbers (`case.json`)

`case.json` holds every number the model uses, per year, exactly (rationals as `"n"` or `"n/d"` strings). It is
derived from `inputs/` by the rules below; when in doubt, `case.json` is authoritative.

**Top level:** `lots0` (initial taxable lots: `value`, `basis`, `owner` 0 = Jack, 1 = Jill, 2 = joint), `iraJack`,
`iraJill`, `rothJack`, `rothJill`, `hsaJack`, `hsaJill` (balances on Jan 1, 2026), `heirs` (heirs' rate, §8), `home`,
`maxMoves`, `magiPrior2` / `magiPrior1` (MAGI of 2024 / 2025, for IRMAA in 2026 / 2027).

**Per year (`years[t]`):**

| Field | Meaning | Derivation from `inputs/` (t = year − 2026, i = inflation) |
|---|---|---|
| `fed` | federal parameters of §4 | 2026 values; for t > 0, brackets, capital-gains thresholds, `std` and `add65` are ×(1+i)^t rounded **down** to $50, the Social Security wage base ×(1+i)^t rounded down to $300; NIIT, Additional Medicare, Social Security taxability thresholds and the senior deduction are not indexed (senior deduction 0 after 2028) |
| `med` | IRMAA `thresholds` ([amount, inclusive]); per tier (0 = no surcharge), the monthly Part B premium (base included) `partB` and the monthly Part D surcharge `partD` | individual thresholds indexed and rounded before joint scaling (§5); premiums ×(1+medicare_growth)^t rounded to cents |
| `states` | one entry per jurisdiction, each with its `code` (order: AL, AK, AZ, AR, CA, …, WY) | `inputs/law/2026/states/<XX>.json` (fields as in `SCHEMA.md`), `by_year` changes applied; amounts indexed when the file says so: ×(1+i)^n rounded to whole dollars, n = years since the value was set; `deduction` = standard deduction + all personal and senior exemptions, `stdAmt` = the part a standard-deduction phase-out may reduce, `credits` = all credits; the flags of §7 (`itemizeFica`, `splitBrackets`, `premDed`, `premFloorRate`, `recapOnStateAgi`, `recapTiTest`, `stdPhaseOnStateIncome`, and per exclusion `capLessSS`, `tiersOnTotal`); Missouri's bracket bounds are already doubled; `col` = cost-of-living factor RPP(state)/RPP(home) (1 when cost of living is off) |
| `wagesJack`, `wagesJill`, `k401*`, `hsaC*` | wages, 401(k) deferrals, HSA contributions | `household.json` `by_year` |
| `pensionJack`, `pensionJill` | pension income | 12 × monthly from the year the owner reaches `start_age` (birth year + start age), else 0; not indexed |
| `ss`, `ssNoWages` | Social Security after the earnings test with and without wages | per person: PIA × claiming factor × (1+i)^t, rounded to cents, × the number of benefit months in the year. Full retirement age 67; factor = 1 − 5/900 per month early (first 36) − 5/1200 per further month + 2/300 per month late (max 36); first benefit month = birth month + claim age (Jill: Feb 2028) |
| `mortgage` | mortgage payments in the year | 12 × the monthly level payment (`principal × r / (1 − (1+r)^−n)`, r = rate/12, n = 12 × term, rounded to cents) while `start_year ≤ year < start_year + term` |
| `mortgageInterest` | interest in those payments that a state may itemize (Alabama) | 0. The interest is computed by monthly amortization (interest rounded to cents each month) but left out: the $180,000 loan has the same principal as the vacation condo, its use is not stated, and nothing shows it is acquisition debt on a qualified residence (IRC §163(h)(3)). `MORTGAGE_INTEREST_ITEMIZABLE` in `compile_case.py` switches it on |
| `ssShareJack` | Jack's share of the year's household benefits | his benefits ÷ (his + Jill's) after the earnings test, 0 when there are none. One constant per year: compilation fails when wages are tied to the home state and the share with wages differs from the share without |
| `spending`, `moveCost` | the spending floor at home and the move cost of §6 | 2026 amount × (1+i)^t, rounded to cents (the floor in state s is `spending × col(s)`) |
| `wagesTied` | wages require living in `home` this year | scenario `wages_tied_to_home` |
| `shockProceeds`, `shockGain` | a forced sale (scenario `shock`): cash in, long-term gain | scenario |
| `n65`, `medicareJack`, `medicareJill` | number of people 65+ (§1); who pays Medicare premiums (§5) | birth years |
| `gJack`, `gJill`, `gJoint`, `divYield` | total return by owner, dividend yield (§3) | `assumptions.json` |
| `convCap` | Jack's $100,000 annual conversion cap, an Owl household choice rather than a legal limit | `household.json` |

**Ownership and returns.** Jack's IRA, Roth and HSA grow at `gJack`, Jill's at `gJill`. A taxable lot grows at its
owner's total return minus `divYield`. Each year's deposit is a new lot owned jointly (`gJoint`), with basis =
deposit. Only Jack converts. For state retirement exclusions, the conversion counts as Jack's income;
"investment_income" is half of dividends plus long-term gains for each eligible spouse.

**Wages.** When `wagesTied` and the state is not `home`, both spouses' wages and 401(k) deferrals are 0 that year;
HSA contributions still happen. State payroll taxes on wages (`wageTaxRate`, `wageTaxCap` per person) are part of
that state's tax.

