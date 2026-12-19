# Statutory fidelity audit (one tax year vs Tax-Calculator and PolicyEngine)

Regenerate everything here from the existing oracle outputs (no oracle rerun, about 1 minute):

    bash audit/fidelity.sh              # report + cliff probes + both mutant tests
    bash audit/fidelity.sh --no-mutant  # report + cliff probes only

## How it works

- `lean-tax year <cases.jsonl>` (lean/LeanTax/Fidelity.lean, wired in lean/Main.lean) evaluates ONE tax year of
  the real model: it builds a one-year `CaseInput` and calls the same functions the planner uses (`program`,
  `stateLiability`, `payroll`, `seniorDeduction`, `medicarePremiums`), then reads the model's own labels (AGI,
  taxable SS, taxable income, federal income tax, NIIT, ...). No rule is re-implemented.
- `py/leantax/fidelity.py cases` turns each grid case (oracles/out/grid.jsonl) into a year case, reading the law
  from inputs/ exactly as compile_case.py does. `report` diffs our numbers against oracles/out/taxcalc.jsonl
  (federal) and oracles/out/pe.jsonl (federal and all 50 states + DC) and explains every difference > $1.
- Explanations live in py/leantax/fidelity_effects/. Each "effect" is a cited, executable statement of one known
  difference (what the statute or the oracle does that the model does not), with a kind: `simplification`
  (documented in docs/RULES.md or the state file's `unmodeled` list), `param_estimate`, `oracle_quirk` or
  `model_bug`. A mismatch is explained when at most 3 effects together move our number to the oracle's within $1
  (plus a stated rounding tolerance for table-based states). An effect that would break a case that currently
  matches is reported as a contradiction.
- Wage-based state payroll taxes (CA SDI, NY PFL, WA PFML, ...) are reported apart from state income tax
  (`state_wage_tax`), since PolicyEngine's state income tax does not include them.

## Files

The large per-quantity CSVs and `ours*.jsonl` are stored in `data.tar.gz` (`tar xzf data.tar.gz`); `audit/fidelity.sh` regenerates them.

| file | content |
|---|---|
| ours.jsonl, ours_irmaa.jsonl | our model's numbers per grid case / per IRMAA probe |
| fed_<quantity>.csv | per-case diff vs TC and PE: agi, taxable_social_security, taxable_income, federal_income_tax, niit, payroll_tax_employee, additional_medicare_tax |
| state_income_tax.csv | per-case diff vs PE, all 51 jurisdictions |
| mismatches.csv | every diff > $1 with status, explaining effects and residual (closest attempt for unexplained rows) |
| summary.csv, summary_states.csv, summary.md, summary.json | counts > $1, max diff, worst case, breakdown by explanation kind |
| effects.csv | every effect: kind, cases explained, matching cases it would break, citation text |
| cliffs.csv | cliff probes (IRMAA, NIIT, Additional Medicare, WA capital gains, senior deduction, SS, 0% CG, age) |
| mutant_test.txt, mutants/ | mutant commands, diffs and harness output |

## Results (5,668 grid cases, TY2026 law)

| quantity | oracle | mismatches > $1 | max abs diff | worst case | model bug | unexplained | oracle quirk | param estimate | simplification |
|---|---|---|---|---|---|---|---|---|---|
| agi, taxable SS, taxable income | TC, PE | 0 | 0.00 | | | | | | |
| niit, employee payroll, Additional Medicare | TC, PE | 0 | 0.00 | | | | | | |
| federal_income_tax | TC | 17 | 11,385.00 | WA-P-WACG-1289999-ret | 14 | 0 | 0 | 0 | 3 |
| federal_income_tax | PE | 110 | 11,385.01 | WA-P-WACG-1290001-ret | 14 | 0 | 0 | 0 | 96 |
| state_income_tax | PE | 1,457 | 3,153.56 | NE-CG-001 | 413 | 48 | 181 | 48 | 767 |

Required states: CA 0 (max 0.01), TX 0, FL 0, WA 0, IL 9 (all simplification), PA 255 (113 oracle quirk,
142 simplification), NY 266 (223 model bug, 43 simplification). Also exact: AK, IN, KS, LA, MI, NC, NH, NV, OK,
SD, TN, UT, WY. Per-state table: summary_states.csv. 1 contradiction (MN, below). No unexplained federal row.

### Model bugs found (not fixed; model rules untouched)

| effect | cases | what | size for the household |
|---|---|---|---|
| FED-QDCG-SMALLER-OF | 14 (x2 oracles) | IRC 1(h)(1) / QDCG worksheet line 25 "smaller of" missing from RULES section 4 and `federalTax` | up to $57 in 2026 and $66 in projected 2031 |
| NY-SUPPLEMENTAL-ON-NY-AGI | 223 | NY supplemental tax (recapture) keyed on federal AGI; the law (IT-201-I line 39, worksheets 1-3) uses NY AGI | ~$175-$215/yr in household-like cases; up to $333/$807/$3,071 by tier |
| AL-FICA-ITEMIZED | 9 | AL Schedule A deducts employee FICA; "standard deduction always wins" (RULES section 4) is false for AL | $439-$458/yr 2026-28 |
| CO-SS-USES-PENSION-CAP | 21 | CO SS subtraction uses up the pension cap; CO.json treats SS as separate and calls 2031 "exact" | understated ~$400-$470/yr 2031-32, ~$1,300-$1,550/yr from 2033 |
| DC-SEPARATE-ON-SAME-RETURN | 26 | DC married filing separately on the same return not offered | ~$1,600/yr 2026-28, ~$750-$800/yr 2031+ |
| ID-MEDICARE-PREMIUM-DEDUCTION | 36 | Idaho Code 63-3022P Medicare premium deduction missing | ~$140-$200/yr 2028-30, ~$280-$400/yr from 2031 |
| MO-COMBINED-RETURN-PER-SPOUSE | 40 | RSMo 143.031: each spouse taxed on own share of the schedule | up to $181/yr, every year |
| MO-HEALTH-PREMIUM-SUBTRACTION | 34 | RSMo 143.121.7 health/Medicare premium subtraction missing | ~$115-$230/yr from 2028, more in IRMAA years |
| NJ-PENSION-EXCLUSION-CAP-ORDER | 4 | NJ-1040 line 28a: 50%/25% tiers apply to all line 20a income, not min(income, $100k) | ~$276/yr 2029-30 |
| NJ-MEDICAL-EXPENSES | 20 | NJ medical deduction (> 2% of income, incl. Part B premiums) missing | ~$100/yr from 2031 |
| WI-MEDICARE-PREMIUM-SUBTRACTION, WI-MEDICARE-IRMAA-SUBTRACTION | 36, 7 | Wis. Stat. 71.05(6)(b)28 Medicare premium subtraction missing | ~$130-$155/yr 2028-30, ~$260-$310/yr from 2031 |

The household's home state, CA, has no mismatch. The move scenarios (scenarios/free_1_move/scenario.json,
multi_move_col.json) let the planner compare every state, so each state bug can bias a move decision toward or away
from that state.

