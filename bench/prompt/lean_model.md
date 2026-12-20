
You also have the model itself, written in Lean 4 and already built, in `/home/solver/lean-model` (read it if you like):

- `~/bin/lean-tax eval case.json plan.json` computes a plan exactly: legal or not, which requirements fail, terminal
  wealth, details per year. `plan.json` is the `plan` object of `answer.json`. `--write-plan out.json` writes the plan with
  the defaults filled in.
- `~/bin/lean-tax export case.json` prints the model's programs as JSON (nodes `var`, `lin`, `relu`, `step`, `gate`; see
  `lean-model/LeanTax/Dsl`), for use in your own solver code.
