#!/usr/bin/env bash
# Proof-integrity checks for the four certificates. Heavy (2 to 5 GB per part, hours of CPU time): run it on the
# machine that holds the Lean build (audit/run_audit.sh calls this script).
#
#   bash audit/proof_integrity.sh            # writes evidence/proof/*.txt
#
# 1. build every certificate (LEAN_JOBS parts at a time, default: what memory allows, up to 6; each file compiled with --trust=0 via lakefile.toml);
# 2. lean/Statement.lean (15-25 lines, exact W literals) with --trust=0, and its `#print axioms`;
# 3. audit/Witnesses.lean: every suboptimal legal witness, its statement and its axioms;
# 4. source scan for escape hatches (sorry, native_decide, extern/implemented_by, new axioms, skipKernelTC, ...);
# 5. leanchecker: replays every declaration of every LeanTax/Proofs module through the kernel again, in fresh
#    processes (Lean 4.36's --trust=0 does not re-check imported modules, so this is the re-check). A module on which
#    leanchecker crashes (a signal, not a kernel error) is replayed again with --fresh;
set -uo pipefail
cd "$(dirname "$0")/../lean" || exit 1
. ../scripts/env.sh
. ../scripts/lean_parts.sh     # build_proof, honours LEAN_JOBS
OUT=../evidence/proof
mkdir -p "$OUT"
: > "$OUT/summary.txt"     # no stale verdict if this run stops early
TB=$(dirname "$(elan which lean 2>/dev/null || command -v lean)")   # toolchain bin: leanchecker
export TB
{ date -u; lean --version; (cd "$TB" && sha256sum lean leanchecker); } > "$OUT/tools.txt" 2>&1
NAMES=${NAMES:-"StayCa Free1Move HighGainShock MultiMoveCol"}
ok=1
t0=$(date +%s)

: > "$OUT/build.log"
bash ../scripts/unpack_certificates.sh >> "$OUT/build.log" 2>&1
# shellcheck disable=SC2046    # the file list is meant to split
( cd .. && sha256sum lean/lean-toolchain lean/lakefile.toml lean/*.lean \
    $(find lean/LeanTax lean/Proofs -name "*.lean" | sort) audit/Witnesses.lean \
    scenarios/*/case.json scenarios/*/plan.json scenarios/*/certificate.json \
    scenarios/*/baselines/greedy_*.json ) > "$OUT/inputs.sha256"
tm=$(date +%s)
lake build LeanTax lean-tax >> "$OUT/build.log" 2>&1 || ok=0
echo "BUILD TIME model $(( $(date +%s) - tm )) s" >> "$OUT/build.log"
for N in $NAMES; do
  tn=$(date +%s)
  build_proof "$N" >> "$OUT/build.log" 2>&1 || { echo "BUILD FAILED $N" >> "$OUT/build.log"; ok=0; }
  echo "BUILD TIME $N $(( $(date +%s) - tn )) s" >> "$OUT/build.log"
done
t1=$(date +%s)

lake env lean --trust=0 Statement.lean > "$OUT/statement.txt" 2>&1 || ok=0
lake env lean --trust=0 ../audit/Witnesses.lean > "$OUT/witnesses.txt" 2>&1 || ok=0
t2=$(date +%s)

grep -rnE "sorry|native_decide|implemented_by|@\[extern|^[[:space:]]*axiom[[:space:]]|unsafe|skipKernelTC|ofReduceBool|Lean\.trustCompiler" \
  LeanTax Proofs Statement.lean ../audit/Witnesses.lean > "$OUT/scan.txt" 2>&1
[ -s "$OUT/scan.txt" ] && ok=0

mods=$( { echo LeanTax; find LeanTax -name '*.lean'; for N in $NAMES; do find "Proofs/$N" -name '*.lean'; done; } |
        sed 's/\.lean$//; s|/|.|g' | sort -u)
lc_one() {   # one module; leanchecker 4.36 segfaults while loading two of the model's modules (LeanTax.Model and
             # the root LeanTax), before checking anything: those are replayed with --fresh (the module and all its
             # imports re-checked from scratch), which works
  m=$1; e=$(mktemp)
  if (ulimit -s unlimited; lake env "$TB/leanchecker" "$m") > /dev/null 2> "$e"; then echo "ok   $m"
  else
    c=$?
    if [ $c -ge 128 ] && (ulimit -s unlimited; lake env "$TB/leanchecker" --fresh "$m") > /dev/null 2> "$e"; then
      echo "ok   $m (crashed with signal $((c - 128)); --fresh replay passed)"
    else echo "FAIL $m: exit $c $(head -c 300 "$e" | tr '\n' ' ')"; fi
  fi
  rm -f "$e"
}
export -f lc_one
lake build LeanTax.Fidelity >> "$OUT/build.log" 2>&1     # audit-only module (lean-tax year), not imported by LeanTax
printf '%s\n' $mods | xargs -P "${CHECK_JOBS:-3}" -I{} bash -c 'lc_one {}' | sort > "$OUT/leanchecker.txt"
grep -q '^FAIL' "$OUT/leanchecker.txt" && ok=0
t3=$(date +%s)

bad=$(grep -h "depends on axioms" "$OUT/statement.txt" "$OUT/witnesses.txt" | grep -v "\[propext, Classical.choice, Quot.sound\]")
[ -n "$bad" ] && ok=0
{
  echo "build: $((t1-t0)) s; statement + witnesses: $((t2-t1)) s; leanchecker: $((t3-t2)) s"
  echo "axioms lines: $(grep -ch 'depends on axioms' "$OUT/statement.txt" "$OUT/witnesses.txt" | paste -sd+ | bc)," \
       "non-standard: $(printf '%s' "$bad" | grep -c . || true)"
  echo "scan hits: $(grep -c . "$OUT/scan.txt" || true)"
  echo "leanchecker: $(grep -c '^ok' "$OUT/leanchecker.txt") ok, $(grep -c '^FAIL' "$OUT/leanchecker.txt") failed"
  [ $ok = 1 ] && echo "PROOF INTEGRITY: PASS" || echo "PROOF INTEGRITY: FAIL"
} | tee "$OUT/summary.txt"
[ $ok = 1 ]
