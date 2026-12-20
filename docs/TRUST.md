# What you have to trust

A proof here means: the Lean kernel accepted a theorem that says no legal plan beats this one, for this model and this
input. This page lists what that rests on, what it does not rest on, and how each piece is checked.

## You have to read

<!-- gen:trust-lines -->
| File | Lines | Why it matters |
|---|---:|---|
| [`lean/Statement.lean`](../lean/Statement.lean) | 24 | The four theorems and their exact values of `W`. |
| [`lean/LeanTax/Dsl/`](../lean/LeanTax/Dsl) | 195 | The five node kinds (`var`, `lin`, `relu`, `step`, `gate`) and what they mean. Every tax rule is built from these. |
| [`lean/LeanTax/Model/` and `lean/LeanTax/Model.lean`](../lean/LeanTax/Model) | 564 | The tax rules, the yearly cash flow, `legal` and `terminalWealth`. This is the specification in code; [RULES.md](RULES.md) is the same in prose. |
| [`lean/LeanTax/Input.lean` and `lean/LeanTax/Juris.lean`](../lean/LeanTax/Input.lean) | 223 | The input types and the state and federal parameter types. |

That is 1,006 lines of Lean. Outside Lean, the translation from `inputs/` to `case.json` ([`py/leantax/compile_case.py`](../py/leantax/compile_case.py), 447 lines) is not proved; `audit/check_inputs.py` checks its output.
<!-- /gen -->

`inp`, the case in each theorem, is built from `scenarios/<name>/case.json` by the `case_input%` loader in
[`LeanTax/Data.lean`](../lean/LeanTax/Data.lean). The theorem mentions only the resulting constant. You can print it
(`#print Proofs.StayCa.inp`) or prove facts about it with `by decide +kernel`, without trusting the loader.

## You do not have to trust

- **The solvers.** HiGHS, SCIP and SoPlex find the plan and the duals. If they are wrong, the check fails.
- **The certificate builder** (`py/leantax/cert/`) and the certificate files. The checker is
  `LeanTax/Cert/Check.lean`, and its soundness is a Lean theorem (`optimal_of_check` in `LeanTax/Cert/Sound.lean`).
  A bad certificate cannot produce a proof.
- **The generated files** in `lean/Proofs/`. They only load JSON, call the checker, and state the theorem.
- **The Python evaluator** (`py/leantax/dsl.py`). It is used for search only. `lean-tax eval` is the reference.

## What is checked, and how

| Risk | Check | Where |
|---|---|---|
| A proof uses a hidden axiom or trusts compiled code | Every file is compiled with `--trust=0`. `#print axioms` shows only `propext`, `Classical.choice`, `Quot.sound`. A source scan finds no `sorry`, `native_decide`, `implemented_by`, `extern`, `unsafe`, new `axiom`. | [`evidence/proof/`](../evidence/proof/) |
| The kernel, or `--trust=0`, has a bug | `leanchecker` replays every module in a fresh process. A `decide +kernel` line, which only Lean's own kernel checks, ties the exact `W` in `Statement.lean` to those theorems. Compare it with the README table. | [`evidence/proof/`](../evidence/proof/) |
| The statement is vacuous | [`audit/Witnesses.lean`](../audit/Witnesses.lean) proves that the greedy baseline plans are legal and strictly worse than `W`. | [`evidence/proof/witnesses.txt`](../evidence/proof/witnesses.txt) |
| `case.json` does not match `inputs/` | `audit/check_inputs.py` recompiles each scenario from `inputs/` and demands equality. It also re-evaluates the plan and baselines. | [`audit/check_inputs.py`](../audit/check_inputs.py) |
| The model does not match the law | One-year comparison with Tax-Calculator and PolicyEngine-US, the same comparison on every year of the winning plans, cliff probes, and mutant tests that must fail. | [AUDIT.md](AUDIT.md), [`evidence/fidelity/`](../evidence/fidelity/) |
| The result is trivial | The optimum beats two greedy baselines and Owl's repaired plans. | [AUDIT.md](AUDIT.md#3-is-the-optimum-non-trivial), [`evidence/baselines/nontrivial.md`](../evidence/baselines/nontrivial.md) |

## Known limits

- The theorem is about the model, not the law. [DELTAS.md](DELTAS.md) lists the known differences.
- One household and four scenarios.
- Times depend on the machine. Two modules (`LeanTax` and `LeanTax.Model`) crash Lean 4.36's `leanchecker` before it
  checks anything. They are replayed with its `--fresh` mode, which passes. This is recorded in
  `evidence/proof/leanchecker.txt`.
