#!/usr/bin/env bash
# Check one scenario's optimality proof with --trust=0 (see lean/lakefile.toml). About 3 GB of memory per part:
# the 12 parts are built in two batches of 6.
#   scripts/prove_one.sh StayCa|Free1Move|HighGainShock|MultiMoveCol
set -euo pipefail
N=${1:?usage: prove_one.sh StayCa|Free1Move|HighGainShock|MultiMoveCol}
M=Proofs.$N
[ -f "$HOME/.elan/env" ] && source "$HOME/.elan/env"
cd "$(dirname "$0")/../lean"
t0=$(date +%s)
lake build "$M.Tb" "$M.Attained" "$M.Witness"
lake build $(for i in 0 1 2 3 4 5; do echo "$M.Part$i"; done)
lake build $(for i in 6 7 8 9 10 11; do echo "$M.Part$i"; done)
lake build "$M.Main"          # prints: '$M.optimal' depends on axioms: [propext, Classical.choice, Quot.sound]
echo "checked $M in $(( $(date +%s) - t0 )) s"
