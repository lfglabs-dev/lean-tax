"""Branch and bound that finds the optimum AND writes the certificate tree `LeanTax.Cert.checkTree` re-checks.

Every node is a list of facts (state-set membership per year, side of a threshold per nonlinear node). A node
becomes a leaf when
  * a year has no possible state (`empty`), or more moves are forced than allowed (`moves`), or
  * its LP relaxation (rows of `leaf.LeafLP`) has an exact dual bound ≤ the incumbent (`lp`, c = 1), or is
    infeasible with an exact Farkas certificate (`lp`, c = 0).
Otherwise it splits: first on "home state or not" per year (fixes wage patterns and the move structure), then on
the nonlinear node whose LP value is furthest from its true value, or on a state set (by cost of living) when the
LP point is not realizable by any single state.

Floating point (HiGHS) only guides; every leaf certificate is exact and verified here before it is written, and
the incumbent is evaluated exactly with `leantax.dsl`.
"""
from __future__ import annotations

import json
import sys
import time
from fractions import Fraction as Q
from pathlib import Path

import highspy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from leantax.dsl import Case, plan_to_json, rat_str, VAR_ORDER  # noqa: E402
from leantax.cert.leaf import LeafLP, op_test, state_offset  # noqa: E402
from leantax.cert.solve import exact_dual, verify, leaf_json  # noqa: E402

INF = highspy.kHighsInf
BIG = 1e8


def build_highs(rows, obj, cols, bounded, presolve=True):
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    if not presolve:
        h.setOptionValue("presolve", "off")
    h.setOptionValue("primal_feasibility_tolerance", 1e-9)
    h.setOptionValue("dual_feasibility_tolerance", 1e-9)
    n = len(cols)
    lo = np.full(n, -BIG if bounded else -INF)
    hi = np.full(n, BIG if bounded else INF)
    h.addVars(n, lo, hi)
    cost = np.zeros(n)
    cost[cols[obj]] = -1.0
    h.changeColsCost(n, np.arange(n, dtype=np.int32), cost)
    ids = list(rows)
    for rid in ids:
        terms, rhs, eq = rows[rid]
        acc = {}
        for k, a in terms:
            acc[cols[k]] = acc.get(cols[k], 0.0) + float(a)
        idx = np.array(list(acc), dtype=np.int32)
        val = np.array([acc[i] for i in acc])
        h.addRow(float(rhs) if eq else -INF, float(rhs), len(idx), idx, val)
    h.run()
    return h, ids


def farkas(rows, obj, cols, h, ids):
    """Exact infeasibility certificate: Σ μ a = 0, Σ μ rhs < 0 (μ ≥ 0 on ≤ rows)."""
    _, has, ray = h.getDualRay()
    if not has:
        return None
    ray = np.array(ray)
    sup = [ids[i] for i in range(len(ids)) if abs(ray[i]) > 1e-10]
    if not sup:
        return None
    # normalize Σ μ rhs = -1: add it as an extra equation on a pseudo-variable
    eq_rows = {rid: rows[rid] for rid in sup}
    PSEUDO = -1
    aug = {rid: (list(t) + [(PSEUDO, rhs)], rhs, eq) for rid, (t, rhs, eq) in eq_rows.items()}
    mu = exact_dual(aug, PSEUDO, sup, c=Q(-1))
    if mu is None:
        return None
    # exact_dual solved Σ μ a = 0 on real variables and Σ μ rhs = -1
    try:
        b = verify(rows, obj, mu, c=Q(0))
    except ValueError:
        return None
    return mu if b < 0 else None


