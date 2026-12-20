# Statutory fidelity audit (one tax year vs Tax-Calculator and PolicyEngine)

Regenerate everything here from the existing oracle outputs (no oracle rerun, about 1 minute):

    bash audit/fidelity.sh              # report + cliff probes + both mutant tests
    bash audit/fidelity.sh --no-mutant  # report + cliff probes only

## How it works

- `lean-tax year <cases.jsonl>` (lean/LeanTax/Fidelity.lean, wired in lean/Main.lean) evaluates ONE tax year of
  the real model: it builds a one-year `CaseInput` and calls the same functions the planner uses (`program`,
  `stateLiability`, `payroll`, `seniorDeduction`, `medicarePremiums`), then reads the model's own labels (AGI,
  taxable SS, taxable income, federal income tax, NIIT, ...). No rule is re-implemented.
- `audit/fidelity/harness.py cases` turns each grid case (oracles/out/grid.jsonl) into a year case, reading the law
  from inputs/ exactly as compile_case.py does. `report` diffs our numbers against oracles/out/taxcalc.jsonl
  (federal) and oracles/out/pe.jsonl (federal and all 50 states + DC) and explains every difference > $1.
- Explanations live in audit/fidelity/effects/. Each "effect" is a cited, executable statement of one known
  difference (what the statute or the oracle does that the model does not), with a kind: `simplification`
  (documented in docs/RULES.md or the state file's `unmodeled` list), `param_estimate`, `oracle_quirk` or
  `model_bug`. A mismatch is explained when at most 3 effects (Missouri: 5) together move our number to the oracle's
  within $1 (plus a stated rounding tolerance for table-based states). An effect that would break a case that currently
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
| federal_income_tax | TC | 3 | 11,385.00 | WA-P-WACG-1289999-ret | 0 | 0 | 0 | 0 | 3 |
| federal_income_tax | PE | 96 | 11,385.01 | WA-P-WACG-1290001-ret | 0 | 0 | 0 | 0 | 96 |
| state_income_tax | PE | 1,160 | 3,153.56 | NE-CG-001 | 0 | 48 | 268 | 73 | 771 |

Required states: CA 0 (max 0.01), TX 0, FL 0, WA 0, IL 9 (all simplification), PA 255 (113 oracle quirk,
142 simplification), NY 4 (all simplification: the household credit). Also exact: AK, IN, KS, LA, MI, NC, NH, NV, OK,
SD, TN, UT, WY. Per-state table: summary_states.csv. 1 contradiction (MN, below). No unexplained federal row.

### Model bugs: none known

The first audit of this model found model bugs (rows counted as `model_bug`). They are fixed in the model, and their
effects are gone, because the model no longer has the difference: the federal "smaller of" (IRC 1(h)(1)); the NY
supplemental tax on NY AGI and the taxable-income test of its tiers 2 and 3; Alabama's itemized employee FICA; Colorado's
Social Security that uses up the pension cap; DC and Mississippi spouses taxed separately on the same return; the
Idaho, Missouri, New Jersey and Wisconsin Medicare premium subtractions; New Jersey's line 28a tiers on all
pension income and its 2% medical floor; Wisconsin's sliding standard deduction on Wisconsin income. docs/RULES.md
sections 4 and 7 state the rules; docs/DELTAS.md section 3 lists what is still different.

What the state effects now explain are differences that remain on purpose or come from the oracle: the model splits
investment income 50/50 between the spouses (DC-INVESTMENT-INCOME-OWNER, MS-INVESTMENT-INCOME-OWNER, the grid gives all of it to
Jack); Missouri's tax by share of income is a doubled schedule (MO-COMBINED-RETURN-RATIO, up to $181 a year) and subtracts 85% of the
premiums (MO-PREMIUM-TAXABLE-SHARE); and the model's Medicare premiums are Part B + D at this year's AGI tier while
PolicyEngine imputes Part B only (ID-, MO-, NJ-, WI-PE-PART-B-ONLY).

### Oracle quirks and parameter estimates (the oracle, not the law, differs)

PA-HSA-DEDUCTION (PE does not deduct HSA contributions; PA follows federal rules, PA PIT Guide), DC-PE-STANDARD-DEDUCTION
(PE $30,650 vs $30,000), ME-PE-2026-INDEXED-AMOUNTS (PE's own 2026 indexing; one value, $255,800, is taken from PE output,
<= $2/yr), CT-PE-ROTH-CONVERSION-NOT-SUBTRACTED, MO-PE-NIIT-IN-FEDERAL-TAX-DEDUCTION, RI-PE-SS-FRA-AT-66,
RI-PE-PENSION-BELOW-FRA, SC-PE-TWEC-GROSS-WAGES, WI-STD-DEDUCTION-TABLE (PE reads the form's $500-bin table, up to $2.65),
ID-, MO-, NJ-, WI-PE-PART-B-ONLY (premiums, below); param estimates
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
- The model's state programs read the Medicare premiums at the IRMAA tier of this year's AGI (the grid case has no MAGI of
  two years earlier). PE imputes the Part B premium only, at the tier of this year's AGI deflated by two years of
  inflation; the ID, MO, NJ and WI `-PE-PART-B-ONLY` effects are that difference.
- DC, DE, GA and MS split investment income 50/50 between spouses (simplification); the household split differs (~60/40).
- The Social Security share of each spouse, the mortgage interest (left out, see docs/RULES.md section 10) and the
  premiums are inputs of the year program, not of the grid.
