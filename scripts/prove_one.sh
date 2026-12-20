#!/usr/bin/env bash
# Check one scenario's optimality proof with --trust=0 (see lean/lakefile.toml).
#   scripts/prove_one.sh StayCa|Free1Move|HighGainShock|MultiMoveCol|Job<id>
# Each Lean part needs 2 to 5 GB: LEAN_JOBS parts are built at a time (default: what memory allows, up to 6; see docs/VERIFY.md).
set -euo pipefail
N=${1:?usage: prove_one.sh StayCa|Free1Move|HighGainShock|MultiMoveCol}
HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=env.sh
. "$HERE/env.sh"
# shellcheck source=lean_parts.sh
. "$HERE/lean_parts.sh"
cd "$HERE/../lean"
t0=$(date +%s)
build_proof "$N"
echo "checked Proofs.$N in $(( $(date +%s) - t0 )) s"
