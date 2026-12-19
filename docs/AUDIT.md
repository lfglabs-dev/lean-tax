# Audit

What was checked, what it found, and where the raw output is. Run everything with `make audit`
(`bash audit/run_audit.sh --no-proof` reuses the recorded proof run).

The four optima in the [README](../README.md) were proved after a model review changed the rules: Jill's 2028
Social Security benefit is withheld under the earnings test, an HSA can pay a spouse's Medicare premium only if its owner is
65 or older, and projected IRMAA thresholds are rounded to the nearest $1,000 per person and then doubled. These corrections lowered terminal wealth
by about $12,000 per scenario. Each winning state and move year stayed the same.

## 1. Statutory fidelity

The model's one-year numbers (`lean-tax year`, which calls the planner's own functions) were compared with
Tax-Calculator 6.9.1 (federal) and PolicyEngine-US 2.235.1 (federal and all 51 jurisdictions) on 5,668 TY2026 cases.
Every difference over $1 is explained by a cited rule or listed as unexplained. Details:
[evidence/fidelity/README.md](../evidence/fidelity/README.md).

| Quantity | Oracle | Diffs > $1 | Model bug | Unexplained | Oracle quirk / estimate | Documented simplification |
|---|---|---|---|---|---|---|
| AGI, taxable SS, taxable income, NIIT, payroll, Additional Medicare | TC and PE | 0 | | | | |
| Federal income tax | TC | 17 | 14 | 0 | 0 | 3 |
| Federal income tax | PE | 110 | 14 | 0 | 0 | 96 |
| State income tax (51 jurisdictions) | PE | 1,457 | 413 | 48 | 229 | 767 |

- **Required states:** CA, TX, FL and WA have no difference over $1. IL has 9, all documented simplifications. PA has
  255: 113 are a PolicyEngine quirk and 142 a documented simplification. NY has 266: 223 come from a model bug and 43
  from simplifications.
- **Cliff probes** (106, all agree to the cent):

  | Probe | Result |
  |---|---|
  | IRMAA at MAGI $217,999 / $218,001 | $2,434.80 / $3,583.20 per person per year, checked against the CMS 2026 table |
  | NIIT at MAGI $249,999 / $250,001 | $0 / $0.04 (= TC = PE) |
  | WA capital gains around the $290,000 exemption | $0 at $290,000, $0.07 at $290,001, $70 at $291,000 (= PE) |
- **Mutant test:** two deliberate mutants, both caught.

  | Mutant | Result |
  |---|---|
  | NIIT threshold +$10,000 in the Lean rules | 539 new unexplained differences against each oracle |
  | CA 9.3% bracket changed to 9.4% in the law input | Unexplained state differences go from 48 to 280 |
- **Model bugs found (not fixed, so the proofs and the bugs describe the same model):**
  - Federal: the "smaller of" cap of IRC §1(h)(1) is missing ($57 maximum in 2026, up to $66 in projected 2031).
  - Eleven state issues in NY, AL, CO, DC, ID, MO, NJ and WI.

  [DELTAS.md](DELTAS.md) explains why one-year differences do not bound the gap to a fully statutory optimum.
  [Household probes](../audit/household.py) separately test benefit withholding, HSA eligibility and the projected
  Medicare thresholds ([output](../evidence/fidelity/household.txt)).

## 2. Proof integrity

The [combined statement](../lean/Statement.lean) requires legality, exact attainment and a universal bound on every legal
plan. It, and all four theorems it combines, depend only on `propext`, `Classical.choice` and `Quot.sound`
([output](../evidence/proof/statement.txt)). All eight [greedy witnesses](../audit/Witnesses.lean) are legal and
strictly worse than `W` ([output](../evidence/proof/witnesses.txt)). The source scan finds no escape hatch
([output](../evidence/proof/scan.txt)). `leanchecker` replayed all 85 modules
([output](../evidence/proof/leanchecker.txt)): two of them, `LeanTax` and `LeanTax.Model`, crash it before checking
anything, so they are re-checked with its `--fresh` mode, which passes. The independent `nanoda` kernel checked all four
theorems ([output](../evidence/proof/nanoda.txt)). The full verdict is
[evidence/proof/summary.txt](../evidence/proof/summary.txt).

## 3. Is the optimum non-trivial?

W* is the terminal wealth proved optimal in Lean. The greedy baselines (`py/leantax/search/greedy.py`) are
`greedy_rule` (move once to the lowest-tax state if the savings beat the move cost; cover cash from lots, then IRAs,
then Roths; no conversions) and `greedy_myopic` (each year minimizes that year's taxes and costs, ignoring later
years). All numbers are `lean-tax eval` on the same case. The table with search, certificate and kernel-check times is
[evidence/baselines/nontrivial.md](../evidence/baselines/nontrivial.md).

| Scenario | W* (USD) | greedy_rule | greedy_myopic | W* − best greedy (% of W*) |
|---|---|---|---|---|
| stay_ca | 896,566.45 | 844,265.95 | 838,955.40 | 52,300.50 (5.8%) |
| free_1_move | 967,649.60 | 853,683.66 | 838,955.40 | 113,965.94 (11.8%) |
| high_gain_shock | 1,502,543.05 | 1,365,151.52 | 1,386,794.23 | 115,748.82 (7.7%) |
| multi_move_col | 1,029,573.64 | 916,440.85 | 913,656.63 | 113,132.79 (11.0%) |

**Owl on free_1_move.** [Owl](https://github.com/mdlacasse/Owl) (GPL) was run out of process
([evidence/owl/README.md](../evidence/owl/README.md)). Every raw translation of its plans failed our legality checks,
so each was repaired (the repair log is in [results.json](../evidence/owl/results.json)) and then scored by
`lean-tax eval`. Owl solves in 0.06 to 2.9 seconds, and the repaired plans fall short of W*:

| Owl run | Repaired wealth | Gap to W* |
|---|---|---|
| Owl in CA (its base location) | 894,057.17 | 73,592.42 (7.61%) |
| Owl re-solved as a FL resident (+$20k move) | 955,693.29 | 11,956.31 (1.24%) |
| same, Owl's exact-MILP option | 955,805.53 | 11,844.06 (1.22%) |
| Owl as a FL resident, with its last two conversion years pinned at the cap (Owl's own override) | 966,648.37 | 1,001.23 (0.10%) |
| Owl's FL plan with its 2030–31 IRA withdrawals turned into conversions (our diagnostic) | 966,442.07 | 1,207.53 (0.12%) |

Owl's own rule forbids conversions in the last two years of its plan. The last two rows relax that rule and come
within about 0.1% of W*, so most of the gap in the first three rows comes from that rule and from Owl's feasibility
repairs, not from a worse search.
Looping Owl over all 301 one-move options (47.7 s in total) finds the FL row as its best. Owl is a different tool
with a different model, so this shows that the proved optimum is not a trivial plan. It is not a statement about Owl's quality.
