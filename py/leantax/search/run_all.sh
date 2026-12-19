#!/usr/bin/env bash
# One command for the whole search (rerun it whenever inputs/ or the Lean model change):
#
#   py/leantax/search/run_all.sh                       # all four scenarios; solvers on the Boat VM $SEARCH_VM
#   py/leantax/search/run_all.sh stay_ca high_gain_shock
#   py/leantax/search/run_all.sh --local               # solvers on this machine (.venv-search, SOPLEX=...)
#   py/leantax/search/run_all.sh --report-only         # only re-evaluate with lean-tax and rewrite the report
#
# 1. (local)  compile + export each scenario  -> .work/search/<sc>/case.json, case.export.json
# 2. (VM)     MILP: HiGHS, SCIP cross-check, exact SoPlex polish; greedy baselines (remote_solve.sh)
# 3. (local)  lean-tax eval of best_plan.json and greedy_*.json -> eval.json, greedy_*.eval.json
# 4. (local)  report.py -> .work/search/<sc>/summary.json and .work/search/README.md
# Env: ALLOW_MISSING=1 passes --allow-missing to the case compiler (missing state files = no-tax placeholders).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
cd "$ROOT"
LOCAL=0; KEEP=0; REPORT_ONLY=0; SCEN=()
for a in "$@"; do
  case $a in
    --local) LOCAL=1 ;;
    --report-only) REPORT_ONLY=1 ;;
    -*) echo "unknown option $a" >&2; exit 2 ;;
    *) SCEN+=("$a") ;;
  esac
done
[ ${#SCEN[@]} -eq 0 ] && SCEN=(stay_ca free_1_move multi_move_col high_gain_shock)
OUT=.work/search
LEAN=lean/.lake/build/bin/lean-tax
B=${BOATRUN:-boat}
mkdir -p "$OUT"
STATES_SHA=$(cat inputs/law/2026/states/*.json | sha256sum | cut -d' ' -f1)

if [ $REPORT_ONLY = 0 ]; then
  # ---------------------------------------------------------------- 1. compile + export
  for sc in "${SCEN[@]}"; do
    d=$OUT/$sc
    mkdir -p "$d"
    rm -f "$d"/{best_plan,eval,summary,milp}.json "$d"/greedy_*.json
    flags=(); [ "${ALLOW_MISSING:-0}" = 1 ] && flags=(--allow-missing)
    if python3 -I py/leantax/compile_case.py "scenarios/$sc/scenario.json" -o "$d/case.json" "${flags[@]}" > "$d/compile.log" 2>&1; then
      echo official > "$d/compile.mode"
    else
      echo "[$sc] official compile_case.py failed (see $d/compile.log); using search/compile_compat.py" >&2
      python3 -I py/leantax/search/compile_compat.py "scenarios/$sc/scenario.json" -o "$d/case.json" "${flags[@]}" >> "$d/compile.log" 2>&1
      echo compat > "$d/compile.mode"
    fi
    "$LEAN" export "$d/case.json" > "$d/case.export.json"
    echo "$STATES_SHA" > "$d/states.sha256"
    sha256sum "$LEAN" | cut -d' ' -f1 > "$d/lean-tax.sha256"
    echo "[$sc] exported ($(wc -c < "$d/case.export.json") bytes)"
  done

  # ---------------------------------------------------------------- 2. solve
  if [ $LOCAL = 1 ]; then
    PY=${PY:-$ROOT/.venv-search/bin/python} SOPLEX=${SOPLEX:-soplex} THREADS=${THREADS:-2} \
      bash py/leantax/search/remote_solve.sh "$OUT" "${SCEN[@]}"
  else
    VM=${SEARCH_VM:-}
    CREATED=0
    [ -n "$VM" ] || { echo "set SEARCH_VM=<Boat VM id> (see docs/REPRODUCING.md), or use --local" >&2; exit 2; }
    cleanup() { if [ $CREATED = 1 ] && [ $KEEP = 0 ]; then "$B" delete "$VM" --yes > /dev/null 2>&1 && echo "deleted VM $VM"; fi; }
    trap cleanup EXIT
    STAGE=$(mktemp -d)
    mkdir -p "$STAGE/py/leantax/search" "$STAGE/runs"
    cp py/leantax/__init__.py py/leantax/dsl.py "$STAGE/py/leantax/"
    cp py/leantax/search/*.py py/leantax/search/*.sh "$STAGE/py/leantax/search/"
    for sc in "${SCEN[@]}"; do mkdir -p "$STAGE/runs/$sc"; cp "$OUT/$sc"/case.json "$OUT/$sc"/case.export.json "$STAGE/runs/$sc/"; done
    "$B" exec "$VM" -- bash -lc 'rm -rf ~/lean-tax-search && mkdir -p ~/lean-tax-search' > /dev/null
    "$B" push "$VM" "$STAGE" --to /home/user/lean-tax-search > /dev/null
    "$B" exec "$VM" --timeout 0 -- bash -lc \
      "PY=\$HOME/venvs/search/bin/python SOPLEX=\$HOME/opt/soplex/bin/soplex THREADS=${THREADS:-2} bash ~/lean-tax-search/py/leantax/search/remote_solve.sh ~/lean-tax-search/runs ${SCEN[*]} && tar czf ~/lean-tax-search/results.tgz -C ~/lean-tax-search/runs --exclude='*.lp' --exclude='*.sol' --exclude=case.json --exclude=case.export.json ${SCEN[*]}" \
      > "$STAGE/exec.log" 2>&1 || true
    "$B" files get "$VM" /home/user/lean-tax-search/results.tgz "$STAGE/results.tgz" > /dev/null
    tar xzf "$STAGE/results.tgz" -C "$OUT"
    rm -rf "$STAGE"
  fi
fi

# ---------------------------------------------------------------- 3. Lean evaluation
for sc in "${SCEN[@]}"; do
  d=$OUT/$sc
  for p in best_plan greedy_rule greedy_myopic; do
    [ -f "$d/$p.json" ] || { echo "[$sc] missing $p.json" >&2; continue; }
    e=$d/$([ $p = best_plan ] && echo eval || echo $p.eval).json
    "$LEAN" eval "$d/case.json" "$d/$p.json" > "$e"
    python3 -c "import json,sys; j=json.load(open('$e')); print('[$sc] $p: legal', j['legal'], 'TW', j['terminal_wealth_usd'])"
  done
done

# ---------------------------------------------------------------- 4. report
python3 -I py/leantax/search/report.py "$OUT" "${SCEN[@]}"
