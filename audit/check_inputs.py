"""Refuse to report a proof for stale household data or a different plan.

For each scenario: recompile scenarios/<name>/scenario.json with inputs/ and demand that it equals case.json (the file
the Lean proof reads); demand that the certificate's plan is plan.json; and re-evaluate the plan and the two greedy
baselines with `lean-tax eval`, which must be legal, reproduce the saved evaluation, and (for the plan) equal W.
"""
import gzip
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py"))
from leantax.compile_case import compile_case, load


def check(name):
    d = ROOT / "scenarios" / name
    data = d / "case.json"
    if compile_case(d / "scenario.json") != load(data):
        return "compiled input differs from proof input"
    proof = json.load(gzip.open(d / "certificate.json.gz"))
    if proof["plan"] != load(d / "plan.json"):
        return "the certificate's plan is not plan.json"
    for kind, plan, saved in (("plan", d / "plan.json", d / "search/eval.json"),
                              ("greedy_rule", d / "baselines/greedy_rule.json", d / "baselines/greedy_rule.eval.json"),
                              ("greedy_myopic", d / "baselines/greedy_myopic.json", d / "baselines/greedy_myopic.eval.json")):
        result = json.loads(subprocess.check_output([ROOT / "lean/.lake/build/bin/lean-tax", "eval", data, plan]))
        if not result["legal"] or result["terminal_wealth"] != load(saved)["terminal_wealth"]:
            return f"stale or illegal {kind}"
        if kind == "plan" and result["terminal_wealth"] != proof["W"]:
            return "certificate wealth mismatch"
    return None


failed = False
for name in ("stay_ca", "free_1_move", "high_gain_shock", "multi_move_col"):
    why = check(name)
    failed |= why is not None
    print(f"{name}: {'FAILED: ' + why if why else 'current inputs, plan and both witnesses match'}")
sys.exit(failed)
