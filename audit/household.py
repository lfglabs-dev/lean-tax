"""Regression probes for the six-year case, independent of any optimizer output."""
import json
import subprocess
import sys
import tempfile
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py"))
from leantax.compile_case import compile_case, load, social_security


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print("PASS", message)


def main():
    case = compile_case(ROOT / "scenarios/free_1_move/scenario.json")
    years = case["years"]
    check(F(years[2]["ssNoWages"]) == F("13440.90") and F(years[2]["ss"]) == 0,
          "2028 Jill receives $0 on $85,000 wages and $13,440.90 without wages")
    check(F(years[3]["ss"]) == F("15073.32"), "2029 benefits resume")
    hh = load(ROOT / "inputs/household.json")
    limits = load(ROOT / "inputs/law/2026/federal.json")["retirement_earnings_test"]
    for wages, deduction in [(24480, 0), (24482, 1)]:
        hh["by_year"]["wages"]["jill"][2] = wages
        paid = social_security(hh, 2028, 2, F(".028"), limits, False)
        check(paid == F("13440.90") - deduction, f"unindexed earnings test at {wages}, withholding {deduction}")
    expected = [(218,274,342,410,750), (224,282,352,422,750), (230,290,362,434,771),
                (236,298,372,446,792), (244,306,382,458,F("814.5")), (250,314,392,470,837)]
    for y, row in zip(years, expected, strict=True):
        check(y["med"]["thresholds"] == [[str(int(v * 1000)), i == 4] for i, v in enumerate(row)],
              f'{y["year"]} IRMAA thresholds in thousands {row}')
    # Keep the first three years with ample wages. Identical total withdrawal,
    # balances and premiums make the owner's age the only binding difference.
    case["years"] = years[:3]
    with tempfile.TemporaryDirectory() as tmp:
        cp, pp = Path(tmp) / "case.json", Path(tmp) / "plan.json"
        cp.write_text(json.dumps(case))
        for owner in ("Jack", "Jill"):
            pp.write_text(json.dumps({"years": [{"state": "CA"}, {"state": "CA"},
                                                {"state": "CA", "whsa" + owner: "1"}]}))
            r = json.loads(subprocess.check_output([ROOT / "lean/.lake/build/bin/lean-tax", "eval", cp, pp]))
            check(r["legal"] == (owner == "Jack") and len(r["failed_requirements"]) == int(owner == "Jill"),
                  f'2028 $1 Medicare withdrawal from {owner} HSA, legal={r["legal"]}')


if __name__ == "__main__":
    main()
