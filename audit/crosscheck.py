"""Compare the Python evaluator with `lean-tax eval` on random plans (exact rational equality)."""
import json
import random
import subprocess
import sys
import tempfile
from fractions import Fraction as Q
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py"))
from leantax.dsl import Case, plan_to_json, rat  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "lean/.lake/build/bin/lean-tax"


def random_plan(case: Case, rng: random.Random) -> dict:
    path, prev, moves = [], case.home, 0
    for t in range(len(case.years)):
        s = prev
        if moves < case.max_moves and rng.random() < 0.3:
            s = rng.choice(case.states)
        moves += s != prev
        path.append(s)
        prev = s
    years = []
    for t, s in enumerate(path):
        r = lambda hi: Q(rng.randint(0, hi * 100), 100) if rng.random() < 0.6 else Q(0)
        y = {"state": s, "conv": r(100000), "wiraJack": r(60000), "wiraJill": r(40000), "wrothJack": r(10000),
             "wrothJill": r(10000), "whsaJack": r(3000), "whsaJill": r(3000),
             "sell": [r(30000) for _ in range(case.lot_count(t))]}
        if rng.random() < 0.2:
            y["spending"] = Q(rng.randint(90000, 160000))
        if rng.random() < 0.2:
            y["stateTaxPaid"] = Q(rng.randint(0, 20000))
        years.append(y)
    return {"years": years}


def main():
    case_path, export_path, n = sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 20
    case = Case.load(export_path)
    rng = random.Random(7)
    bad = 0
    legal_count = 0
    with tempfile.TemporaryDirectory() as td:
        for i in range(n):
            pin = random_plan(case, rng)
            p = Path(td) / "plan.json"
            p.write_text(json.dumps(plan_to_json(pin)))
            out = json.loads(subprocess.run([str(BIN), "eval", case_path, str(p)], capture_output=True, text=True,
                                            check=True).stdout)
            res = case.evaluate(case.complete(pin))
            ok = out["legal"] == res["legal"] and rat(out["terminal_wealth"]) == res["terminal_wealth"]
            legal_count += res["legal"]
            if not ok:
                bad += 1
                print("MISMATCH", i, out["legal"], res["legal"], out["terminal_wealth_usd"],
                      float(res["terminal_wealth"]), res["why"][:3])
    print(f"{n - bad}/{n} plans agree exactly ({legal_count} legal)")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
