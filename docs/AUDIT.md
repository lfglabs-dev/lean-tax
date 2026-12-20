# Audit

What was checked, what it found, and where the raw output is. `make audit` runs every check.
`bash audit/run_audit.sh --no-proof` reuses the recorded proof run. The tables below are generated from
[`evidence/`](../evidence/) by `python3 scripts/gen_docs.py`.

The audit found errors in earlier versions of the model. They were fixed and everything was proved again, so the proofs
and these tables describe the same rules. [DELTAS.md](DELTAS.md) lists the differences that remain.

## 1. Statutory fidelity

The model's one-year numbers (`lean-tax year`, which calls the planner's own functions) were compared with
Tax-Calculator 6.9.1 (federal) and PolicyEngine-US 2.235.1 (federal and all 51 jurisdictions) on TY2026 cases. Every
difference over $1 is explained by a cited rule or listed as unexplained. Details:
[evidence/fidelity/README.md](../evidence/fidelity/README.md).

<!-- gen:fidelity -->
| Quantity | Oracle | Cases | Diffs > $1 | Model bug | Unexplained | Oracle quirk or estimate | Documented simplification |
|---|---|---:|---:|---:|---:|---:|---:|
| AGI, taxable Social Security, taxable income, NIIT, employee payroll tax, Additional Medicare tax | both | 5,668 | 0 | 0 | 0 | 0 | 0 |
| Federal income tax | Tax-Calculator | 5,668 | 3 | 0 | 0 | 0 | 3 |
| Federal income tax | PolicyEngine-US | 5,668 | 96 | 0 | 0 | 0 | 96 |
| State income tax (51 jurisdictions) | PolicyEngine-US | 5,668 | 1,160 | 0 | 48 | 341 | 771 |
<!-- /gen -->

Seven states have the full case grid. The others have a shorter one:

<!-- gen:fidelity-states -->
| State | Cases | Diffs > $1 | Model bug | Unexplained | Oracle quirk or estimate | Documented simplification |
|---|---:|---:|---:|---:|---:|---:|
| CA | 519 | 0 | 0 | 0 | 0 | 0 |
| TX | 519 | 0 | 0 | 0 | 0 | 0 |
| FL | 519 | 0 | 0 | 0 | 0 | 0 |
| WA | 530 | 0 | 0 | 0 | 0 | 0 |
| IL | 519 | 9 | 0 | 0 | 0 | 9 |
| PA | 519 | 255 | 0 | 0 | 113 | 142 |
| NY | 519 | 4 | 0 | 0 | 0 | 4 |
<!-- /gen -->

**Cliff probes.** The probes put cases on both sides of the IRMAA, NIIT, Additional Medicare, capital-gains and
Social Security thresholds, and of the senior deduction and Washington's capital-gains exemption.

<!-- gen:cliffs -->
106 probes (`addl_medicare`, `age65`, `cg0_top`, `irmaa`, `irmaa_table`, `niit`, `senior_ded`, `ss_provisional`, `wa_cg_std_ded`, `wa_cg_surcharge`); 106 agree to the cent with the reference. [cliffs.csv](../evidence/fidelity/cliffs.csv) has every probe.
<!-- /gen -->

**Mutant tests.** Two deliberate mutants must be caught. The audit changes a copy of the model or of the law input,
reruns the comparison, and demands new unexplained differences.

<!-- gen:mutants -->
| Mutant | Quantity flagged | Unexplained before | Unexplained after |
|---|---|---:|---:|
| NIIT threshold +$10,000 in the Lean rules | `niit` against PE | 0 | 539 |
| NIIT threshold +$10,000 in the Lean rules | `niit` against TC | 0 | 539 |
| NIIT threshold +$10,000 in the Lean rules | `state_income_tax` against PE | 48 | 54 |
| California 9.3% bracket changed to 9.4% in the law input | `state_income_tax` against PE | 48 | 280 |
<!-- /gen -->

**What remains.** [DELTAS.md](DELTAS.md) lists the remaining differences and explains why one-year differences do not
bound the gap to a fully statutory optimum.
[Household probes](../audit/household.py) separately test benefit withholding, HSA eligibility and the projected
Medicare thresholds ([output](../evidence/fidelity/household.txt)).

## 2. Proof integrity

The [combined statement](../lean/Statement.lean) requires legality, exact attainment and a bound on every legal plan.
[VERIFY.md](VERIFY.md) says how each check runs.

<!-- gen:proof-summary -->
| Check | Result | Output |
|---|---|---|
| Combined statement and the theorems it combines | 4 `#print axioms` lines, all standard | [statement.txt](../evidence/proof/statement.txt) |
| Greedy witnesses legal and strictly worse than `W` | 8 proved | [witnesses.txt](../evidence/proof/witnesses.txt) |
| Source scan for escape hatches | 0 hits | [scan.txt](../evidence/proof/scan.txt) |
| `leanchecker` replay | 85 modules ok, 0 failed; 2 crash it before it checks anything (`LeanTax`, `LeanTax.Model`) and pass in `--fresh` mode | [leanchecker.txt](../evidence/proof/leanchecker.txt) |
| Verdict | PROOF INTEGRITY: PASS | [summary.txt](../evidence/proof/summary.txt) |
<!-- /gen -->

