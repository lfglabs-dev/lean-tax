#!/usr/bin/env bash
# Statutory-fidelity audit: one tax year of OUR Lean model vs Tax-Calculator 6.9.1 (federal) and
# PolicyEngine-US 2.235.1 (federal + state), from the recorded oracle outputs in oracles/out.tar.gz (no oracle rerun).
#
#   bash audit/fidelity.sh [--no-mutant]
#
# 1. builds the CLI (lean/, `lake build lean-tax`) and runs `lean-tax year` on every grid case
#    (law compiled from inputs/ by py/leantax/compile_case.py's functions, see audit/fidelity/harness.py `cases`);
# 2. writes evidence/fidelity/: per-quantity diff CSVs, state_income_tax.csv, mismatches.csv (each |diff| > $1 with
#    its explanation), effects.csv, cliffs.csv (+ the IRMAA tier table), summary.{csv,json,md}, ours*.jsonl;
# 3. mutant test (skipped with --no-mutant): in throwaway copies, (a) a Lean rule mutant, NIIT threshold
#    +$10,000 in lean/LeanTax/Model/Rules.lean, and (b) a law-input mutant, California's 9.3% bracket -> 9.4%
#    in inputs/law/2026/states/CA.json; the harness must flag both (evidence/fidelity/mutant_test.txt).
#    The real model files are never edited. Exit code 1 if a mutant goes undetected.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
OUT=$ROOT/evidence/fidelity
O=$ROOT/oracles/out
PY="python3 -I"
FID="$PY $ROOT/audit/fidelity/harness.py"
MUTANT=1
[ "${1:-}" = "--no-mutant" ] && MUTANT=0
TMP=$(mktemp -d "${TMPDIR:-/tmp}/fidelity.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$OUT"
[ -f "$O/grid.jsonl" ] || tar -xzf "$ROOT/oracles/out.tar.gz" -C "$ROOT/oracles"   # recorded oracle outputs

build() {  # build lean-tax in directory $1, log to $2
  if ! (cd "$1" && lake build lean-tax > "$2" 2>&1); then tail -n 40 "$2"; exit 1; fi
}

echo "== build lean-tax"
build "$ROOT/lean" "$TMP/build.log"
BIN=$ROOT/lean/.lake/build/bin/lean-tax
python3 -I audit/household.py | tee "$OUT/household.txt"

echo "== our model on $(wc -l < "$O/grid.jsonl") grid cases"
$FID cases "$O/grid.jsonl" > "$TMP/year_cases.jsonl"
"$BIN" year "$TMP/year_cases.jsonl" > "$OUT/ours.jsonl"
$FID irmaa-cases > "$TMP/irmaa_cases.jsonl"
"$BIN" year "$TMP/irmaa_cases.jsonl" > "$OUT/ours_irmaa.jsonl"

echo "== diffs, explanations, cliffs"
$FID report "$O/grid.jsonl" "$OUT/ours.jsonl" "$O/taxcalc.jsonl" "$O/pe.jsonl" --out "$OUT" \
  --irmaa "$OUT/ours_irmaa.jsonl"
column -s, -t < "$OUT/summary.csv"

[ "$MUTANT" = 1 ] || exit 0

echo "== mutant test"
LOG=$OUT/mutant_test.txt
: > "$LOG"
run() { { printf '$'; printf ' %q' "$@"; echo; } | sed "s#$TMP#\$TMP#g; s#$ROOT/##g" >> "$LOG"; "$@"; }
status=0

# (a) Lean rule mutant: NIIT threshold + $10,000 (250,000 -> 260,000), in a copy of lean/
M=$TMP/mut_lean
mkdir -p "$M" "$OUT/mutants/lean_niit_threshold"
mkdir -p "$M/lean" && (cd "$ROOT/lean" && tar cf - --exclude=Proofs .) | (cd "$M/lean" && tar xf -)
run sed -i 's/  let excess ← relu agi f.niitThr$/  let excess ← relu agi (f.niitThr + 10000)  -- MUTANT/' \
  "$M/lean/LeanTax/Model/Rules.lean"
grep -q "MUTANT" "$M/lean/LeanTax/Model/Rules.lean" || { echo "mutation (a) did not apply"; exit 1; }
diff -u "$ROOT/lean/LeanTax/Model/Rules.lean" "$M/lean/LeanTax/Model/Rules.lean" | sed "s#$TMP#\$TMP#g; s#$ROOT/##g" >> "$LOG" || true
echo "\$ (cd \$TMP/mut_lean/lean && lake build lean-tax)" >> "$LOG"
build "$M/lean" "$TMP/build_mut.log"
run "$M/lean/.lake/build/bin/lean-tax" year "$TMP/year_cases.jsonl" > "$M/ours.jsonl"
$FID report "$O/grid.jsonl" "$M/ours.jsonl" "$O/taxcalc.jsonl" "$O/pe.jsonl" --out "$M/report" > /dev/null
echo "\$ python3 -I audit/fidelity/harness.py report ... --out \$TMP/mut_lean/report" >> "$LOG"
cp "$M/report/summary.json" "$M/report/summary.csv" "$OUT/mutants/lean_niit_threshold/"
run $FID compare "$OUT/summary.json" "$M/report/summary.json" >> "$LOG" || status=1
echo >> "$LOG"

# (b) law-input mutant: California 9.3% bracket -> 9.4%, in a copy of inputs/
M=$TMP/mut_law
mkdir -p "$M" "$OUT/mutants/law_ca_rate"
cp -a "$ROOT/inputs" "$M/inputs"
run sed -i 's/"0\.093"/"0.094"/' "$M/inputs/law/2026/states/CA.json"
grep -q '"0.094"' "$M/inputs/law/2026/states/CA.json" || { echo "mutation (b) did not apply"; exit 1; }
diff -u "$ROOT/inputs/law/2026/states/CA.json" "$M/inputs/law/2026/states/CA.json" | sed "s#$TMP#\$TMP#g; s#$ROOT/##g" >> "$LOG" || true
run $FID cases "$O/grid.jsonl" --root "$M" > "$M/year_cases.jsonl"
run "$BIN" year "$M/year_cases.jsonl" > "$M/ours.jsonl"
$FID report "$O/grid.jsonl" "$M/ours.jsonl" "$O/taxcalc.jsonl" "$O/pe.jsonl" --out "$M/report" --root "$M" > /dev/null
echo "\$ python3 -I audit/fidelity/harness.py report ... --root \$TMP/mut_law --out \$TMP/mut_law/report" >> "$LOG"
cp "$M/report/summary.json" "$M/report/summary.csv" "$OUT/mutants/law_ca_rate/"
run $FID compare "$OUT/summary.json" "$M/report/summary.json" >> "$LOG" || status=1

grep -E "MUTANT (NOT )?DETECTED|FLAGGED" "$LOG"
exit $status
