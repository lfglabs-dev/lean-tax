"""Sanity checks of the search's static analysis against concrete legal plans.

For every plan file given (optimal plan, greedy plans), evaluate it exactly and check that every household node
value lies inside the bounds that `milp.Problem.derive_bounds` derives for that plan's working pattern (bounds are
claimed valid for *all* legal plans, so a legal plan outside them would mean an invalid big-M), and that every
state-tax block of the plan's state lies inside its interval bounds.

    python3 -m leantax.search.validate <case.export.json> <plan.json>... [--out bounds_check.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from fractions import Fraction as Q
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from leantax.dsl import Case  # noqa: E402
from leantax.search.analysis import state_reduction  # noqa: E402
from leantax.search.milp import Problem  # noqa: E402


def main(argv=None):
    import highspy
    ap = argparse.ArgumentParser()
    ap.add_argument("export")
    ap.add_argument("plans", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    case = Case.load(a.export)
    kept, _ = state_reduction(case)
    cache = {}
    report = []
    for pf in a.plans:
        plan = case.complete(json.loads(Path(pf).read_text()))
        ev = case.evaluate(plan)
        path = [y["state"] for y in plan["years"]]
        pat = case.working(path)
        if pat not in cache:
            pb = Problem(case, pat, sorted(set(kept) | set(path)), lambda *x: None)
            pb.derive_bounds(highspy)
            cache[pat] = pb
        pb = cache[pat]
        vals = ev["values"]
        out = []
        for i, v in enumerate(vals):
            lo, hi = pb.Lq[i], pb.Uq[i]
            if (lo is not None and v < lo) or (hi is not None and v > hi):
                out.append({"node": i, "value": float(v), "lo": None if lo is None else float(lo),
                            "hi": None if hi is None else float(hi)})
        hs = case.households[pat][1]
        sout = []
        for t, s in enumerate(path):
            p, _, slo, shi = pb.state_block_info(t, s)
            sv = p.eval([vals[k] for k in hs[t]["inputs"]])
            for i, v in enumerate(sv):
                if v < Q(slo[i]) - Q(1, 10 ** 6) or v > Q(shi[i]) + Q(1, 10 ** 6):
                    sout.append({"year": t, "state": s, "node": i, "value": float(v), "lo": slo[i], "hi": shi[i]})
        r = {"plan": pf, "legal": ev["legal"], "pattern": list(pat), "household_out_of_bounds": out,
             "state_block_out_of_bounds": sout}
        report.append(r)
        print(f"{pf}: legal={ev['legal']} household nodes outside derived bounds: {len(out)}; "
              f"state-block nodes outside: {len(sout)}")
    if a.out:
        Path(a.out).write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
