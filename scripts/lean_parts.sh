# shellcheck shell=bash
# Sourced by scripts/prove_one.sh and audit/proof_integrity.sh. Run from lean/.
#
#   build_proof <Name>      build Proofs.<Name> (a certificate's pieces, then Main) with `lake build`
#
# One Lean part needs 2 to 5 GB of memory, so the parts are built LEAN_JOBS at a time. Default: one part per 5 GB of total
# memory, between 1 and 6 (3 on 16 GB, 6 on 32 GB).
# `lake build` runs the targets of one call in parallel; the next batch starts when the previous one ends.
# Returns non-zero on the first failure and never calls `exit`, so it is safe under `set -e` and `set +e`.

default_jobs() {
  local gb
  gb=$(awk '/^MemTotal/ {print int($2 / 1048576)}' /proc/meminfo 2>/dev/null)
  [ -n "$gb" ] || gb=$(( $(sysctl -n hw.memsize 2>/dev/null || echo 17179869184) / 1073741824 ))   # macOS
  local j=$(( gb / 5 ))
  echo $(( j < 1 ? 1 : j > 6 ? 6 : j ))
}

lean_build_batches() {   # lean_build_batches <jobs> <target>...
  local jobs=$1 i; shift
  local all=("$@")
  for ((i = 0; i < ${#all[@]}; i += jobs)); do
    lake build "${all[@]:i:jobs}" || return 1
  done
}

build_proof() {
  local name=$1 jobs=${LEAN_JOBS:-$(default_jobs)} m t f
  case $jobs in ''|*[!0-9]*|0) echo "LEAN_JOBS must be a positive integer, not '$jobs'" >&2; return 2 ;; esac
  m=Proofs.$name
  # the JSON files are the ones these Lean files were written for (else lake would reuse a build of the old ones)
  (cd "Proofs/$name" && { cat Data.lean Witness.lean 2>/dev/null || true; } | sed -n 's/^-- sha256 //p' | sha256sum -c --quiet) ||
    { echo "an input of lean/Proofs/$name changed: run py/leantax/publish.py or py/leantax/cert/lean_files.py" >&2; return 1; }
  local first=() parts=() files=()
  for t in Tb Attained Witness; do [ -f "Proofs/$name/$t.lean" ] && first+=("$m.$t"); done
  files=("Proofs/$name"/Part*.lean)
  while IFS= read -r f; do parts+=("$m.$(basename "$f" .lean)"); done < <(printf '%s\n' "${files[@]}" | sort -V)
  [ -f "${files[0]}" ] || parts=()
  [ ${#parts[@]} -gt 0 ] || { echo "no Part files in lean/Proofs/$name" >&2; return 1; }
  lean_build_batches "$jobs" "${first[@]}" || return 1
  lean_build_batches "$jobs" "${parts[@]}" || return 1
  lake build "$m.Main"      # prints: '$m.optimal' depends on axioms: [propext, Classical.choice, Quot.sound]
}
