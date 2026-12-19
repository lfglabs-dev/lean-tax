"""Solve a leaf LP with HiGHS (floating point), then recover an exact rational dual certificate.

The certificate is a vector μ over row ids with `Σ μ_r a_r = c · e_obj` (exactly), `μ_r ≥ 0` on `≤` rows; then
`x_obj ≤ Σ μ_r rhs_r` for every point satisfying the rows (c = 1), or the rows are infeasible (c = 0,
`Σ μ_r rhs_r < 0`). Only the certificate matters for soundness; HiGHS just tells us which rows to use.
"""
from __future__ import annotations

from fractions import Fraction as Q

import highspy
import numpy as np

INF = highspy.kHighsInf


def _highs(rows, obj, cols):
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    h.setOptionValue("primal_feasibility_tolerance", 1e-9)
    h.setOptionValue("dual_feasibility_tolerance", 1e-9)
    n = len(cols)
    cost = np.zeros(n)
    cost[cols[obj]] = -1.0          # maximize x_obj
    h.addVars(n, np.full(n, -INF), np.full(n, INF))
    h.changeColsCost(n, np.arange(n, dtype=np.int32), cost)
    ids = list(rows)
    for rid in ids:
        terms, rhs, eq = rows[rid]
        acc = {}
        for k, a in terms:
            acc[cols[k]] = acc.get(cols[k], 0.0) + float(a)
        idx = np.array(list(acc), dtype=np.int32)
        val = np.array([acc[i] for i in acc])
        lo = float(rhs) if eq else -INF
        h.addRow(lo, float(rhs), len(idx), idx, val)
    h.run()
    return h, ids


def exact_dual(rows, obj, support, c=Q(1)):
    """Solve Σ_{r ∈ support} μ_r a_r = c·e_obj exactly by sparse elimination. Returns {rid: μ} or None."""
    return exact_dual_target(rows, {obj: c}, support)


def exact_dual_target(rows, target, support):
    """Solve Σ_{r ∈ support} μ_r a_r = target (a sparse vector {var: coef}) exactly. Returns {rid: μ} or None."""
    # equations: one per variable; unknowns: rows in support
    eqs = {}
    for rid in support:
        for k, a in rows[rid][0]:
            e = eqs.setdefault(k, {})
            e[rid] = e.get(rid, Q(0)) + a
    if any(k not in eqs for k, v in target.items() if v != 0):
        return None
    rhs = {k: target.get(k, Q(0)) for k in eqs}
    for k in list(eqs):
        eqs[k] = {r: a for r, a in eqs[k].items() if a != 0}
    occ = {}
    for k, e in eqs.items():
        for r in e:
            occ.setdefault(r, set()).add(k)
    solved = []          # (rid, eq dict without rid, rhs, pivot coef)
    live = set(eqs)
    while live:
        k = min(live, key=lambda x: len(eqs[x]))
        e = eqs[k]
        live.discard(k)
        if not e:
            if rhs[k] != 0:
                return None
            continue
        r = min(e, key=lambda u: len(occ[u]))
        p = e[r]
        # substitute μ_r = (rhs_k - Σ_{u≠r} e[u] μ_u) / p into the other live equations containing r
        for k2 in list(occ[r]):
            if k2 == k or k2 not in live:
                continue
            e2 = eqs[k2]
            f = e2.pop(r) / p
            for u, a in e.items():
                if u == r:
                    continue
                v = e2.get(u, Q(0)) - f * a
                if v == 0:
                    if u in e2:
                        del e2[u]
                        occ[u].discard(k2)
                else:
                    if u not in e2:
                        occ[u].add(k2)
                    e2[u] = v
            rhs[k2] -= f * rhs[k]
        for u in e:
            occ[u].discard(k)
        solved.append((r, {u: a for u, a in e.items() if u != r}, rhs[k], p))
        for u in e:
            if u != r:
                pass
        # r no longer appears in live equations
        occ[r] = set()
    mu = {}
    for r, rest, b, p in reversed(solved):
        mu[r] = (b - sum((a * mu.get(u, Q(0)) for u, a in rest.items()), Q(0))) / p
    return mu


