#!/usr/bin/env bash
# Run both oracles on the plan-year cases, pinned and unpinned (4 processes in parallel). Meant for a machine with the
# oracle virtual environments, from anywhere:
#   bash oracles/run_plans.sh <cases.jsonl> <out dir>
# Writes <out dir>/{taxcalc,taxcalc_unpinned,pe,pe_unpinned}.jsonl.  TC_PY / PE_PY select the interpreters.
set -euo pipefail
cd "$(dirname "$0")/.."
CASES=${1:?usage: run_plans.sh <cases.jsonl> <out dir>}
OUT=${2:?usage: run_plans.sh <cases.jsonl> <out dir>}
TC_PY=${TC_PY:-$HOME/venvs/taxcalc/bin/python}
PE_PY=${PE_PY:-$HOME/venvs/pe/bin/python}
[ -x "$TC_PY" ] && [ -x "$PE_PY" ] || { echo "oracle interpreters not found (set TC_PY and PE_PY)"; exit 2; }
mkdir -p "$OUT"
tmp=$(mktemp -d)
"$TC_PY" -I oracles/plan_years_taxcalc.py < "$CASES" > "$tmp/taxcalc.jsonl" 2> "$tmp/tc.err" &
p1=$!
"$TC_PY" -I oracles/plan_years_taxcalc.py --unpinned < "$CASES" > "$tmp/taxcalc_unpinned.jsonl" 2> "$tmp/tcu.err" &
p2=$!
# PolicyEngine with overrides derives one tax-benefit system per year (slow): one process per year
python3 -I - "$CASES" "$tmp" <<'PY'
import json, sys
by = {}
for line in open(sys.argv[1]):
    if line.strip():
        by.setdefault(json.loads(line)["year"], []).append(line)
for y, ls in by.items():
    open(f"{sys.argv[2]}/pe_cases.{y}", "w").writelines(ls)
PY
pe_pids=()
for f in "$tmp"/pe_cases.*; do
  "$PE_PY" -I oracles/plan_years_pe.py < "$f" > "$f.out" 2> "$f.err" &
  pe_pids+=($!)
done
"$PE_PY" -I oracles/plan_years_pe.py --unpinned < "$CASES" > "$tmp/pe_unpinned.jsonl" 2> "$tmp/peu.err" &
p4=$!
fail=0
for p in $p1 $p2 $p4 "${pe_pids[@]}"; do wait "$p" || fail=1; done
if [ "$fail" != 0 ]; then tail -n 20 "$tmp"/*.err; rm -rf "$tmp"; exit 1; fi
cat "$tmp"/pe_cases.*.out > "$tmp/pe.jsonl"
mv "$tmp"/taxcalc.jsonl "$tmp"/taxcalc_unpinned.jsonl "$tmp"/pe.jsonl "$tmp"/pe_unpinned.jsonl "$OUT"/
rm -rf "$tmp"
echo "oracles: $(wc -l < "$CASES") cases, pinned and unpinned, written to $(basename "$OUT")/"
