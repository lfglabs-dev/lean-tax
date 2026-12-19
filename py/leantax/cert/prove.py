"""Certificate tree for a known optimum ("prove mode").

The untrusted search (`leantax.search`) gives a plan P*; its exact terminal wealth W* = TW(P*) is the bound to
prove. A node of the tree is a list of facts (state-set membership per year, side of a threshold per nonlinear
node). It becomes a leaf when
  * a year has no possible state (`empty`) or more moves are forced than allowed (`moves`), or
  * its LP relaxation (`leaf.LeafLP.rows`) is infeasible (exact Farkas certificate, c = 0), or
  * its LP relaxation is bounded by W* (exact dual certificate, c = 1).
Otherwise it splits. Candidates are the nonlinear nodes the LP point gets wrong and the state sets that are not
single states; the split is chosen by strong branching (the candidate whose two children exceed W* the least).

HiGHS (floating point) only guides; every leaf certificate is exact and checked here with the same conditions
as `LeanTax.Cert.checkLP`.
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
from leantax.dsl import Case, rat, rat_str, plan_to_json  # noqa: E402
from leantax.cert.leaf import LeafLP, state_offset, ALL  # noqa: E402
from leantax.cert.solve import exact_dual, verify, leaf_json  # noqa: E402

INF = highspy.kHighsInf
BIG = 1e8
OPT = highspy.HighsModelStatus.kOptimal
INFEAS = highspy.HighsModelStatus.kInfeasible


def build_highs(rows, obj, bounded=True, presolve=True):
    cols = {}
    for terms, _, _ in rows.values():
        for k, _ in terms:
            cols.setdefault(k, len(cols))
    cols.setdefault(obj, len(cols))
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    if not presolve:
        h.setOptionValue("presolve", "off")
    h.setOptionValue("primal_feasibility_tolerance", 1e-9)
    h.setOptionValue("dual_feasibility_tolerance", 1e-9)
    n = len(cols)
    h.addVars(n, np.full(n, -BIG if bounded else -INF), np.full(n, BIG if bounded else INF))
    cost = np.zeros(n)
    cost[cols[obj]] = -1.0
    h.changeColsCost(n, np.arange(n, dtype=np.int32), cost)
    ids = list(rows)
    lo, hi, starts, idx, val = [], [], [], [], []
    for rid in ids:
        terms, rhs, eq = rows[rid]
        acc = {}
        for k, a in terms:
            acc[cols[k]] = acc.get(cols[k], 0.0) + float(a)
        starts.append(len(idx))
        idx.extend(acc)
        val.extend(acc.values())
        lo.append(float(rhs) if eq else -INF)
        hi.append(float(rhs))
    h.addRows(len(ids), np.array(lo), np.array(hi), len(idx), np.array(starts, dtype=np.int32),
              np.array(idx, dtype=np.int32), np.array(val))
    h.run()
    return h, ids, cols


def exact_bound(rows, obj, W):
    """Exact dual certificate (c = 1) with bound ≤ W, or None."""
    h, ids, _ = build_highs(rows, obj, bounded=False)
    if h.getModelStatus() != OPT:
        return None
    y = np.array(h.getSolution().row_dual)
    tries = [[ids[i] for i in range(len(ids)) if abs(y[i]) > 1e-10]]
    basis = h.getBasis()
    tries.append([ids[i] for i in range(len(ids)) if basis.row_status[i] != highspy.HighsBasisStatus.kBasic])
    for sup in tries:
        mu = exact_dual(rows, obj, sup)
        if mu is None:
            continue
        try:
            b = verify(rows, obj, mu)
        except ValueError:
            continue
        if b <= W:
            return mu
    return None


def exact_farkas(rows, obj):
    """Exact infeasibility certificate (c = 0): Σ μ a = 0, Σ μ rhs < 0, μ ≥ 0 on ≤ rows."""
    h, ids, _ = build_highs(rows, obj, bounded=False, presolve=False)
    if h.getModelStatus() != INFEAS:
        return None
    _, has, ray = h.getDualRay()
    if not has:
        return None
    ray = np.array(ray)
    sup = [ids[i] for i in range(len(ids)) if abs(ray[i]) > 1e-10]
    if not sup:
        return None
    PSEUDO = -1      # normalise Σ μ rhs = -1 through an extra column
    aug = {rid: (list(rows[rid][0]) + [(PSEUDO, rows[rid][1])], rows[rid][1], rows[rid][2]) for rid in sup}
    mu = exact_dual(aug, PSEUDO, sup, c=Q(-1))
    if mu is None:
        return None
    try:
        b = verify(rows, obj, mu, c=Q(0))
    except ValueError:
        return None
    return mu if b < 0 else None


class Prover:
    def __init__(self, case: Case, W: Q, log=print, max_nodes=100000, strong=8):
        self.case = case
        self.W = W
        self.Wf = float(W)
        self.T = len(case.years)
        self.home_bit = 1 << case.states.index(case.home)
        self.nodes = 0
        self.lps = 0
        self.leaves = {"lp": 0, "infeasible": 0, "empty": 0, "moves": 0}
        self.states_needed = set()
        self.log = log
        self.max_nodes = max_nodes
        self.strong = strong
        self.cache = {}
        self.t0 = time.time()
        self.max_depth = 0

    def bit(self, s):
        return 1 << self.case.states.index(s)

    def states_in(self, mask):
        return [s for s in self.case.states if mask >> self.case.states.index(s) & 1]

    # ------------------------------------------------------------------ LPs
    def solve(self, facts):
        """Guide LP of a node: ('empty'|'moves'|'split-home', None) or (status, value, x, leaf)."""
        key = frozenset(facts)
        if key in self.cache:
            return self.cache[key]
        leaf = LeafLP(self.case, facts)
        if leaf.empty:
            r = ("empty", None, None, leaf)
        elif leaf.too_many_moves:
            r = ("moves", None, None, leaf)
        elif leaf.working is None:
            r = ("home", None, None, leaf)
        else:
            rows, obj = leaf.rows()
            h, ids, cols = build_highs(rows, obj, bounded=True)
            self.lps += 1
            st = h.getModelStatus()
            if st == INFEAS:
                r = ("infeasible", None, None, leaf)
            elif st == OPT:
                xs = np.array(h.getSolution().col_value)
                r = ("optimal", -h.getInfo().objective_function_value, {k: xs[i] for k, i in cols.items()}, leaf)
            else:
                raise RuntimeError(f"guide LP status {st}")
        self.cache[key] = r
        return r

    def excess(self, facts):
        st, val, _, _ = self.solve(facts)
        if st == "optimal":
            return max(0.0, val - self.Wf)
        if st == "home":
            return float("inf")
        return 0.0

    # ------------------------------------------------------------------ candidates
    def violations(self, leaf, x):
        out = []
        prog, _ = self.case.households[leaf.working]
        regs = {(q[1], q[2]) for q, _ in leaf.facts if q[0] == "reg"}

        def scan(sp, ops, off):
            for i, op in enumerate(ops):
                if op[0] not in ("relu", "step", "gate") or (sp, i) in regs:
                    continue
                xk = x.get(off + op[1], 0.0)
                vi = x.get(off + i, 0.0)
                if op[0] == "relu":
                    true = max(0.0, xk - float(op[2]))
                else:
                    b, strict = float(op[2]), op[3]
                    on = xk > b if strict else xk >= b
                    true = (1.0 if op[0] == "step" else x.get(off + op[4], 0.0)) if on else 0.0
                gap = abs(vi - true)
                if op[0] == "gate":
                    gap = max(gap, 1e-3)
                if gap > 1e-6:
                    out.append((gap, ("reg", sp, i)))

        scan(0, prog.ops, 0)
        for t in range(self.T):
            s = leaf.only[t]
            if s is not None:
                scan(t + 1, self.case.years[t]["states"][s]["program"].ops, state_offset(t))
        out.sort(key=lambda z: -z[0])
        return [q for _, q in out]

    def state_splits(self, leaf):
        out = []
        for t in range(self.T):
            cands = self.states_in(leaf.masks[t])
            if len(cands) <= 1:
                continue
            y = self.case.years[t]
            cands.sort(key=lambda s: (y["states"][s]["col"], s))
            notax = [s for s in cands if not y["states"][s]["has_income_tax"]]
            if notax and len(notax) < len(cands):
                out.append(("mem", t, sum(self.bit(s) for s in notax)))
            half = cands[:len(cands) // 2]
            out.append(("mem", t, sum(self.bit(s) for s in half)))
        return out

    # ------------------------------------------------------------------ the tree
    def node(self, facts, depth=0):
        self.nodes += 1
        self.max_depth = max(self.max_depth, depth)
        if self.nodes > self.max_nodes:
            raise RuntimeError("node limit")
        if self.nodes % 100 == 0:
            self.log(f"  nodes {self.nodes} lps {self.lps} leaves {self.leaves} t={time.time() - self.t0:.0f}s "
                     f"depth {depth}/{self.max_depth}")
        st, val, x, leaf = self.solve(facts)
        self.cache.pop(frozenset(facts), None)
        if st == "empty":
            self.leaves["empty"] += 1
            return {"leaf": "empty"}
        if st == "moves":
            self.leaves["moves"] += 1
            return {"leaf": "moves"}
        if st == "home":
            t = next(t for t in range(self.T) if leaf.masks[t] & self.home_bit and leaf.masks[t] != self.home_bit)
            return self.split(facts, ("mem", t, self.home_bit), depth)
        rows, obj = leaf.rows()
        if st == "infeasible":
            mu = exact_farkas(rows, obj)
            if mu is None:
                raise RuntimeError(f"infeasible node without exact Farkas certificate (depth {depth})")
            self.leaves["infeasible"] += 1
            self.note_states(leaf, mu)
            return leaf_json(mu, c=Q(0))
        if val <= self.Wf + 1e-6 * max(1.0, abs(self.Wf)):
            mu = exact_bound(rows, obj, self.W)
            if mu is not None:
                self.leaves["lp"] += 1
                self.note_states(leaf, mu)
                return leaf_json(mu)
            self.log(f"  warning: LP {val:.6f} ≤ W but no exact certificate at depth {depth}; splitting")
        cands = self.violations(leaf, x)[: self.strong] + self.state_splits(leaf)
        if not cands:
            raise RuntimeError(f"LP {val:.4f} > W {self.Wf:.4f} at a node with nothing left to split: "
                               f"W is not the optimum of this relaxation")
        q = self.choose(facts, cands)
        return self.split(facts, q, depth)

    def choose(self, facts, cands):
        best, best_score = None, None
        for q in cands:
            ey = self.excess([(q, True)] + facts)
            en = self.excess([(q, False)] + facts)
            score = (max(ey, en), ey + en)
            if best_score is None or score < best_score:
                best, best_score = q, score
            if score[0] == 0.0:
                break
        keep = {frozenset([(best, side)] + facts) for side in (True, False)}
        self.cache = {k: v for k, v in self.cache.items() if k in keep}
        return best

    def split(self, facts, q, depth):
        yes = self.node([(q, True)] + facts, depth + 1)
        no = self.node([(q, False)] + facts, depth + 1)
        return {"split": list(q), "yes": yes, "no": no}

    def note_states(self, leaf, mu):
        for rid in mu:
            if rid[0] in ("state", "tax") and mu[rid] != 0:
                self.states_needed.add((rid[1], leaf.only[rid[1]]))


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("export")
    ap.add_argument("plan", help="the plan to prove optimal (JSON; spending/stateTaxPaid may be omitted)")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--max-nodes", type=int, default=100000)
    ap.add_argument("--strong", type=int, default=8)
    a = ap.parse_args()
    case = Case.load(a.export)
    plan = case.complete(json.loads(Path(a.plan).read_text()))
    res = case.evaluate(plan)
    if not res["legal"]:
        raise SystemExit(f"plan is not legal: {res['why']}")
    W = res["terminal_wealth"]
    print(f"W = {float(W):.2f}", flush=True)
    p = Prover(case, W, log=lambda m: print(m, flush=True), max_nodes=a.max_nodes, strong=a.strong)
    tree = p.node([])
    out = {"W": rat_str(W), "W_usd": f"{float(W):.2f}",
           "states_needed": [[t, s] for t, s in sorted(p.states_needed)],
           "plan": plan_to_json(plan),
           "stats": {"nodes": p.nodes, "lps": p.lps, "leaves": p.leaves, "max_depth": p.max_depth,
                     "seconds": round(time.time() - p.t0, 1)},
           "tree": tree}
    Path(a.out).write_text(json.dumps(out))
    print(json.dumps({"W_usd": out["W_usd"], **out["stats"]}))


if __name__ == "__main__":
    main()
