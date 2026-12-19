# Owl comparison for free_1_move

The corrected Lean optimum is **$967,649.60**. We re-evaluated Owl's saved decisions using the
corrected Lean model. Timings are from the original Owl solves. All ten raw translations fail at
least one legality check. The comparison uses repaired decisions, with every change recorded
in [results.json](results.json) and each evaluation in [evals](evals/).

| Owl variant | Solve time | Legal wealth after repairs | Gap to optimum |
|---|---:|---:|---:|
| CA | 0.064 s | $894,057.17 | $73,592.42 |
| Florida | 0.080 s | $955,693.29 | $11,956.31 |
| Florida with branch-and-bound | 2.888 s | $955,805.53 | $11,844.06 |
| Florida with final two conversions pinned | 0.088 s | $966,648.37 | $1,001.23 |

The 301-option location sweep took 47.73 seconds. Florida was one of nine tied choices under
Owl's objective. A separate diagnostic swaps eligible 2030–31 IRA withdrawals for conversions
in the repaired Florida plan, which adds $10,748.78 under the Lean objective. This illustrates
the effect of Owl's default restriction on conversions near the end of the planning horizon.
The pinned run above is a separate solve. Gaps use exact wealth before rounding to cents.

## How Owl was configured

- **Version:** `owlplanner` 2026.11.24, git commit `3220bc1587c6bbb38e29f2e5f3710326230debaf` (the pinned one),
  Python 3.13.14, solver HiGHS (Owl's "default"; there is no MOSEK licence).
- **How it ran:** Owl is GPL. `oracles/owl/owl_run.py` is a driver that runs in Owl's own venv on a Boat VM,
  in its own process. Nothing in this repo imports Owl, and the driver imports nothing from
  this repo. The driver reads `inputs/household.json` and `inputs/assumptions.json` as plain JSON. It writes
  an Owl case (`owl_out/Case_<v>.toml` plus `HFP_<v>.xlsx`, which can be reopened in Owl's UI) and solves it
  through `load_toml`, `config_to_plan` and `Plan.solve`, the same path as `owlcli run`. It dumps Owl's yearly
  decisions and tax numbers to `owl_out/<v>.json`.
- **Mapping from our inputs to Owl:**
  - Jack and Jill, born January 1963 and January 1966. Life expectancies 68/65 make Owl's horizon exactly
    2026–2031. ca_life uses Owl's 89/92 instead.
  - Balances and cost basis come from `household.json`.
  - Rates: Owl's "conservative" preset (stocks 6%, bonds 4%, inflation 2.8%). With Jack at 60/40 and Jill at
    50/50, both held fixed, this gives exactly our 5.2%, 5.0% and 5.1% joint returns.
  - Dividend yield 1.7%, heirs rate 30%.
  - Objective `maxBequest` with `netSpending` $100k and a flat profile, so Owl's spending is
    100k·1.028^t, the same as our floor.
  - Conversions: Jack only (`noRothConversions = "Jill"`), capped at $100k a year, from 2026.
  - `previousMAGIs` [200k, 200k]; SS PIAs and claiming ages; Jill's pension; the mortgage (Debts sheet).
  - Wages are entered net of 401k and HSA contributions, which is Owl's convention. AGI and net cash then equal
    ours.
  - Jill's 2029–30 HSA contributions, made with no wages, are entered with an equal negative `other inc`, as
    Owl's docs prescribe.
  - The pre-2026 Roth history in Owl's example is omitted. Our model has no Roth 5-year bookkeeping, and that
    history would only add Owl-side restrictions.
  - The vacation condo is a constant within 2026–31, so it is omitted, except in ca_life. There a $100k real
    spending floor for 33 years is infeasible without the condo's 2035 sale.
  - Owl's example options are kept: `withMedicare = "optimize"` and `withSSTaxability = "loop"`. The `_bnb`
    runs use `breakpointMethod = "branch-and-bound"` instead.
- **Solve time:** wall clock around `Plan.solve`, 5 fresh solves per variant. Median: ca6 0.064 s, fl6 0.080 s,
  ca6_bnb 1.02 s, fl6_bnb 3.0 s, ca_life 1.15 s. Sweep: 301 options in 47.7 s total, of which 21.0 s were
  solves; the rest is building cases and writing workbooks. The VM (16 vCPU) was also running certificate
  builders (load 6–10), so these times are upper bounds.

## Translation into our plan format (`translate.py`)

Each year, in nominal dollars as Owl reports them (cents):

- `conv` = Owl's x[Jack].
- `wira*`, `wroth*`, `whsa*` = Owl's withdrawals per spouse and account.
- Taxable withdrawals become sales split across our lots in proportion to their value. This matches Owl's
  average-cost basis. Only ca_life sells anything (Jill, $83.6k in 2029).
- `spending` and `stateTaxPaid` are omitted, so they take their smallest legal values.
- The state path is CA×6 or FL×6 (AK×6 and WA×6 for the tie-picks).

Repairs are applied year by year, only to the "repaired" plans, and every one is logged in `results.json`:

- **R1** moves reimbursements from an owner under 65 to the eligible spouse up to the available
  balance, then caps the combined amount at the modeled premium.
- **R2:** cap any outflow at our exact start-of-year balance.
- **R3:** cover a negative deposit with a Roth withdrawal of exactly the shortfall, Jill's Roth first. A Roth
  withdrawal changes no tax, so this is the smallest repair in dollars.

## Caveats

- The gap reflects both planning decisions and differences in deposit timing, payroll, state taxes
  and Medicare projections. Both models now account for the Social Security earnings test.
- A 6-year horizon is unnatural for Owl. It is built for lifetime plans: see ca_life, whose first six years
  are not aimed at a 2031 objective.
- Owl's self-consistent loop is a heuristic. Here it converged in 2–9 iterations, with fixed-point residuals
  under $0.01 for the 6-year runs. The `_bnb` runs stop at a 0.3% MIP gap.
- The sweep's tie-break among Owl's no-tax states is arbitrary in Owl. The AK and WA picks show what that costs
  in our model.

## Files

- `results.json`: everything above. Per plan: raw and repaired TW, legality, failed requirements, repairs,
  our per-year taxes and Owl's per-year decisions. Also the sweep summary, the swap diagnostic, the reference
  re-evaluations and the binary hash.
- `translate.py`: Owl JSON → plans → `lean-tax eval` (our code; never imports Owl).
- `plans/*.json`, `evals/*.eval.json`: every translated plan (raw, repaired, swap) and its Lean report.
- `owl_out/`: Owl case files, logs and JSON per variant; `sweep.json` (all 301 options) and the AK, CA, FL and WA
  sweep runs.
- `../../oracles/owl/owl_run.py`: the out-of-process Owl driver.

Reproduce:

```
boat push <vm> <dir with oracles/owl + inputs> --to /home/user/owl_audit
~/venvs/owl/bin/python -I oracles/owl/owl_run.py --inputs inputs --out out \
    --variants ca6,fl6,ca6_bnb,fl6_bnb,ca_life,fl6_pin --repeat 5
~/venvs/owl/bin/python -I oracles/owl/owl_run.py --inputs inputs --out out_sweep --sweep
```

Then fetch the outputs to `evidence/owl/owl_out/` and run `python3 audit/owl/translate.py` locally. Owl's horizon
starts at `date.today().year`, so the driver asserts that the year is 2026.
