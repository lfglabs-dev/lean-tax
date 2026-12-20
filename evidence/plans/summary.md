# Plan-year audit: the winning plans against Tax-Calculator and PolicyEngine-US

Scenarios: free_1_move, high_gain_shock, multi_move_col, stay_ca. 24 household-years (6 per scenario). Oracles: taxcalc-6.9.1, policyengine-us-2.235.1. Our numbers are exact rationals (`lean-tax`); the oracles' are floats rounded to cents. A difference counts when it is above $1.

Method: for each year of each plan the oracle runs the real incomes of that year. PINNED (the real test): the oracle's own indexed parameters are overridden with the model's numbers for that year (brackets, standard deduction, 65+ add-on, capital-gains breakpoints, Social Security wage base, and California's indexed amounts); the overrides are read back and asserted; the oracle's rules stay its own. UNPINNED: the oracle's own projections, for information.

## Pinned: largest |difference| per scenario (dollars, over the 6 years)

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

Pinned rows: 408 compared, 408 within $1, 0 above $1 and explained, 0 unexplained (taxable income, informational: 0 unexplained).

## Pinned differences above $1 and their documented reasons

None.

## Pinned differences not explained

None.

## How far the oracles' own projections are from the model's (pinned parameters)

Number of overridden parameters whose oracle value differs from the model's by more than 0.5 dollar, and the standard deduction (joint) in each (oracle own value / model value).

| year | Tax-Calculator params differing | TC standard deduction | PolicyEngine params differing | PE standard deduction |
|---|---|---|---|---|
| 2026 | 0 of 11 | 32200 / 32200 | 1 of 21 | 32200 / 32200 |
| 2027 | 11 of 11 | 33143.5 / 33100 | 21 of 21 | 33200 / 33100 |
| 2028 | 11 of 11 | 33985.3 / 34000 | 19 of 21 | 33900 / 34000 |
| 2029 | 11 of 11 | 34790.8 / 34950 | 20 of 21 | 34600 / 34950 |
| 2030 | 11 of 11 | 35587.5 / 35950 | 20 of 21 | 35300 / 35950 |
| 2031 | 11 of 11 | 36395.3 / 36950 | 19 of 19 | 36000 / 36950 |

## Unpinned (the oracles' own projections, information only): six-year totals

Federal = federal income tax + NIIT + employee payroll tax + Additional Medicare Tax. Tax-Calculator has no state tax.

| scenario | oracle | our federal | oracle federal | difference | our state | oracle state | difference |
|---|---|---|---|---|---|---|---|
| free_1_move | Tax-Calculator | 251487.21 | 252049.89 | -562.68 |  |  |  |
| free_1_move | PolicyEngine | 251487.21 | 252436.23 | -949.02 | 0.00 | 0.00 | 0.00 |
| high_gain_shock | Tax-Calculator | 331153.92 | 331721.62 | -567.70 |  |  |  |
| high_gain_shock | PolicyEngine | 331153.92 | 332106.92 | -953.00 | 0.00 | 0.00 | 0.00 |
| multi_move_col | Tax-Calculator | 260969.23 | 261677.56 | -708.33 |  |  |  |
| multi_move_col | PolicyEngine | 260969.23 | 262135.23 | -1166.00 | 18485.30 | 18463.22 | 22.08 |
| stay_ca | Tax-Calculator | 160007.05 | 160569.72 | -562.67 |  |  |  |
| stay_ca | PolicyEngine | 160007.05 | 160956.05 | -949.00 | 41757.58 | 42226.11 | -468.53 |

Largest unpinned |difference| above $1 by quantity (all scenarios and years):

| oracle | quantity | largest | rows above $1 |
|---|---|---|---|
| tc | agi | 0.00 | 0 of 24 |
| tc | taxable_social_security | 0.00 | 0 of 24 |
| tc | taxable_income | 524.72 | 20 of 24 |
| tc | federal_income_tax | 386.14 | 20 of 24 |
| tc | niit | 0.00 | 0 of 24 |
| tc | payroll | 0.00 | 0 of 24 |
| pe | agi | 0.03 | 0 of 24 |
| pe | taxable_social_security | 0.00 | 0 of 24 |
| pe | taxable_income | 1050.03 | 20 of 24 |
| pe | federal_income_tax | 639.99 | 20 of 24 |
| pe | niit | 0.00 | 0 of 24 |
| pe | payroll | 0.00 | 0 of 24 |
| pe | state_income_tax | 253.99 | 6 of 24 |

For comparison, the same six-year totals pinned:

| scenario | oracle | federal difference | state difference |
|---|---|---|---|
| free_1_move | tc | 0.00 |  |
| free_1_move | pe | -0.02 | 0.00 |
| high_gain_shock | tc | -0.01 |  |
| high_gain_shock | pe | 0.01 | 0.00 |
| multi_move_col | tc | 0.00 |  |
| multi_move_col | pe | -0.01 | -0.00 |
| stay_ca | tc | 0.00 |  |
| stay_ca | pe | 0.00 | 0.00 |

## Medicare premiums (IRMAA): independent recomputation, NOT an external check

Neither oracle computes IRMAA. This script recomputes the premium from the thresholds and premiums of the model's own case file for the year (all years) and, for 2026, from `inputs/law/2026/medicare.json` directly, using the plan's MAGI two years earlier. It checks the model's tier lookup and enrolment, written a second time in Python by the same authors; it says nothing about whether the law is right.

28 premiums recomputed, 0 differ.

