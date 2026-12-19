# One-year oracle interface

Every oracle adapter is a standalone script run as a subprocess:

    <venv-python> -I oracles/<name>_run.py  < cases.jsonl  > results.jsonl

Input: one JSON object per line (a "tax unit year"):

```json
{"id": "CA-001", "year": 2026, "state": "CA",
 "ages": {"jack": 63, "jill": 60},
 "wages": {"jack": 100000, "jill": 80000}, "k401": {"jack": 15000, "jill": 0},
 "hsa_contrib": 8000, "pension": 0, "social_security": 0,
 "ira_distributions": {"jack": 20000, "jill": 0}, "roth_conversion": 0,
 "qualified_dividends": 2500, "long_term_gains": 10000}
```

Output: one JSON object per line with the same `id` and every number the oracle can produce (missing = null):

```json
{"id": "CA-001", "agi": 0, "taxable_social_security": 0, "taxable_income": 0,
 "federal_income_tax": 0, "niit": 0, "payroll_tax_employee": 0, "additional_medicare_tax": 0,
 "state_income_tax": 0, "oracle": "taxcalc-6.9.1", "notes": ""}
```

Rules: married filing jointly, no dependents, standard deduction, no itemizing, no credits beyond what the oracle
applies automatically. Oracles run only out of process (PolicyEngine is AGPL, Owl is GPL): our code never imports them.

Optional input field (oracle adapters in this folder honour it): `"by_person": {"pension": {"jill": 24000},
"social_security": {"jack": 36000, "jill": 20000}, "hsa_contrib": {...}, "roth_conversion": {"jack": 50000}}` splits a
household total between the spouses (each split must add up to the total). Without it a bare number belongs to the
first person in `ages`. Per-person values matter for state retirement exclusions (per person, by age).

Optional output field: `"extra": {...}` with oracle-specific diagnostics (deductions, AMT, credits, sensitivities).
`payroll_tax_employee` excludes the Additional Medicare Tax; RULES.md §4 `payroll` = `payroll_tax_employee` +
`additional_medicare_tax`. `federal_income_tax` excludes NIIT and the Additional Medicare Tax.
