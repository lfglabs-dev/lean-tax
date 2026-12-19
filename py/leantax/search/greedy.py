"""Two baselines, solved year by year on prefix models of the same programs (no lookahead past the year):

(a) rule of thumb: stay home, or move once (at the earliest year that does not forfeit wages) to the state with
    the lowest state tax on the stay-home plan's incomes (plus cost of living when COL is on); move only if the
    estimated savings beat the move cost. Each year, cover the cash need from taxable lots (FIFO), then IRAs
    (Jack, then Jill), then Roths; no conversions, no HSA withdrawals; spend the floor, pay the tax owed.
(b) myopic: each year pick the state and the withdrawals that minimize that year's taxes and other cash costs
    (federal + NIIT + state tax + COL-adjusted spending + move cost, net of the wages kept) while covering the
    cash need (deposit >= 0), with no regard for later years; ties broken toward smaller withdrawals.

Each year is a small MILP (HiGHS) on the program prefix with earlier years fixed, then re-solved exactly with
integers fixed (SoPlex), so the plan is exact rationals; `lean-tax eval` checks the final plans.

    python3 -m leantax.search.greedy <case.export.json> --out .work/search/<scenario> [--soplex PATH]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from fractions import Fraction as Q
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from leantax.dsl import Case, VAR_ORDER  # noqa: E402
from leantax.search.analysis import state_reduction  # noqa: E402
from leantax.search.milp import Problem, plan_json, solve_highs, soplex_exact, values_from  # noqa: E402

WD = {"conv": 0, "wiraJack": 1, "wiraJill": 2, "wrothJack": 3, "wrothJill": 4, "whsaJack": 5, "whsaJill": 6,
      "spending": 7, "stateTaxPaid": 8}


class YearSolver:
    def __init__(self, case, soplex, work, threads=None, log=print):
        self.case, self.soplex, self.work, self.threads, self.log = case, soplex, Path(work), threads, log
        self.work.mkdir(parents=True, exist_ok=True)
        self.cache = {}

    def problem(self, pattern, allowed_override=None, key=None):
        import highspy
        k = (tuple(pattern), key)
        if k not in self.cache:
            states = sorted({s for a in (allowed_override or []) for s in a}) or self.case.states
            pb = Problem(self.case, pattern, states if allowed_override else self.kept(), lambda *a: None)
            if allowed_override:
                pb.allowed = [list(a) for a in allowed_override]
            pb.derive_bounds(highspy, obbt_rounds=1)
            self.cache[k] = pb
        return self.cache[k]

    def kept(self):
        if not hasattr(self, "_kept"):
            self._kept = state_reduction(self.case)[0]
        return self._kept

    def solve(self, pb, t, fixed_amounts, fixed_path, objective, tag, var_fix=None):
        """Solve year t with years < t fixed. objective(pb, built) -> (obj dict col->Q, sense)."""
        b = pb.build(upto_year=t)
        m = b["model"]
        nc = b["node_col"]
        for j, v in fixed_amounts.items():
            c = nc[pb.var_node[j]]
            m.lb[c] = m.ub[c] = Q(v)
        for (j, v) in (var_fix or {}).items():
            c = nc[pb.var_node[j]]
            m.lb[c] = m.ub[c] = Q(v)
        for u, s in enumerate(fixed_path):
            for s2 in pb.allowed[u]:
                c = b["x"][u, s2]
                m.lb[c] = m.ub[c] = Q(1 if s2 == s else 0)
        m.obj, m.sense = objective(pb, b)
        lp = self.work / f"{tag}.lp"
        m.write_float_lp(lp)
        hr = solve_highs(lp, self.threads, None, self.work / f"{tag}.highs.log")
        if "values" not in hr or hr["status"] != "Optimal":
            self.log(f"  {tag}: HiGHS {hr['status']}")
            return None
        vals = values_from(hr, m)
        fix = pb.int_fix(vals, b)
        lpm, mp = pb.polish_model(fix, b)
        st, xv = soplex_exact(lpm, self.soplex, self.work, tag)
        bad = lpm.check(xv)
        if bad or not st["status"] or "optimal" not in st["status"]:
            self.log(f"  {tag}: exact polish failed: {st['status']} {bad[:3]}")
            return None
        full = [xv[mp[j]] if mp[j] >= 0 else fix.get(j, Q(0)) for j in range(m.ncols)]
        for j, v in fix.items():
            full[j] = v
        plan = pb.plan_from(full, b)
        return {"plan": plan, "objective": lpm.objective(xv), "state": plan["years"][t]["state"]}


def amounts_of_year(pb, plan, t):
    y = plan["years"][t]
    out = {pb.j0[t] + i: y[k] for i, k in enumerate(VAR_ORDER)}
    for k, v in enumerate(y["sell"]):
        out[pb.j0[t] + 9 + k] = v
    return out


def year_cols(pb, b, t):
    nc = b["node_col"]
    j0 = pb.j0[t]
    col = lambda j: nc[pb.var_node[j]]
    d = {k: col(j0 + i) for k, i in WD.items()}
    d["sell"] = [col(j0 + 9 + k) for k in range(pb.case.lots0 + t)]
    return d


def label_node(pb, name):
    for nm, k in pb.prog.labels:
        if nm == name:
            return k
    raise KeyError(name)


# ---------------------------------------------------------------------------------------------- (a)

def rule_objective(t):
    def f(pb, b):
        c = year_cols(pb, b, t)
        obj = {}
        for k, col in enumerate(c["sell"]):
            obj[col] = Q(1) + Q(k, 100)
        obj[c["wiraJack"]] = Q(10)
        obj[c["wiraJill"]] = Q(101, 10)
        obj[c["wrothJack"]] = Q(100)
        obj[c["wrothJill"]] = Q(1001, 10)
        obj[c["spending"]] = Q(1, 1000)
        obj[c["stateTaxPaid"]] = Q(1, 1000)
        return obj, "min"
    return f


def run_rule(ys: YearSolver, path, tagp):
    case = ys.case
    pat = case.working(path)
    allowed = [[s] for s in path]
    pb = ys.problem(pat, allowed, key=("rule", tuple(path)))
    fixed, plan = {}, None
    for t in range(len(case.years)):
        no = {pb.j0[t] + WD[k]: 0 for k in ("conv", "whsaJack", "whsaJill")}
        r = ys.solve(pb, t, fixed, path[:t], rule_objective(t), f"{tagp}_y{t}", var_fix=no)
        if r is None:
            return None
        plan = r["plan"]
        fixed.update(amounts_of_year(pb, plan, t))
    return plan


def rule_of_thumb(ys: YearSolver):
    case = ys.case
    T = len(case.years)
    home = case.home
    stay = [home] * T
    info = {"stay_path": stay}
    plan_stay = run_rule(ys, stay, "rule_stay")
    if plan_stay is None:
        raise SystemExit("rule of thumb: stay-home plan infeasible")
    if case.max_moves == 0:
        info["decision"] = "max_moves = 0: stay"
        return plan_stay, info
    # earliest year whose wages are not tied to home (moving earlier forfeits wages)
    tm = next((t for t, y in enumerate(case.years) if not y["wages_tied"]), None)
    full = case.complete(plan_stay)
    ev = case.evaluate(full)
    vals = prog_vals = ev["values"]
    hs = case.households[case.working(stay)][1]
    cost = {}
    for s in case.states:
        c = Q(0)
        for t in range(tm, T):
            ins = [prog_vals[k] for k in hs[t]["inputs"]]
            c += case.liability(t, s, ins)
            y = case.years[t]
            c += y["spending"] * y["states"][s]["col"]
        cost[s] = c
    best = min(case.states, key=lambda s: (cost[s], s))
    savings = cost[home] - cost[best]
    mc = case.years[tm]["move_cost"]
    info.update(move_year=case.years[tm]["year"], lowest_cost_state=best, est_savings=float(savings),
                move_cost=float(mc), ranking=[(s, float(cost[s])) for s in sorted(case.states, key=lambda s: cost[s])[:8]])
    if best == home or savings <= mc:
        info["decision"] = "stay (estimated savings do not beat the move cost)"
        return plan_stay, info
    path = [home] * tm + [best] * (T - tm)
    plan_move = run_rule(ys, path, "rule_move")
    if plan_move is None:
        info["decision"] = "move plan infeasible; stay"
        return plan_stay, info
    info["decision"] = f"move to {best} in {case.years[tm]['year']}"
    info["stay_plan_tw"] = str(ev["terminal_wealth"])
    return plan_move, info


# ---------------------------------------------------------------------------------------------- (b)

def myopic_objective(t, year):
    def f(pb, b):
        c = year_cols(pb, b, t)
        dep = b["node_col"][label_node(pb, f"{year}.deposit")]
        obj = {dep: Q(1)}
        src = [c[k] for k in ("wiraJack", "wiraJill", "wrothJack", "wrothJill", "whsaJack", "whsaJill")] + c["sell"]
        pen = Q(1, 10 ** 6)
        for col in src:
            obj[col] = obj.get(col, Q(0)) - 1 - pen
        obj[c["conv"]] = obj.get(c["conv"], Q(0)) - pen
        return obj, "max"
    return f


def myopic(ys: YearSolver):
    case = ys.case
    T = len(case.years)
    home = case.home
    fixed, path, plan = {}, [], None
    pats_all = list(case.households.keys())
    log = []
    for t in range(T):
        y = case.years[t]
        best = None
        cands = [True, False] if y["wages_tied"] else [True]
        for w in cands:
            prefix = tuple(case.working(path)) + (w,)
            pat = next((p for p in pats_all if p[:t + 1] == prefix), None)
            if pat is None:
                continue
            pb = ys.problem(pat)
            if not pb.feasible:
                continue
            # keep earlier years' states allowed in this pattern's model
            if any(path[u] not in pb.allowed[u] for u in range(t)):
                continue
            r = ys.solve(pb, t, fixed, path, myopic_objective(t, y["year"]), f"myopic_y{t}_{int(w)}")
            if r is not None and (best is None or r["objective"] > best[0]["objective"]):
                best = (r, pb)
        if best is None:
            raise SystemExit(f"myopic: no feasible choice in {y['year']}")
        r, pb = best
        plan = r["plan"]
        path.append(r["state"])
        fixed.update(amounts_of_year(pb, plan, t))
        log.append({"year": y["year"], "state": r["state"], "objective_usd": float(r["objective"])})
    return plan, {"years": log, "path": path}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("export")
    ap.add_argument("--out", required=True)
    ap.add_argument("--soplex", default=os.path.expanduser("~/opt/soplex/bin/soplex"))
    ap.add_argument("--threads", type=int, default=None)
    ap.add_argument("--only", choices=["rule", "myopic"], default=None)
    a = ap.parse_args(argv)
    case = Case.load(a.export)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    ys = YearSolver(case, a.soplex, out / "work" / "greedy", a.threads)
    for name, fn in (("rule", rule_of_thumb), ("myopic", myopic)):
        if a.only and a.only != name:
            continue
        t0 = time.time()
        plan, info = fn(ys)
        full = case.complete(plan)
        ev = case.evaluate(full)
        info.update(python_legal=ev["legal"], python_why=ev["why"],
                    python_terminal_wealth=str(ev["terminal_wealth"]),
                    python_terminal_wealth_usd=float(ev["terminal_wealth"]), wall_s=time.time() - t0,
                    path=[y["state"] for y in plan["years"]])
        (out / f"greedy_{name}.json").write_text(json.dumps(plan_json(plan), indent=1) + "\n")
        (out / f"greedy_{name}.info.json").write_text(json.dumps(info, indent=1, default=str) + "\n")
        print(f"{case.name} greedy {name}: legal={ev['legal']} TW={float(ev['terminal_wealth']):.2f} "
              f"path={info['path']} ({time.time() - t0:.1f}s)")


if __name__ == "__main__":
    main()
