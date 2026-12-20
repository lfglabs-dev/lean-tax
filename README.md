# lean-tax

Can a proof assistant check a tax optimizer's answer?

This repository models a six-year U.S. tax plan for one married couple in Lean 4, with exact rational arithmetic.
Ordinary solvers (HiGHS, SCIP, SoPlex) search for the plan with the most terminal wealth. They are not trusted. They
also produce a certificate. The Lean kernel checks it, with `--trust=0`, and so proves that, in the model, no legal plan
does better.

<!-- gen:results -->
| Scenario | Optimal terminal wealth | Residence in the optimal plan | Theorem |
|---|---:|---|---|
| `stay_ca` | $896,566.45 | CA throughout | `Proofs.StayCa.optimal` |
| `free_1_move` | $967,649.60 | FL from 2026 | `Proofs.Free1Move.optimal` |
| `high_gain_shock` | $1,502,543.05 | FL from 2026 | `Proofs.HighGainShock.optimal` |
| `multi_move_col` | $1,029,976.42 | CA through 2027, MS from 2028 | `Proofs.MultiMoveCol.optimal` |
<!-- /gen -->

The household and the law are inputs ([`inputs/`](inputs/)), so every number is editable. `stay_ca` allows no move,
`free_1_move` and `high_gain_shock` allow one, and `multi_move_col` allows up to three. `high_gain_shock` adds a forced
$500,000 stock sale in 2026. `multi_move_col` scales spending by each state's cost of living and ties the 2026 and 2027
wages to living in California.

The model covers 2026 law: OBBBA brackets, stacked 0/15/20% capital gains, the 3.8% NIIT, IRMAA with its two-year
lookback, Social Security and its earnings test, and HSA rules. It also covers the income tax of the 50 states and DC.
[`docs/RULES.md`](docs/RULES.md) is the written specification.

## What is proved

For each scenario, with `inp` the case, `P` the solver's plan and `W` its exact terminal wealth:

```lean
(legal inp P = true ∧ terminalWealth inp P = W) ∧ ∀ Q, legal inp Q = true → terminalWealth inp Q ≤ W
```

All four theorems are stated in [`lean/Statement.lean`](lean/Statement.lean), with the exact rational values of `W`.
They depend only on the standard axioms `propext`, `Classical.choice` and `Quot.sound`.

## Limits

- The proof is about the model, not the law. [`docs/DELTAS.md`](docs/DELTAS.md) lists the known differences.
  [`docs/AUDIT.md`](docs/AUDIT.md) compares the model with Tax-Calculator and PolicyEngine-US,
  on thousands of synthetic cases and on every year of the winning plans.
- Nothing is sampled. The search space is large (state of residence per year, Roth conversions, withdrawals, lot
  sales), and the certificate covers all of it.
