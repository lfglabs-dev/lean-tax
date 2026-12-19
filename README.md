# lean-tax

Can a proof assistant check a tax optimizer's answer?

This repository models a six-year U.S. tax plan for one married couple in Lean 4, with exact rational arithmetic.
Ordinary solvers (HiGHS, SCIP, SoPlex) search for the plan with the most terminal wealth. They are **not trusted**.
They also produce a certificate, and the Lean kernel checks it, with `--trust=0`, to prove that, **in the model**, no legal plan does
better.

| Scenario | Optimal terminal wealth | Residence in the optimal plan | Theorem |
|---|---:|---|---|
| `stay_ca` | $896,566.45 | California throughout | `Proofs.StayCa.optimal` |
| `free_1_move` | $967,649.60 | Florida from 2026 | `Proofs.Free1Move.optimal` |
| `high_gain_shock` | $1,502,543.05 | Florida from 2026 | `Proofs.HighGainShock.optimal` |
| `multi_move_col` | $1,029,573.64 | California through 2027, Mississippi from 2028 | `Proofs.MultiMoveCol.optimal` |

The household and the law are inputs ([`inputs/`](inputs/)), so every number is editable. `stay_ca` allows no move, `free_1_move` and
`high_gain_shock` allow one, and `multi_move_col` allows up to three. `high_gain_shock` adds a forced $500,000 stock sale in 2026.
`multi_move_col` scales spending by each state's cost of living and ties the 2026–2027 wages to living in California.

The model covers 2026 law: OBBBA brackets, stacked 0/15/20% capital gains, the 3.8% NIIT, IRMAA with its two-year
lookback, Social Security and its earnings test, and HSA rules. It also covers the income tax of the 50 states and DC.
[`docs/RULES.md`](docs/RULES.md) is the written specification.

## What is proved

For each scenario, with `inp` the case, `P` the solver's plan and `W` its exact terminal wealth:

```lean
(legal inp P = true ∧ terminalWealth inp P = W) ∧ ∀ Q, legal inp Q = true → terminalWealth inp Q ≤ W
```

All four theorems are stated in [`lean/Statement.lean`](lean/Statement.lean) (24 lines, with the exact
rational values of `W`). They depend only on the standard axioms `propext`, `Classical.choice` and `Quot.sound`.

## What this does and does not show

- **It shows** that, *for this model*, the plan is legal, attains `W`, and that no legal plan beats `W`. The search
  space is large (state of residence per year, Roth conversions, withdrawals, lot sales), and nothing is sampled.
- **It does not show** that the model equals the tax law. [`docs/DELTAS.md`](docs/DELTAS.md) lists every
  known difference, including model errors we found and kept so that the proofs and the model stay the same object.
  [`docs/AUDIT.md`](docs/AUDIT.md) compares the model with Tax-Calculator and PolicyEngine-US on 5,668 cases.
- **Not proved in Lean:** the translation from `inputs/` to `case.json` ([`compile_case.py`](py/leantax/compile_case.py),
  about 380 lines). We check it by recompiling and comparing ([`audit/check_inputs.py`](audit/check_inputs.py)) and by the
  fidelity audit above.

[`docs/TRUST.md`](docs/TRUST.md) lists exactly what you have to read to trust the result.

## Verify it yourself

You need Lean 4.36.0 ([elan](https://github.com/leanprover/elan)). The full check is heavy: about 3 GB of memory
per Lean part, 12 parts per scenario, and about 2.7 hours of independent replay. [`docs/VERIFY.md`](docs/VERIFY.md)
has the commands and the times we measured.

```bash
make unpack      # certificates are stored gzipped in scenarios/*/certificate.json.gz
make model       # builds the model and the `lean-tax` command
make verify-one NAME=StayCa   # about 9 minutes on 16 cores: one scenario, checked with --trust=0
make verify      # all four, the Statement, witnesses, a source scan, then leanchecker and nanoda replays
```

The result of our own run is in [`evidence/proof/`](evidence/proof/). `make audit` re-runs every check, including
`make verify`; `bash audit/run_audit.sh --no-proof` re-runs the rest and re-checks the recorded proof evidence.
Memory: the proof builds need about 20 GB free (6 Lean parts of about 3 GB at a time).

## Use the model

```bash
cd lean && lake build lean-tax && cd ..
python3 py/leantax/tool.py eval scenarios/free_1_move/scenario.json scenarios/free_1_move/plan.json   # exact terminal wealth and legality
```

`eval` compiles a scenario with `inputs/`, runs the Lean model, and prints legality, terminal wealth and per-year
details as JSON. `python3 py/leantax/mcp_server.py` serves the same tool over MCP (stdio). `optimize` finds a plan and
proves it on a Boat VM; see [`docs/REPRODUCING.md`](docs/REPRODUCING.md).

## Layout

| Path | Contents |
|---|---|
| [`inputs/`](inputs/) | Household, assumptions, law (federal, Medicare, 51 state files, cost of living). Edit freely. |
| [`scenarios/`](scenarios/) | One folder per scenario: its definition, compiled case, optimal plan, **certificate**, greedy baselines, result. |
| [`lean/`](lean/) | The model, the certificate checker and its soundness proof, `Statement.lean`, and the generated per-scenario proof files in `Proofs/`. |
| [`py/leantax/`](py/leantax/) | Untrusted tooling: case compiler, MILP search, certificate builder, CLI and MCP server. |
| [`oracles/`](oracles/) | Out-of-process adapters for Tax-Calculator, PolicyEngine-US and Owl, with their recorded outputs. |
| [`audit/`](audit/) | Scripts that produce the evidence: fidelity, proof integrity, non-triviality. |
| [`evidence/`](evidence/) | What those scripts wrote when we ran them. |
| [`docs/`](docs/) | Specification, trust, verification, architecture, audit, known differences. |

## License

MIT ([LICENSE](LICENSE)), except two oracle adapter scripts that import copyleft packages. They run only
as separate processes; see [NOTICE](NOTICE).
