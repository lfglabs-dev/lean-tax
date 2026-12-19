#!/usr/bin/env bash
# Kernel-check one generated certificate on the VM, parts in batches of 6 (about 3 GB each):
#   vm_lean_build.sh <Name>     (lean/Proofs/<Name>/) -> ~/cache/lean_<Name>.log, ends with the axioms line
set -uo pipefail
N=$1; M=Proofs.$N
source ~/.elan/env
cd ~/lean-tax/lean
log=~/cache/lean_$N.log
{
  t0=$(date +%s)
  lake build "$M.Tb" "$M.Attained" "$M.Witness" &&
  lake build $(for i in 0 1 2 3 4 5; do echo "$M.Part$i"; done) &&
  lake build $(for i in 6 7 8 9 10 11; do echo "$M.Part$i"; done) &&
  lake build "$M.Main" && echo "LEAN BUILD OK $N $(( $(date +%s) - t0 )) s" || echo "LEAN BUILD FAILED $N"
} > "$log" 2>&1