- The plan chooses the state of residence, Roth conversions (Jack's only), withdrawals, lot sales, spending above the
  floor and tax payments. Everything else is an input: wages, 401(k) and HSA contributions, Social Security claim ages,
  returns, asset mix, the standard deduction. "Optimal" means optimal over the choices, with the inputs fixed.
- The plan stops after 2031. What 2030–2031 income does to Medicare premiums in 2032–2033 is not counted, so
  conversions in the last two years look cheaper than they are.
- The translation from `inputs/` to `case.json` ([`compile_case.py`](py/leantax/compile_case.py)) is not proved in Lean.
  [`audit/check_inputs.py`](audit/check_inputs.py) recompiles and compares, and the fidelity audit tests the result.
- One household and four scenarios. The $100,000 annual Roth conversion cap is a household choice taken from Owl's
  case, not a legal limit.

[`docs/TRUST.md`](docs/TRUST.md) lists exactly what you have to read to trust a result.

## Benchmark

Can an AI agent find these plans without our optimizer? We gave Claude Sonnet 5.5 two of the scenarios, once with the
written rules only (A) and once with the Lean model added (B). All four plans are legal and match the proved best to the
cent. None of the agents could prove it. Details and limits are in [`bench/`](bench/README.md).

| Scenario | Agent | Terminal wealth | Gap to the proved best | Total time |
|---|---|---:|---:|---:|
| `free_1_move` | A: rules only | $967,649.60 | none | 8 min |
| `free_1_move` | B: rules and Lean model | $967,649.60 | $0.0002 | 68 min |
| `multi_move_col` | A: rules only | $1,029,976.42 | none | 42 min |
| `multi_move_col` | B: rules and Lean model | $1,029,976.42 | none | 81 min |

## Verify it

You need Lean 4.36.0 ([elan](https://github.com/leanprover/elan)), `bc` and `gzip`. `stay_ca` took
15 minutes and 10 GB of memory on an 8-core machine. See [`docs/VERIFY.md`](docs/VERIFY.md) for memory and times.

```bash
make unpack                   # certificates are stored gzipped in scenarios/*/certificate.json.gz
make model                    # builds the model and the `lean-tax` command
make verify-one NAME=StayCa   # one scenario, checked with --trust=0
make verify                   # all four, the Statement, witnesses, a source scan, then a second pass with leanchecker
```

The result of our own run is in [`evidence/proof/`](evidence/proof/). `make audit` re-runs every check.

## Use it

```bash
make model
python3 py/leantax/tool.py eval scenarios/free_1_move/scenario.json scenarios/free_1_move/plan.json
```

`eval` compiles a scenario with `inputs/`, runs the Lean model, and prints legality, terminal wealth
(`terminal_wealth_usd`) and per-year details as JSON. `python3 py/leantax/mcp_server.py` serves the same tool over MCP
(stdio).

To find a plan and prove it optimal for your own scenario, install the search toolchain
([`scripts/setup_ubuntu.sh`](scripts/setup_ubuntu.sh)) and run on the machine you are on:

```bash
python3 py/leantax/tool.py optimize my_scenario.json --inputs my_inputs   # search, certificate, Lean check; prints JSON
make solve SC=free_1_move                              # the same pipeline for scenarios/free_1_move, published in place
```

[`docs/REPRODUCING.md`](docs/REPRODUCING.md) explains the scenario file, the pipeline, its settings and its cost.

## Layout

| Path | Contents |
|---|---|
| [`inputs/`](inputs/) | Household, assumptions, law (federal, Medicare, 51 state files, cost of living). Edit freely. |
| [`scenarios/`](scenarios/) | One folder per scenario: its definition, compiled case, optimal plan, certificate, greedy baselines, result. |
| [`lean/`](lean/) | The model, the certificate checker and its soundness proof, `Statement.lean`, and the generated per-scenario proof files in `Proofs/`. |
| [`py/leantax/`](py/leantax/) | Untrusted tooling: case compiler, MILP search, certificate builder, CLI and MCP server. |
| [`oracles/`](oracles/) | Out-of-process adapters for Tax-Calculator, PolicyEngine-US and Owl, with their recorded outputs. |
| [`audit/`](audit/) | Scripts that produce the evidence: fidelity, winning plans, proof integrity, non-triviality. |
| [`evidence/`](evidence/) | What those scripts wrote when we ran them. |
| [`scripts/`](scripts/) | Setup, the pipeline, single-proof checks, and the generators for the tables in these docs. |
| [`docs/`](docs/) | Specification ([RULES](docs/RULES.md)), known differences ([DELTAS](docs/DELTAS.md)), [TRUST](docs/TRUST.md), [VERIFY](docs/VERIFY.md), [AUDIT](docs/AUDIT.md), [REPRODUCING](docs/REPRODUCING.md). |

## Status

This repository shares the work as it is. It is not maintained.

## License

MIT ([LICENSE](LICENSE)), except the three oracle adapter scripts that import copyleft packages. They run only
as separate processes; see [NOTICE](NOTICE).