class BnB:
    def __init__(self, case: Case, log=print, max_nodes=200000):
        self.case = case
        self.T = len(case.years)
        self.home_bit = 1 << case.states.index(case.home)
        self.best = None
        self.best_plan = None
        self.nodes = 0
        self.leaves = {"lp": 0, "infeasible": 0, "empty": 0, "moves": 0}
        self.states_needed = set()
        self.log = log
        self.max_nodes = max_nodes
        self.t0 = time.time()

    # ---------------------------------------------------------------- helpers
    def bit(self, s):
        return 1 << self.case.states.index(s)

    def states_in(self, mask):
        return [s for s in self.case.states if mask >> self.case.states.index(s) & 1]

    def programs(self, leaf):
        prog, hs = self.case.households[leaf.working]
        return prog, hs

    def violations(self, leaf, x):
        """Nonlinear nodes without a region whose LP value differs from the true value at the LP point."""
        out = []
        prog, hs = self.programs(leaf)
        regs = {(q[1], q[2]) for q, _ in leaf.facts if q[0] == "reg"}

        def scan(sp, ops, off):
            for i, op in enumerate(ops):
                if op[0] not in ("relu", "step", "gate") or (sp, i) in regs:
                    continue
                k = op[1]
                xk = x.get(off + k, 0.0)
                vi = x.get(off + i, 0.0)
                if op[0] == "relu":
                    true = max(0.0, xk - float(op[2]))
                elif op[0] == "step":
                    b, strict = float(op[2]), op[3]
                    true = 1.0 if (xk > b if strict else xk >= b) else 0.0
                else:
                    b, strict = float(op[2]), op[3]
                    true = x.get(off + op[4], 0.0) if (xk > b if strict else xk >= b) else 0.0
                gap = abs(vi - true)
                if op[0] == "gate" and (sp, i) not in regs:
                    gap = max(gap, 1e-3)   # gates have no rows without a region: always split
                if gap > 1e-6:
                    out.append((gap, sp, i, op))

        scan(0, prog.ops, 0)
        for t in range(self.T):
            s = leaf.only[t]
            if s is not None:
                sp = self.case.years[t]["states"][s]["program"]
                scan(t + 1, sp.ops, state_offset(t))
        # upstream first: fixing an early node often makes later ones consistent
        out.sort(key=lambda z: (z[1] != 0, z[1], z[2]))
        return out

    def side_at(self, op, x, off):
        k = op[1]
        xk = x.get(off + k, 0.0)
        if op[0] == "relu":
            return xk >= float(op[2])
        b, strict = float(op[2]), op[3]
        return xk > b if strict else xk >= b

    def realize(self, leaf, x):
        """Turn an LP point into a real plan (choosing concrete states), evaluated exactly. Returns (plan, TW)."""
        prog, hs = self.programs(leaf)
        nvars = prog.nvars
        amounts = [Q(0)] * nvars
        for i, op in enumerate(prog.ops):
            if op[0] == "var":
                amounts[op[1]] = x[i] if isinstance(x[i], Q) else Q(x[i]).limit_denominator(10 ** 9)
        # choose states: singleton, or the cheapest-COL state without income tax, staying put when possible
        path = []
        prev = self.case.home
        for t in range(self.T):
            cands = self.states_in(leaf.masks[t])
            if prev in cands and len(cands) > 1:
                ordered = [prev] + [s for s in cands if s != prev]
            else:
                ordered = cands
            y = self.case.years[t]
            ordered.sort(key=lambda s: (y["states"][s]["col"], y["states"][s]["has_income_tax"], s != prev))
            path.append(ordered[0])
            prev = ordered[0]
        years = []
        pos = 0
        for t in range(self.T):
            d = {"state": path[t]}
            for k in VAR_ORDER:
                d[k] = amounts[pos]
                pos += 1
            nl = self.case.lot_count(t)
            d["sell"] = amounts[pos:pos + nl]
            pos += nl
            del d["spending"], d["stateTaxPaid"]   # minimum legal values
            years.append(d)
        plan = self.case.complete({"years": years})
        res = self.case.evaluate(plan)
        return plan, (res["terminal_wealth"] if res["legal"] else None), res

    # ---------------------------------------------------------------- the search
    def node(self, facts, depth=0):
        self.nodes += 1
        if self.nodes > self.max_nodes:
            raise RuntimeError("node limit")
        if self.nodes % 200 == 0:
            self.log(f"  nodes {self.nodes} leaves {self.leaves} best {float(self.best or 0):.2f} "
                     f"t={time.time() - self.t0:.0f}s depth {depth}")
        leaf = LeafLP(self.case, facts)
        if leaf.empty:
            self.leaves["empty"] += 1
            return {"leaf": "empty"}
        if leaf.too_many_moves:
            self.leaves["moves"] += 1
            return {"leaf": "moves"}
        # 1. home or not, year by year
        for t in range(self.T):
            m = leaf.masks[t]
            if m & self.home_bit and m != self.home_bit:
                return self.split(facts, ("mem", t, self.home_bit), depth, prefer=None)
        rows, obj = leaf.rows()
        cols = {}
        for terms, _, _ in rows.values():
            for k, _ in terms:
                cols.setdefault(k, len(cols))
        cols.setdefault(obj, len(cols))
        h, ids = build_highs(rows, obj, cols, bounded=True)
        st = h.getModelStatus()
        if st == highspy.HighsModelStatus.kInfeasible:
            hu, idsu = build_highs(rows, obj, cols, bounded=False, presolve=False)
            mu = farkas(rows, obj, cols, hu, idsu)
            if mu is None:
                raise RuntimeError(f"infeasible leaf without exact Farkas certificate at depth {depth}")
            self.leaves["infeasible"] += 1
            self.note_states(leaf, mu)
            return leaf_json(mu, c=Q(0))
        if st != highspy.HighsModelStatus.kOptimal:
            raise RuntimeError(f"guide LP status {st}")
        val = -h.getInfo().objective_function_value
        xs = np.array(h.getSolution().col_value)
        x = {k: xs[i] for k, i in cols.items()}
        # primal heuristic: the LP's amounts as a real plan
        if self.best is None or val > float(self.best) + 1e-6:
            try:
                plan, tw, _ = self.realize(leaf, x)
            except Exception:
                tw = None
            if tw is not None and (self.best is None or tw > self.best):
                self.best, self.best_plan = tw, plan
                self.log(f"  incumbent {float(tw):.2f} (heuristic) depth {depth} LP {val:.2f} "
                         f"path {[y['state'] for y in plan['years']]}")
        if self.best is not None and val <= float(self.best) - 1e-4:
            cert = self.try_cert(rows, obj, cols, self.best)
            if cert is not None:
                self.leaves["lp"] += 1
                self.note_states(leaf, cert)
                return leaf_json(cert)
        viol = self.violations(leaf, x)
        if not viol:
            plan, tw, res = self.realize(leaf, x)
            if tw is not None and (self.best is None or tw > self.best):
                self.best, self.best_plan = tw, plan
                self.log(f"  incumbent {float(tw):.2f} at depth {depth} (LP {val:.2f}) "
                         f"path {[y['state'] for y in plan['years']]}")
            if self.best is not None:
                cert = self.try_cert(rows, obj, cols, self.best)
                if cert is not None:
                    self.leaves["lp"] += 1
                    self.note_states(leaf, cert)
                    return leaf_json(cert)
            # the LP point is consistent but not realizable at its value: split a state set
            q = self.state_split(leaf, x)
            if q is None:
                self.debug = (leaf, x, plan, res)
                raise RuntimeError(f"stuck: consistent leaf with bound {val:.4f} > best "
                                   f"{float(self.best or 0):.4f}; why={res['why'][:3] if res else None}")
            return self.split(facts, q, depth, prefer=None)
        gap, sp, i, op = viol[0]
        off = 0 if sp == 0 else state_offset(sp - 1)
        return self.split(facts, ("reg", sp, i), depth, prefer=self.side_at(op, x, off))

    def state_split(self, leaf, x):
        for t in range(self.T):
            cands = self.states_in(leaf.masks[t])
            if len(cands) <= 1:
                continue
            y = self.case.years[t]
            cands.sort(key=lambda s: (y["states"][s]["col"], s))
            half = cands[:len(cands) // 2]
            mask = sum(self.bit(s) for s in half)
            return ("mem", t, mask)
        return None

    def split(self, facts, q, depth, prefer):
        first, second = (True, False) if prefer in (None, True) else (False, True)
        kids = {}
        for side in (first, second):
            kids[side] = self.node([(q, side)] + facts, depth + 1)
        return {"split": list(q), "yes": kids[True], "no": kids[False]}

    def try_cert(self, rows, obj, cols, W):
        hu, idsu = build_highs(rows, obj, cols, bounded=False)
        if hu.getModelStatus() != highspy.HighsModelStatus.kOptimal:
            return None
        y = np.array(hu.getSolution().row_dual)
        sup = [idsu[i] for i in range(len(idsu)) if abs(y[i]) > 1e-10]
        mu = exact_dual(rows, obj, sup)
        if mu is None:
            basis = hu.getBasis()
            sup = [idsu[i] for i in range(len(idsu)) if basis.row_status[i] != highspy.HighsBasisStatus.kBasic]
            mu = exact_dual(rows, obj, sup)
        if mu is None:
            return None
        try:
            b = verify(rows, obj, mu)
        except ValueError:
            return None
        return mu if b <= W else None

    def note_states(self, leaf, mu):
        for rid in mu:
            if rid[0] in ("state", "tax") and mu[rid] != 0:
                self.states_needed.add((rid[1], leaf.only[rid[1]]))


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("export")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--max-nodes", type=int, default=200000)
    a = ap.parse_args()
    case = Case.load(a.export)
    b = BnB(case, max_nodes=a.max_nodes)
    tree = b.node([])
    W = b.best
    out = {"W": rat_str(W), "W_usd": f"{float(W):.2f}",
           "states_needed": [[t, s] for t, s in sorted(b.states_needed)],
           "plan": plan_to_json(b.best_plan), "stats": {"nodes": b.nodes, "leaves": b.leaves,
                                                       "seconds": round(time.time() - b.t0, 1)},
           "tree": tree}
    Path(a.out).write_text(json.dumps(out))
    print(json.dumps({"W_usd": out["W_usd"], **out["stats"]}))


if __name__ == "__main__":
    main()