## 3. Is the optimum non-trivial?

W* is the terminal wealth proved optimal in Lean. The greedy baselines (`py/leantax/search/greedy.py`) are
`greedy_rule` and `greedy_myopic`. `greedy_rule` moves once to the lowest-tax state if the savings beat the move cost,
covers cash from lots, then IRAs, then Roths, and makes no conversions. `greedy_myopic` minimizes each year's taxes and
costs and ignores later years. All values are `lean-tax eval` on the same case. The times are wall clock on the machine
that ran the search, the builder and the Lean check.

<!-- gen:baselines -->
| Scenario | W* (USD) | greedy_rule | greedy_myopic | W* − best greedy (% of W*) | Search (HiGHS + SCIP) | Certificate builder | Lean kernel check |
|---|---|---|---|---|---|---|---|
| stay_ca | 896,566.45 | 844,265.95 | 839,067.35 | 52,300.50 (5.8%) | 12.0 s | 1635 s (700 lemmas) | 404 s |
| free_1_move | 967,649.60 | 853,683.66 | 838,963.23 | 113,965.94 (11.8%) | 25.1 s | 2158 s (1055 lemmas) | 936 s |
| high_gain_shock | 1,502,543.05 | 1,365,151.52 | 1,388,636.42 | 113,906.63 (7.6%) | 28.4 s | 4780 s (965 lemmas) | 1014 s |
| multi_move_col | 1,029,976.42 | 916,440.85 | 912,248.26 | 113,535.57 (11.0%) | 292.3 s | 4740 s (3668 lemmas) | 4311 s |
<!-- /gen -->

**Owl on `free_1_move`.** [Owl](https://github.com/mdlacasse/Owl) (GPL) was run out of process
([evidence/owl/README.md](../evidence/owl/README.md)). Every raw translation of its plans failed our legality checks.
Each was repaired (the repair log is in [results.json](../evidence/owl/results.json)) and then scored by
`lean-tax eval`. The repaired plans fall short of W*:

<!-- gen:owl -->
| Owl run | Owl solve | Repaired wealth | Gap to W* |
|---|---|---|---|
| Owl in CA (its base location) | 0.064 s | 894,057.17 | 73,592.42 (7.61%) |
| Owl re-solved as a FL resident (+$20k move) | 0.08 s | 955,693.29 | 11,956.31 (1.24%) |
| same, Owl's exact-MILP option | 2.888 s | 955,805.53 | 11,844.06 (1.22%) |
| Owl as a FL resident, with its last two conversion years pinned at the cap (Owl's own override) | 0.088 s | 966,648.37 | 1,001.23 (0.10%) |
| Owl's FL plan, its 2030–31 IRA withdrawals turned into conversions (our diagnostic) | — | 966,442.07 | 1,207.53 (0.12%) |
| Owl looped over all one-move options (301 solves) | 47.73 s | best = the FL row | |
<!-- /gen -->

Owl's own rule forbids conversions in the last two years of its plan. The rows that relax that rule come much closer
to W*. Most of the gap in the other rows comes from that rule and from Owl's feasibility repairs, not from a worse
search. Owl is a different tool with a different model, so this shows that the proved optimum is not a trivial plan.
It is not a statement about Owl's quality.

## 4. Winning plans against external calculators

`bash audit/plans.sh` runs every household-year of the proved plans through Tax-Calculator and PolicyEngine-US, twice.
In the pinned run, the real test, the oracle keeps its own rules but uses the model's indexed amounts for that year; the
overrides are read back and asserted. A pinned difference above $1 must be explained by a cited effect, or the script
fails. In the unpinned run the oracle uses its own projections, for information. Medicare premiums are recomputed by the
script from the published 2026 table, which is not an external check.

<!-- gen:plans -->
Largest pinned difference in dollars over the six years:

| scenario | oracle | agi | taxable_social_security | taxable_income | federal_income_tax | niit | payroll | state_income_tax |
|---|---|---|---|---|---|---|---|---|
| free_1_move | Tax-Calculator | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | n/a |
| free_1_move | PolicyEngine | 0.03 | 0.00 | 0.03 | 0.01 | 0.00 | 0.00 | 0.00 |
| high_gain_shock | Tax-Calculator | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | n/a |
| high_gain_shock | PolicyEngine | 0.02 | 0.00 | 0.02 | 0.01 | 0.00 | 0.00 | 0.00 |
| multi_move_col | Tax-Calculator | 0.00 | 0.00 | 0.00 | 0.01 | 0.00 | 0.00 | n/a |
| multi_move_col | PolicyEngine | 0.01 | 0.00 | 0.01 | 0.01 | 0.00 | 0.00 | 0.01 |
| stay_ca | Tax-Calculator | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | n/a |
| stay_ca | PolicyEngine | 0.01 | 0.00 | 0.01 | 0.01 | 0.00 | 0.00 | 0.01 |

Pinned rows: 408 compared, 408 within $1, 0 above $1 and explained, 0 unexplained (taxable income, informational: 0 unexplained). Method, unpinned totals and premiums: [summary.md](../evidence/plans/summary.md).
<!-- /gen -->