def verify(rows, obj, mu, c=Q(1)):
    """Exact check of a candidate certificate (same conditions as the Lean checker). Returns the bound."""
    return verify_target(rows, {obj: c}, mu)


def verify_target(rows, target, mu):
    """Exact check that Σ μ_r a_r = target with μ_r ≥ 0 on `≤` rows. Returns Σ μ_r rhs_r."""
    acc = {}
    for rid, m in mu.items():
        if m == 0:
            continue
        terms, rhs, eq = rows[rid]
        if not eq and m < 0:
            raise ValueError(f"negative multiplier on {rid}")
        for k, a in terms:
            acc[k] = acc.get(k, Q(0)) + m * a
    for k in set(acc) | set(target):
        if acc.get(k, Q(0)) != target.get(k, Q(0)):
            raise ValueError(f"combination has {acc.get(k, Q(0))} at {k}, want {target.get(k, Q(0))}")
    return sum((m * rows[rid][1] for rid, m in mu.items()), Q(0))


def solve_leaf(rows, obj):
    """Returns dict(status=..., value=float, bound=Q, mu={rid: Q}, c=Q, x=float primal or None)."""
    cols = {}
    for terms, _, _ in rows.values():
        for k, _ in terms:
            cols.setdefault(k, len(cols))
    cols.setdefault(obj, len(cols))
    h, ids = _highs(rows, obj, cols)
    st = h.getModelStatus()
    sol = h.getSolution()
    if st == highspy.HighsModelStatus.kOptimal:
        y = np.array(sol.row_dual)
        sup = [ids[i] for i in range(len(ids)) if abs(y[i]) > 1e-10]
        mu = exact_dual(rows, obj, sup)
        if mu is None:
            basis = h.getBasis()
            sup = [ids[i] for i in range(len(ids)) if basis.row_status[i] != highspy.HighsBasisStatus.kBasic]
            mu = exact_dual(rows, obj, sup)
        if mu is None:
            return {"status": "optimal", "value": -h.getInfo().objective_function_value, "mu": None}
        bound = verify(rows, obj, mu)
        x = np.array(sol.col_value)
        return {"status": "optimal", "value": -h.getInfo().objective_function_value, "bound": bound, "mu": mu,
                "c": Q(1), "x": {k: x[i] for k, i in cols.items()}}
    if st == highspy.HighsModelStatus.kInfeasible:
        return {"status": "infeasible", "mu": None}   # Farkas certificate: TODO via auxiliary LP
    return {"status": str(st), "mu": None}


def leaf_json(mu, c=Q(1), nlems=0):
    """Certificate leaf in the JSON format read by `cert_tree%`. Lemma rows are keyed ("lem", j) with j the
    creation number; in the Lean checker the lemmas in scope are listed newest first, so ("lem", j) is at
    position nlems - 1 - j."""
    from leantax.dsl import rat_str
    house, states, cons, floors, taxes, lems = [], {}, [], [], [], []
    for rid, m in mu.items():
        if m == 0:
            continue
        if rid[0] == "house":
            house.append([rid[1], [rid[2], rat_str(m)]])
        elif rid[0] == "state":
            states.setdefault(rid[1], []).append([rid[2], [rid[3], rat_str(m)]])
        elif rid[0] == "cons":
            cons.append([rid[1], rat_str(m)])
        elif rid[0] == "floor":
            floors.append([rid[1], rat_str(m)])
        elif rid[0] == "tax":
            taxes.append([rid[1], rat_str(m)])
        elif rid[0] == "lem":
            assert 0 <= rid[1] < nlems
            lems.append([nlems - 1 - rid[1], rat_str(m)])
    house.sort(key=lambda e: (e[0], e[1][0]))
    st = [[t, sorted(v, key=lambda e: (e[0], e[1][0]))] for t, v in sorted(states.items())]
    return {"leaf": "lp", "c": rat_str(c), "house": house, "states": st, "cons": sorted(cons),
            "floors": sorted(floors), "taxes": sorted(taxes), "lems": sorted(lems)}
