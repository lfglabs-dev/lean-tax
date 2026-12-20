#!/usr/bin/env bash
# Every check behind docs/AUDIT.md, in one command.
#
#   bash audit/run_audit.sh              # all sections (the proof section takes hours: docs/VERIFY.md)
#   bash audit/run_audit.sh --no-proof   # reuse evidence/proof/ from an earlier run (its file hashes are re-checked)
#
# 1. Statutory fidelity (about 1 minute plus two mutant builds): audit/fidelity.sh -> evidence/fidelity/
# 2. Inputs: audit/check_inputs.py recompiles every scenario from inputs/ and re-evaluates its plan and baselines.
# 3. Winning plans: audit/plans.sh --recorded compares every plan year with the stored oracle outputs -> evidence/plans/
# 4. Proof integrity: audit/proof_integrity.sh -> evidence/proof/ (build, Statement, witnesses, scan, leanchecker).
# 5. Non-triviality: audit/owl/translate.py and audit/nontrivial.py -> evidence/owl/, evidence/baselines/
# The verdicts are written to evidence/summary.txt; the exit status is 1 if any line says FAIL.
set -euo pipefail
cd "$(dirname "$0")/.."
PROOF=1
[ "${1:-}" = "--no-proof" ] && PROOF=0
status=()
echo "Audit incomplete. See the latest command output." > evidence/summary.txt
mkdir -p evidence/fidelity evidence/proof evidence/baselines evidence/owl

echo "== 1. statutory fidelity"
if bash audit/fidelity.sh > evidence/fidelity/run.log 2>&1; then status+=("fidelity: PASS (mutants caught)"); else status+=("fidelity: FAIL (see evidence/fidelity/run.log)"); fi
tail -n 5 evidence/fidelity/run.log

echo "== 2. inputs"
if python3 -I audit/check_inputs.py; then status+=("inputs: PASS (case, plan and baselines match inputs/)"); else status+=("inputs: FAIL"); fi

echo "== 3. winning plans against the recorded oracle outputs"
if bash audit/plans.sh --recorded > evidence/plans/run.log 2>&1; then status+=("winning plans: PASS (every year within \$1 of both calculators, or explained)"); else status+=("winning plans: FAIL (see evidence/plans/run.log)"); fi
tail -n 3 evidence/plans/run.log

echo "== 4. proof integrity"
if [ $PROOF = 1 ]; then bash audit/proof_integrity.sh > evidence/proof/run.log 2>&1 || true; fi
if grep -Fxq "PROOF INTEGRITY: PASS" evidence/proof/summary.txt 2>/dev/null &&
   sha256sum --quiet --strict --check evidence/proof/inputs.sha256 &&
   [ "$(grep -c 'depends on axioms' evidence/proof/statement.txt)" -eq 4 ] &&
   [ "$(grep -c 'depends on axioms' evidence/proof/witnesses.txt)" -eq 8 ]; then
  status+=("proof integrity: PASS")
else
  status+=("proof integrity: FAIL (stale or missing evidence in evidence/proof/)")
fi
cat evidence/proof/summary.txt 2>/dev/null || true

echo "== 5. non-triviality"
python3 -I audit/owl/translate.py > evidence/owl/translate.log
python3 -I audit/nontrivial.py > /dev/null
status+=("non-triviality: written (evidence/baselines/nontrivial.md)")

echo "== summary"
printf '%s\n' "${status[@]}" | tee evidence/summary.txt
if grep -q 'FAIL' evidence/summary.txt; then exit 1; fi