### Oracle quirks and parameter estimates (the oracle, not the law, differs)

PA-HSA-DEDUCTION (PE does not deduct HSA contributions; PA follows federal rules, PA PIT Guide), DC-PE-STANDARD-DEDUCTION
(PE $30,650 vs $30,000), ME-PE-2026-INDEXED-AMOUNTS (PE's own 2026 indexing; one value, $255,800, is taken from PE output,
<= $2/yr), CT-PE-ROTH-CONVERSION-NOT-SUBTRACTED, MO-PE-NIIT-IN-FEDERAL-TAX-DEDUCTION, RI-PE-SS-FRA-AT-66,
RI-PE-PENSION-BELOW-FRA, SC-PE-TWEC-GROSS-WAGES, WI-PE-IRMAA-LOOKBACK-TIER; param estimates
ID-ZERO-RATE-PBF-FOOD-CREDIT and MT-SENIOR-SUBTRACTION-2026. Federal: 93 PE cases differ by the Saver's credit
(FED-PE-CREDITS, simplification: the model has no nonrefundable credits) and 3 by AMT at $1.29M of gains (FED-AMT).

### Simplifications

All other explained rows are simplifications already listed in docs/RULES.md or the state file's `unmodeled` list
(e.g. PA Schedule SP tax forgiveness, IL senior exemption above $500k AGI, NY household credit, AZ/CO/MD/OH/VA senior
items, NM/VT/HI capital-gain rules). effects.csv has the text and citation of each.

