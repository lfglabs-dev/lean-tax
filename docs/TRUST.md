# What you have to trust

A proof here means: **the Lean kernel accepted a theorem that says no legal plan beats this one, for this model and
this input.** Below is what that rests on, what it does not rest on, and how each piece is checked.

## You have to read (about 880 lines of Lean)

| File | Lines | Why it matters |
|---|---:|---|
| [`lean/Statement.lean`](../lean/Statement.lean) | 24 | The four theorems and their exact values of `W`. |
| [`lean/LeanTax/Dsl/`](../lean/LeanTax/Dsl) | 195 | The five node kinds (`var`, `lin`, `relu`, `step`, `gate`) and what they mean. Every tax rule is built from these. |
| [`lean/LeanTax/Model/`](../lean/LeanTax/Model) (+ `Model.lean`) | 455 | The tax rules, the yearly cash flow, `legal` and `terminalWealth`. This is the specification in code; [`docs/RULES.md`](RULES.md) is the same in prose. |
| [`lean/LeanTax/Input.lean`](../lean/LeanTax/Input.lean), [`Juris.lean`](../lean/LeanTax/Juris.lean) | 208 | The input types and the state and federal parameter types. |

`inp`, the case in each theorem, is built from `scenarios/<name>/case.json` by the `case_input%` loader in
[`LeanTax/Data.lean`](../lean/LeanTax/Data.lean). The theorem mentions only the resulting constant, so you can print
it (`#print Proofs.StayCa.inp`) or evaluate `legal` and `terminalWealth` on it, without trusting the loader.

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
| A proof uses a hidden axiom or trusts compiled code | Every file is compiled with `--trust=0`; `#print axioms` shows only `propext`, `Classical.choice`, `Quot.sound`; a source scan finds no `sorry`, `native_decide`, `implemented_by`, `extern`, `unsafe`, new `axiom`. | [`evidence/proof/`](../evidence/proof/) |
| The kernel itself, or `--trust=0`, has a bug | `leanchecker` replays every module in a fresh process; `nanoda`, an independent kernel written in Rust, re-checks each optimality theorem from an export. The exact value of `W`
in `Statement.lean` is tied to those theorems by a `decide +kernel` line that only Lean's own kernel checks; compare it with the README table. | [`evidence/proof/`](../evidence/proof/) |
| The statement is vacuous | [`audit/Witnesses.lean`](../audit/Witnesses.lean) proves 8 legal plans (2 greedy baselines per scenario) are strictly worse than `W`. | [`evidence/proof/witnesses.txt`](../evidence/proof/witnesses.txt) |
| `case.json` does not match `inputs/` | `audit/check_inputs.py` recompiles each scenario from `inputs/` and demands equality; it also re-evaluates the plan and baselines. `compile_case.py` is **not** proved in Lean. | [`audit/check_inputs.py`](../audit/check_inputs.py) |
| The model does not match the law | One-year comparison with Tax-Calculator and PolicyEngine-US, cliff probes, and a mutant test that must fail. | [`docs/AUDIT.md`](AUDIT.md), [`evidence/fidelity/`](../evidence/fidelity/) |
| The result is trivial | The optimum beats two greedy baselines by 5.8% to 11.8% of W*. On `free_1_move` it also beats Owl's plans after they are repaired to be legal, by 7.6% (Owl in CA) and 1.2% (Owl in FL); when Owl's rule against conversions in its last two years is overridden, the gap is 0.1%. | [`evidence/baselines/nontrivial.md`](../evidence/baselines/nontrivial.md) |

## Known limits

- The theorem is about the model, not the law. [`docs/DELTAS.md`](DELTAS.md) lists every known difference, including
  model errors found by the audit and left in place so that proofs and model describe the same object.
- One household and four scenarios. The $100,000 annual Roth conversion cap is a household choice from Owl's case,
  not a legal limit.
- The reported check times and the `leanchecker` run depend on the machine. Two modules (`LeanTax` and `LeanTax.Model`)
  crash Lean 4.36's `leanchecker` before it checks anything; those two are replayed with its `--fresh` mode, which
  passes. This is recorded in `evidence/proof/leanchecker.txt`.
