#!/usr/bin/env bash
# Optimize-and-prove pipeline for one job, run on the solver VM by `py/leantax/tool.py optimize`.
#   tool_remote.sh <job id>       job dir: ~/lean-tax/.work/jobs/<job> with case.json, case.export.json
# Steps (status in <job>/status): search (MILP: HiGHS, SCIP check, exact SoPlex polish) -> certificate
# (untrusted builder) -> Lean kernel check of `Proofs.Job<id>.optimal` -> result.json.
set -uo pipefail
job=$1
R=$HOME/lean-tax
d=$R/.work/jobs/$job
PY=$HOME/venvs/search/bin/python
export PYTHONHASHSEED=0
cd "$R"
stamp() { date +%s; }
fail() { echo "failed: $1" > "$d/status"; exit 1; }
t0=$(stamp)

echo searching > "$d/status"
( cd py && "$PY" -u -m leantax.search.milp "$d/case.export.json" --out "$d" --soplex "$HOME/opt/soplex/bin/soplex" \
    --threads 4 ) > "$d/milp.log" 2>&1 || fail "search (see milp.log)"
[ -f "$d/best_plan.json" ] || fail "search found no plan"
t1=$(stamp)

echo certifying > "$d/status"
mm=$("$PY" -c "import json; print(json.load(open('$d/case.export.json'))['max_moves'])")
if [ "$mm" = 0 ]; then
  "$PY" -u py/leantax/cert/cutcert.py "$d/case.export.json" "$d/best_plan.json" -o "$d/cert.json" \
    > "$d/cert.log" 2>&1 || fail "certificate (see cert.log)"
else
  tied=$("$PY" -c "import json; print(any(y['wages_tied'] for y in json.load(open('$d/case.export.json'))['years']))")
  mode=leave-home; [ "$tied" = True ] && mode=bc
  "$PY" -u py/leantax/cert/multicert.py "$d/case.export.json" "$d/best_plan.json" -o "$d/cert.json" --mode $mode \
    > "$d/cert.log" 2>&1 || fail "certificate (see cert.log)"
fi
"$PY" -c "import json; c=json.load(open('$d/cert.json')); json.dump(c['plan'], open('$d/plan.json','w'))"
t2=$(stamp)

echo checking > "$d/status"
name=Job$job
"$PY" py/leantax/cert/lean_files.py "$name" "$d/case.json" "$d/cert.json" "$d/plan.json" --parts 12 > /dev/null
# Each part needs about 3 GB: build the parts in two batches of 6 so a 32 GB VM never runs 12 at once.
( source "$HOME/.elan/env"; cd lean && M=Proofs.$name &&
  lake build $M.Tb $M.Attained && lake build $(for i in 0 1 2 3 4 5; do echo $M.Part$i; done) &&
  lake build $(for i in 6 7 8 9 10 11; do echo $M.Part$i; done) && lake build $M.Main ) > "$d/lean.log" 2>&1 ||
  fail "Lean check (see lean.log)"
axioms=$(grep -o "'Proofs.$name.optimal' depends on axioms: \[[^]]*\]" "$d/lean.log" | head -1)
[ -n "$axioms" ] || fail "no axioms line in lean.log"
t3=$(stamp)

"$PY" - "$d" "$name" "$axioms" $((t1-t0)) $((t2-t1)) $((t3-t2)) <<'EOF'
import json, sys
d, name, axioms, ts, tc, tl = sys.argv[1], sys.argv[2], sys.argv[3], *map(int, sys.argv[4:7])
c = json.load(open(f"{d}/cert.json"))
ax = axioms.split("axioms: ")[1].strip("[]").split(", ")
ok = set(ax) <= {"propext", "Classical.choice", "Quot.sound"}
json.dump({"status": "proved" if ok else "unexpected axioms", "W": c["W"], "W_usd": c["W_usd"], "plan": c["plan"],
           "theorem": f"Proofs.{name}.optimal", "statement": "(legal inp P = true ∧ terminalWealth inp P = W) ∧ "
           "∀ Q, legal inp Q = true → terminalWealth inp Q ≤ W", "axioms": ax,
           "seconds": {"search": ts, "certificate": tc, "lean_check": tl}}, open(f"{d}/result.json", "w"), indent=1)
EOF
echo done > "$d/status"