### Not explained (48) and contradiction (1)

- AR, 46 cases: after the exact-statute recomputation (AR-HIGH-INCOME-TABLE-STATUS-4-65-SPECIAL, covering AR.json's
  documented simplifications) and PE's missing HSA adjustment, PE still differs by $5.77-$84.31 (closest attempts in
  mismatches.csv). Most likely PE's estimated 2026 Arkansas parameters; not encoded because the values could only be
  fitted to PE. No evidence of a model bug beyond the documented simplification.
- OR-CW-001 (-$217.00) and OR-CR-001 (-$62.56): exactly 8.75% x our federal tax; PE subtracts no federal tax at AGI
  $69.5k-$72k, where Oregon's federal tax subtraction applies in full. Likely a PE quirk; below the household's income range.
- Contradiction: MN-MARRIAGE-CREDIT would break MN-CW-002, where PE and the model agree at $5,339.05 but the statute
  gives a $77 credit (PE leaves IRA/conversion income out of earned income). Both are off by $77 there.

## Cliff probes (cliffs.csv: 106 rows, all agree to the cent)

| probe | result |
|---|---|
| IRMAA, MAGI 217,999 / 218,000 / 218,001 | $2,434.80 / $2,434.80 / $3,583.20 per person per year (jump +$1,148.40); every tier edge (274k, 342k, 410k, 750k) matches the CMS 2026 table |
| NIIT, MAGI 249,999 / 250,000 / 250,001 | $0.00 / $0.00 / $0.04 (ours = TC = PE) |
| Additional Medicare, wages 249,999 / 250,000 / 250,001 | $0.00 / $0.00 / $0.01 (ours = TC = PE) |
| WA capital gains, exemption $290,000 (WA.json) | 289,999 -> 0, 290,000 -> 0, 290,001 -> $0.07, 291,000 -> $70 (= PE) |
| WA 9.9% surcharge above $1,290,000 | 1,289,999 -> $69,999.93, 1,290,000 -> $70,000.00, 1,290,001 -> $70,000.10 (= PE) |

The oracles compute no IRMAA; IRMAA is checked against the CMS 2026 table, assuming the probe MAGI is the
look-back (t-2) MAGI.

## Mutant test (mutant_test.txt)

Both mutants are built in a temporary copy; the real model files are never touched.

| mutant | result |
|---|---|
| Lean rule: NIIT threshold + $10,000 in Rules.lean | niit: 0 -> 539 mismatches vs each oracle, all unexplained; MUTANT DETECTED |
| Law input: CA 9.3% bracket -> 9.4% in CA.json | state_income_tax unexplained 48 -> 280; MUTANT DETECTED |

## Caveats

- The grid and this audit use TY2026 law only; later years are the model's own indexing.
- PE's state income tax includes refundable state credits; wage-based payroll taxes are excluded on our side.
- The ID, MO, NJ and WI premium effects impute the Part B premium the way PE does (IRMAA look-back MAGI estimated
  as this year's MAGI deflated by two years of inflation), because the grid case has no earlier MAGI.
- DE and GA split investment income 50/50 between spouses (simplification); the household split differs (~60/40).
- Documentation issues found on the way: CO.json `unmodeled` item 2 ("exact in 2031") is wrong; RULES section 4
  "standard deduction always wins" is false for AL; NY.json calls its recapture encoding "exact otherwise".
