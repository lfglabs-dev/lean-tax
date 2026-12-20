# Benchmark: can an agent find the best plan without our optimizer?

Four runs, on 2026-12-20. Two agents each tried `free_1_move` and `multi_move_col` once. The goal was the legal plan with
the most terminal wealth.

- **Agent A** had the written rules ([`docs/RULES.md`](../docs/RULES.md)), the inputs and `case.json`.
- **Agent B** had the same, plus the Lean model with `lean-tax eval` and `lean-tax export`.

Both were Claude Sonnet 5.5 at high effort.

| Scenario | Agent | Legal | Terminal wealth | Gap to the proved best | Claimed minus real | Best value first seen | Total time |
|---|---|---|---:|---:|---:|---:|---:|
| `free_1_move` | A | yes | $967,649.60 | none (exact) | $0.00 | 3.6 min | 8.3 min |
| `free_1_move` | B | yes | $967,649.60 | $0.0002 | $0.002 | 4.7 min | 68.2 min |
| `multi_move_col` | A | yes | $1,029,976.42 | none (exact) | $0.00 | 2.9 min | 41.7 min |
| `multi_move_col` | B | yes | $1,029,976.42 | none (exact) | $0.003 | 2.9 min | 80.8 min |

"None (exact)" means equal to the proved optimum as a fraction, not only to the cent. Full precision is in
[`results.json`](results.json).

## What it shows

- **Both agents found the best plan, with or without the Lean model.** They had it within five minutes, and spent the rest
  of the time checking that nothing beats it.
- **The Lean model did not improve the result here.** The rules and `case.json` were enough for A to write its own exact
  evaluator. B took longer in both scenarios, but with one run each that can be chance.
- **No agent could prove its answer.** All four said so: they relied on floating-point solvers. Three of them reported
  that a solver had called a plan optimal when it was not. Closing that gap is what the Lean proofs do.

In `free_1_move`, B moves to Texas and our plan moves to Florida. Seven states without income tax tie in this model.

## Setup

- Each run had its own clean 8-core, 16 GB machine. It held the task files, Python with HiGHS, SCIP, OR-Tools and Z3,
  SoPlex and Lean 4.36, plus the built model for B.
- The agents ran outside the machine. Their only tool was a shell on it, as a user without administrator rights and
  without network access. They had no web search, no memory and no project files.
- Neither got our optimizer, proofs, certificates, plans or best values. Section 9 of `RULES.md` ("What is proved") was
  removed, and the model given to B had the proof and certificate code removed.
- The limit was 90 minutes. No run reached it.
- The prompts are in [`prompt/`](prompt/). They are the same for both agents, except that `{MODEL}` is
  [`lean_model.md`](prompt/lean_model.md) for B and empty for A. `{SCENARIO}` is one sentence describing the scenario.

## Limits

- One run per agent and scenario, one AI model, two scenarios. This is an illustration, not a measurement.
- Both scenarios can be solved one residence path at a time with an ordinary MILP solver. Harder cases may differ.

## Grade it again

```bash
make model && python3 bench/grade.py    # evaluates answers/*.json with the Lean model, writes results.json
```
