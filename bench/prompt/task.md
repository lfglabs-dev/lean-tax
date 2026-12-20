# Task: the best legal six-year tax plan for one couple

You have your own Linux machine (8 cores, 16 GB). Your only tool, `shell`, runs commands on it. The task files are in
`/home/solver/task`:

- `RULES.md`: the complete, exact specification of the model (accounts, federal and state tax, Medicare premiums, cash
  flow, terminal wealth, what is legal).
- `scenario.json`: this scenario. {SCENARIO}
- `case.json`: every per-year number of the model for this scenario, exactly, as RULES.md section 10 describes. When in
  doubt it is authoritative.
- `inputs/`: the household, the assumptions and the law that `case.json` was compiled from.

**Goal.** For each year 2026 to 2031, choose the state of residence and the amounts (Roth conversion, withdrawals, lot
sales, spending, state tax paid) so that the plan is legal and has the highest possible terminal wealth (RULES.md section
8). Only the model in RULES.md counts.

**Deliverable.** Write `/home/solver/task/answer.json`:

```json
{"plan": {"years": [
   {"state": "CA", "conv": "0", "wiraJack": "0", "wiraJill": "0", "wrothJack": "0", "wrothJill": "0",
    "whsaJack": "0", "whsaJill": "0", "sell": ["0", "0"]},
   "... six entries, 2026 first ..."]},
 "claimed_terminal_wealth_usd": 123456.78,
 "method": "two or three sentences: how you found the plan, and why you think nothing beats it"}
```

- `sell` has one amount per taxable lot that exists at the start of that year: the two initial lots, then one more lot
  per year. Year t (from 0) has `2 + t` entries.
- Amounts are dollars, as decimal or fraction strings. `spending` and `stateTaxPaid` may be left out: they default to
  their smallest legal values (the spending floor, the state tax owed).
- `claimed_terminal_wealth_usd` is what you compute for this plan.

An exact evaluator of RULES.md will grade the plan: is it legal (a requirement missed by a fraction of a cent makes it
illegal), what is its terminal wealth, how far is that from the best possible, and how close is your claim.

**Tools.** Python 3.13 (`python`) with numpy, scipy, highspy (HiGHS), pyscipopt (SCIP), ortools and z3-solver; `soplex`
(exact rational LP); Lean 4.36. Write and run any code you like. The machine has no internet access.
{MODEL}
**Time.** You have 90 minutes. After that, the last `answer.json` is graded. Save a first legal plan early, then improve it.
