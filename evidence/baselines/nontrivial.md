# Non-triviality: proved optimum vs greedy baselines and Owl

W* is the terminal wealth proved optimal in Lean. Greedy baselines (`py/leantax/search/greedy.py`):
`greedy_rule` = rule of thumb (move once to the lowest-tax state if the savings beat the move cost; cover
cash from lots, then IRAs, then Roths; no conversions); `greedy_myopic` = each year minimizes that year's
taxes and costs with no regard for later years. All values are `lean-tax eval` on the same case.

| Scenario | W* (USD) | greedy_rule | greedy_myopic | W* − best greedy (% of W*) | Search (HiGHS + SCIP) | Certificate builder | Lean kernel check |
|---|---|---|---|---|---|---|---|
| stay_ca | 896,566.45 | 844,265.95 | 839,067.35 | 52,300.50 (5.8%) | 12.0 s | 1635 s (700 lemmas) | 404 s |
| free_1_move | 967,649.60 | 853,683.66 | 838,963.23 | 113,965.94 (11.8%) | 25.1 s | 2158 s (1055 lemmas) | 936 s |
| high_gain_shock | 1,502,543.05 | 1,365,151.52 | 1,388,636.42 | 113,906.63 (7.6%) | 28.4 s | 4780 s (965 lemmas) | 1014 s |
| multi_move_col | 1,029,976.42 | 916,440.85 | 912,248.26 | 113,535.57 (11.0%) | 292.3 s | 4740 s (3668 lemmas) | 4311 s |

## Owl on free_1_move (out of process, `evidence/owl/README.md`)

All raw translations failed legality checks. See the repair log in [results.json](../owl/results.json).

| Owl run | Owl solve | Repaired wealth | Gap to W* |
|---|---|---|---|
| Owl in CA (its base location) | 0.064 s | 894,057.17 | 73,592.42 (7.61%) |
| Owl re-solved as a FL resident (+$20k move) | 0.08 s | 955,693.29 | 11,956.31 (1.24%) |
| same, Owl's exact-MILP option | 2.888 s | 955,805.53 | 11,844.06 (1.22%) |
| Owl as a FL resident, with its last two conversion years pinned at the cap (Owl's own override) | 0.088 s | 966,648.37 | 1,001.23 (0.10%) |
| Owl's FL plan, its 2030–31 IRA withdrawals turned into conversions (our diagnostic) | — | 966,442.07 | 1,207.53 (0.12%) |
| Owl looped over all one-move options (301 solves) | 47.73 s | best = the FL row | |

Owl's own rule forbids conversions in the last two years of its plan. The last two rows relax it and come within about
0.1% of W*.

Timing notes: search times are wall clock on the machine that ran the solvers, builder times are
the builder's own wall clock, and Lean kernel times are the clean `lake build` of each certificate in
evidence/proof/build.log (12 parts in two batches of 6).
