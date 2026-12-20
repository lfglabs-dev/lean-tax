#!/usr/bin/env python3
"""Grade bench/answers/*.json with the Lean evaluator against the proved optima, and write bench/results.json.

    make model && python3 bench/grade.py

Everything is compared as exact fractions. The times come from bench/times.json. Standard library only.
"""
import json
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "bench"
LEAN = ROOT / "lean/.lake/build/bin/lean-tax"


def usd(x: Fraction) -> str:
    return f"{round(float(x), 6) + 0.0:.6f}"          # + 0.0 turns -0.0 into 0.0


def grade(scenario: str, agent: str) -> dict:
    answer = json.loads((BENCH / f"answers/{agent}-{scenario}.json").read_text())
    with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
        json.dump(answer["plan"], f)
        f.flush()
        out = subprocess.run([LEAN, "eval", ROOT / f"scenarios/{scenario}/case.json", f.name],
                             capture_output=True, text=True, check=True).stdout
    e = json.loads(out)
    wealth = Fraction(e["terminal_wealth"])
    best = Fraction(json.loads((ROOT / f"scenarios/{scenario}/result.json").read_text())["W"])
    claimed = Fraction(str(answer["claimed_terminal_wealth_usd"]))
    assert not (e["legal"] and wealth > best), "a legal plan beats the proved optimum"
    return {"scenario": scenario, "agent": agent, "legal": e["legal"], "wealth_usd": usd(wealth),
            "gap_usd": usd(best - wealth), "claimed_minus_real_usd": usd(claimed - wealth),
            "exactly_optimal": e["legal"] and wealth == best, "states": [y["state"] for y in answer["plan"]["years"]],
            **json.loads((BENCH / "times.json").read_text())[f"{agent}-{scenario}"],
            "failed_requirements": e["failed_requirements"]}


if __name__ == "__main__":
    rows = [grade(s, a) for s in ("free_1_move", "multi_move_col") for a in "AB"]
    (BENCH / "results.json").write_text(json.dumps(rows, indent=1) + "\n")
    for r in rows:
        print(r)
