#!/usr/bin/env bash
# Plan-year audit: every household-year of the winning plans against Tax-Calculator and PolicyEngine-US.
#   bash audit/plans.sh                 build the cases from scenarios/, run both oracles, compare
#   bash audit/plans.sh --recorded      compare the stored oracle outputs only (no oracle run)
#   LEAN_TAX=<path> bash audit/plans.sh the model binary (default lean/.lake/build/bin/lean-tax)
#   TC_PY=<python> PE_PY=<python>       the oracle interpreters (default ~/venvs/{taxcalc,pe}/bin/python)
# Writes evidence/plans/{cases,taxcalc,taxcalc_unpinned,pe,pe_unpinned,ours}.jsonl, comparison.csv, summary.md.
# Exit code 1 when a pinned difference above $1 has no documented explanation.
# Without local oracle environments: `python3 -I audit/check_plans.py --build-only`, copy the repository to the
# machine that has them, `bash oracles/run_plans.sh evidence/plans/cases.jsonl evidence/plans`, copy the four
# oracle outputs back, then `bash audit/plans.sh --recorded`.
set -euo pipefail
cd "$(dirname "$0")/.."
exec python3 -I audit/check_plans.py "$@"
