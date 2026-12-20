#!/usr/bin/env bash
# Run both oracles on the grid.  Needs the oracle environments in ~/venvs, from anywhere:
#   bash oracles/run_all.sh [pe_shards] [pe_batch]
# Writes oracles/out/{grid.jsonl,taxcalc.jsonl,pe.jsonl,results.csv,summary.txt,run_info.json}.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=oracles/out
SHARDS=${1:-8}
BATCH=${2:-400}
TC_PY=${TC_PY:-$HOME/venvs/taxcalc/bin/python}
PE_PY=${PE_PY:-$HOME/venvs/pe/bin/python}
mkdir -p "$OUT"
python3 -I oracles/run_grid.py grid > "$OUT/grid.jsonl"
N=$(wc -l < "$OUT/grid.jsonl")
echo "grid: $N cases"

t0=$(date +%s)
"$TC_PY" -I oracles/taxcalc_run.py < "$OUT/grid.jsonl" > "$OUT/taxcalc.jsonl"
t1=$(date +%s)
echo "taxcalc: $(wc -l < "$OUT/taxcalc.jsonl") results in $((t1 - t0)) s"

tmp=$(mktemp -d)
split -n l/"$SHARDS" -d -a 3 "$OUT/grid.jsonl" "$tmp/part."
pids=()
for f in "$tmp"/part.[0-9][0-9][0-9]; do
  "$PE_PY" -I oracles/pe_run.py --batch "$BATCH" < "$f" > "$f.out" 2> "$f.err" &
  pids+=($!)
done
fail=0
for p in "${pids[@]}"; do wait "$p" || fail=1; done
if [ "$fail" != 0 ]; then tail -n 30 "$tmp"/part.*.err; exit 1; fi
cat "$tmp"/part.[0-9][0-9][0-9].out > "$OUT/pe.jsonl"
rm -rf "$tmp"
t2=$(date +%s)
echo "policyengine: $(wc -l < "$OUT/pe.jsonl") results in $((t2 - t1)) s ($SHARDS shards, batch $BATCH)"

python3 -I oracles/run_grid.py merge "$OUT/grid.jsonl" "$OUT/taxcalc.jsonl" "$OUT/pe.jsonl" > "$OUT/results.csv"
python3 -I oracles/run_grid.py summary "$OUT/grid.jsonl" "$OUT/taxcalc.jsonl" "$OUT/pe.jsonl" | tee "$OUT/summary.txt"
TCV=$("$TC_PY" -c 'import taxcalc; print(taxcalc.__version__)')
PEV=$("$PE_PY" -c 'from importlib.metadata import version as v; print(v("policyengine-us"), v("policyengine-core"))')
cat > "$OUT/run_info.json" <<JSON
{"cases": $N, "taxcalc_version": "$TCV", "policyengine_us_core_versions": "$PEV",
 "taxcalc_seconds": $((t1 - t0)), "policyengine_seconds": $((t2 - t1)), "pe_shards": $SHARDS, "pe_batch": $BATCH,
 "nproc": $(nproc), "finished_utc": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"}
JSON
cat "$OUT/run_info.json"
