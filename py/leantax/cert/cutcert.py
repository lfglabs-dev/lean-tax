"""Certificate builder with proved lemmas (bounds, triangle rows, lift-and-project cuts).

The tree `LeanTax.Cert.checkTree` checks is built as:

    structural splits (which states each year: home or not, ...)      -- fix the household program
      └─ lemma chain                                                  -- one context per structural leaf
           bounds      x_k ≤ U, -x_k ≤ -L         proof: one exact LP certificate
           triangles   (U-L)·v - (U-b)·x ≤ -(U-b)·L   proof: split on the relu's side, two LP certificates
           L&P cuts    α·x ≤ β                    proof: split on a relu/step side, two LP certificates
           └─ final leaf: terminal wealth ≤ W*    (or a small branch-and-bound tree if the cuts do not close it)

HiGHS (floating point) only proposes; every certificate is exact and verified with the conditions of
`LeanTax.Cert.goalOk`. Lemma rows enter later LPs as rows ("lem", j), j = creation number.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from fractions import Fraction as Q
from pathlib import Path

import highspy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from leantax.dsl import Case, rat_str, plan_to_json  # noqa: E402
from leantax.cert.leaf import LeafLP, state_offset, op_test  # noqa: E402
from leantax.cert.solve import exact_dual_target, verify_target, leaf_json  # noqa: E402

INF = highspy.kHighsInf
OPT = highspy.HighsModelStatus.kOptimal
INFEAS = highspy.HighsModelStatus.kInfeasible
DYADIC = 2 ** 30


class LP:
    """A float LP over a rows dict: maximize target·x."""

    def __init__(self, rows, target, force_exact=False):
        """force_exact: skip HiGHS and solve exactly with SoPlex (used when HiGHS's answer could not be certified)."""
        self.rows = rows
        cols = {}
        for terms, _, _ in rows.values():
            for k, _ in terms:
                cols.setdefault(k, len(cols))
        for k in target:
            cols.setdefault(k, len(cols))
        self.cols = cols
        n = len(cols)
        self.ids = list(rows)
        h = highspy.Highs()
        h.setOptionValue("output_flag", False)
        h.setOptionValue("threads", 1)      # HiGHS threads do not survive the fork of a subtree process
        h.setOptionValue("time_limit", float(os.environ.get("LP_TIME_LIMIT", "60")))
        h.setOptionValue("primal_feasibility_tolerance", 1e-9)
        h.setOptionValue("dual_feasibility_tolerance", 1e-9)
        h.addVars(n, np.full(n, -INF), np.full(n, INF))
        cost = np.zeros(n)
        for k, a in target.items():
            cost[cols[k]] = -float(a)
        h.changeColsCost(n, np.arange(n, dtype=np.int32), cost)
        lo, hi, starts, idx, val = [], [], [], [], []
        for rid in self.ids:
            terms, rhs, eq = rows[rid]
            acc = {}
            for k, a in terms:
                acc[cols[k]] = acc.get(cols[k], 0.0) + float(a)
            starts.append(len(idx))
            idx.extend(acc)
            val.extend(acc.values())
            lo.append(float(rhs) if eq else -INF)
            hi.append(float(rhs))
        h.addRows(len(self.ids), np.array(lo), np.array(hi), len(idx), np.array(starts, dtype=np.int32),
                  np.array(idx, dtype=np.int32), np.array(val))
        self.h = h
        if not force_exact:
            h.run()
            st = h.getModelStatus()
        else:
            st = None
        if st is not None and st not in (OPT, INFEAS):
            h.clearSolver()
            h.setOptionValue("presolve", "off")
            h.run()
            st = h.getModelStatus()
        if st == INFEAS:       # presolve sometimes declares infeasibility wrongly: confirm without it
            h.clearSolver()
            h.setOptionValue("presolve", "off")
            h.run()
            st = h.getModelStatus()
        if st is not None and st not in (OPT, INFEAS):    # numerical trouble: interior point + crossover, primal simplex
            for opts in ({"solver": "ipm", "run_crossover": "on", "presolve": "on"},
                         {"solver": "simplex", "simplex_strategy": 4, "presolve": "off",
                          "simplex_scale_strategy": 0}):
                h.clearSolver()
                for k, v in opts.items():
                    h.setOptionValue(k, v)
                h.run()
                st = h.getModelStatus()
                if st in (OPT, INFEAS):
                    break
        self.soplex = False
        if st not in (OPT, INFEAS):    # HiGHS gave up: exact rational solve (SoPlex) for status, value and x
            sst, _, sx = soplex_solve(rows, target, primal=True)
            if sst == "optimal" and sx is not None:
                st, self.soplex = OPT, True
                self.value = float(sum(a * sx.get(k, Q(0)) for k, a in target.items()))
                self.x = {k: float(sx.get(k, Q(0))) for k in cols}
            elif sst == "infeasible":
                st, self.soplex = INFEAS, True
        self.status = st
        if self.soplex:
            return
        if st == OPT:
            self.value = -h.getInfo().objective_function_value
            xs = np.array(h.getSolution().col_value)
            self.x = {k: xs[i] for k, i in cols.items()}

    def supports(self):
        if self.soplex:          # no HiGHS basis: exact_max goes straight to SoPlex's exact dual
            return []
        y = np.array(self.h.getSolution().row_dual)
        out = [[self.ids[i] for i in range(len(self.ids)) if abs(y[i]) > 1e-10]]
        basis = self.h.getBasis()
        out.append([self.ids[i] for i in range(len(self.ids))
                    if basis.row_status[i] != highspy.HighsBasisStatus.kBasic])
        return out

    def farkas_support(self):
        if self.soplex:
            return None
        _, has, ray = self.h.getDualRay()
        if not has:
            return None
        ray = np.array(ray)
        return [self.ids[i] for i in range(len(self.ids)) if abs(ray[i]) > 1e-10]


def absorb(rows, mu, target):
    """Make Σ μ_r a_r equal `target` exactly by cancelling the residual node by node, highest variable first.
    A row can cancel the residual at variable j when j is the row's highest variable (equality rows with any
    multiplier, `≤` rows with a multiplier ≥ 0); later variables only move residual to lower ones. Returns the
    repaired μ (bound slightly weaker) or None."""
    import heapq
    acc = {}
    for rid, m in mu.items():
        for k, a in rows[rid][0]:
            acc[k] = acc.get(k, Q(0)) + m * a
    res = {k: acc.get(k, Q(0)) - target.get(k, Q(0)) for k in set(acc) | set(target)}
    res = {k: v for k, v in res.items() if v != 0}
    by_top = {}
    for rid, (terms, rhs, eq) in rows.items():
        coef = {}
        for k, a in terms:
            coef[k] = coef.get(k, Q(0)) + a
        coef = {k: a for k, a in coef.items() if a != 0}
        if not coef:
            continue
        top = max(coef)
        by_top.setdefault(top, []).append((0 if eq else 1, len(coef), rid, coef, eq))
    for v in by_top.values():
        v.sort(key=lambda z: (z[0], z[1]))
    mu = dict(mu)
    heap = [-k for k in res]
    heapq.heapify(heap)
    while heap:
        j = -heapq.heappop(heap)
        r = res.get(j, Q(0))
        if r == 0:
            continue
        for _, _, rid, coef, eq in by_top.get(j, []):
            lam = -r / coef[j]
            if not eq and lam < 0:
                continue
            mu[rid] = mu.get(rid, Q(0)) + lam
            for k, a in coef.items():
                nv = res.get(k, Q(0)) + lam * a
                if nv == 0:
                    res.pop(k, None)
                else:
                    if k not in res:
                        heapq.heappush(heap, -k)
                    res[k] = nv
            break
        else:
            return None
    return mu


def approx_dual(lp, rows, target):
    """Float duals of an optimal LP, rounded, clipped to the right sign, then repaired exactly."""
    y = np.array(lp.h.getSolution().row_dual)
    mu = {}
    for i, rid in enumerate(lp.ids):
        m = -y[i]
        if abs(m) < 1e-12:
            continue
        if not rows[rid][2] and m < 0:
            continue
        mu[rid] = Q(round(m * 2 ** 64), 2 ** 64)
    mu = {k: v for k, v in mu.items() if v != 0}
    return absorb(rows, mu, target)


SOPLEX = os.environ.get("SOPLEX", os.path.expanduser("~/opt/soplex/bin/soplex"))


def _lcm_den(vals):
    L = 1
    for v in vals:
        L = L * v.denominator // math.gcd(L, v.denominator)
    return L


# Exact solves of degenerate LPs take from a second to minutes depending on these settings, unpredictably: the first runs
# alone for a moment, then the others join, and the first answer wins.
SOPLEX_SETTINGS = [[], ["-g1", "-p4"], ["-g1"], ["-g1", "-p4", "-r1"], ["-p3", "-s0"]]


def _soplex_race(lp, tmp, primal, timeout):
    """Run SoPlex on the file lp with each setting; (status, dual file, primal file) of the first that answers."""
    import subprocess
    t0, running, todo = time.time(), [], list(enumerate(SOPLEX_SETTINGS))
    try:
        while (todo or running) and time.time() - t0 < timeout:
            if todo and (not running or time.time() - t0 > 2):
                n, opts = todo.pop(0)
                d, p, o = (os.path.join(tmp, f"{n}.{x}") for x in ("dual", "primal", "out"))
                cmd = [SOPLEX, "--readmode=1", "--solvemode=2", "-f0", "-o0", *opts, f"-Y={d}"]
                running.append((subprocess.Popen(cmd + ([f"-X={p}"] if primal else []) + [lp], stdout=open(o, "w"),
                                                 stderr=subprocess.STDOUT), o, d, p))
                continue
            for r in [r for r in running if r[0].poll() is not None]:
                running.remove(r)
                out = open(r[1]).read()
                st = next((w for w in ("optimal", "infeasible", "unbounded") if f"[{w}]" in out), None)
                if st:
                    return st, r[2], r[3]
            time.sleep(0.01 if time.time() - t0 < 2 else 0.1)
    finally:
        for r in running:
            r[0].kill()
            r[0].wait()
    return None, None, None


def soplex_solve(rows, target, primal=False, timeout=None):
    """Exact rational solve of max target·x over rows with SoPlex (rows scaled to integer coefficients).
    Returns (status, μ, x): status "optimal" / "infeasible" / "unbounded" / None (no SoPlex, timeout, other);
    μ = optimal dual scaled back to the original rows (verified by the caller); x = exact primal if asked."""
    if not os.path.exists(SOPLEX):
        return None, None, None
    import tempfile
    ids = list(rows)
    L0 = _lcm_den(target.values())
    out = ["Maximize", " obj:"]
    out += [f" {'+' if a >= 0 else '-'} {abs(a * L0)} x{k}" for k, a in sorted(target.items())] or [" + 0 x0"]
    out.append("Subject To")
    scale = []
    cols = set(target)
    for i, rid in enumerate(ids):
        terms, rhs, eq = rows[rid]
        acc = {}
        for k, a in terms:
            acc[k] = acc.get(k, Q(0)) + a
        acc = {k: a for k, a in acc.items() if a != 0}
        cols.update(acc)
        L = _lcm_den(list(acc.values()) + [rhs])
        scale.append(L)
        out.append(f" r{i}:")
        out += [f" {'+' if a >= 0 else '-'} {abs(a * L)} x{k}" for k, a in acc.items()] or [" + 0 x0"]
        out.append(f" {'=' if eq else '<='} {rhs * L}")
    out.append("Bounds")
    out += [f" -inf <= x{k} <= +inf" for k in sorted(cols)]
    out.append("End")
    with tempfile.TemporaryDirectory() as tmp:
        lp = os.path.join(tmp, "m.lp")
        open(lp, "w").write("\n".join(out) + "\n")
        st, dual, prim = _soplex_race(lp, tmp, primal, timeout or float(os.environ.get("SOPLEX_TIMEOUT", "120")))
        if st != "optimal":
            return st, None, None
        y, x = {}, None
        if os.path.exists(dual):
            for line in open(dual):
                parts = line.split()
                if len(parts) == 2 and parts[0].startswith("r") and parts[0][1:].isdigit():
                    y[int(parts[0][1:])] = Q(parts[1])
        if primal and os.path.exists(prim):
            x = {}
            for line in open(prim):
                parts = line.split()
                if len(parts) == 2 and parts[0].startswith("x") and parts[0][1:].lstrip("-").isdigit():
                    x[int(parts[0][1:])] = Q(parts[1])
    mu = {ids[i]: v * scale[i] / L0 for i, v in y.items() if v != 0} if y else None
    return st, mu, x


SLACK = 10 ** 9                       # auxiliary column of the phase-1 LP; node indices are far below this


def phase1_rows(rows):
    """Phase-1 system: a_r·x − s ≤ b_r (equalities as two inequalities), s ≥ 0. Always feasible; the smallest s is
    0 exactly when `rows` is feasible."""
    rows2 = {}
    for rid, (terms, rhs, eq) in rows.items():
        rows2[("p", rid)] = (list(terms) + [(SLACK, Q(-1))], rhs, False)
        if eq:
            rows2[("m", rid)] = ([(k, -a) for k, a in terms] + [(SLACK, Q(-1))], -rhs, False)
    rows2[("s",)] = ([(SLACK, Q(-1))], Q(0), False)
    return rows2


def rounded_farkas(rows):
    """Farkas certificate from the float dual of the phase-1 LP: rounded, then repaired exactly (`absorb`). The repair
    weakens it a little, so this works when the system is infeasible by a margin. Verified; None if it fails."""
    lp = LP(phase1_rows(rows), {SLACK: Q(-1)})
    if lp.status != OPT or lp.soplex:
        return None
    y = np.array(lp.h.getSolution().row_dual)
    mu = {}
    for i, key in enumerate(lp.ids):
        if key[0] != "s" and y[i] < 0:
            m = Q(round(-y[i] * 2 ** 64), 2 ** 64)
            mu[key[1]] = mu.get(key[1], Q(0)) + (m if key[0] == "p" else -m)
    mu = absorb(rows, {k: v for k, v in mu.items() if v != 0}, {})
    if mu is None:
        return None
    try:
        return mu if verify_target(rows, {}, mu) < 0 else None
    except ValueError:
        return None


def soplex_farkas(rows):
    """Exact Farkas certificate for an infeasible system, from an exact dual of the phase-1 LP max −s. Returns μ
    over the original rows with Σ μ_r a_r = 0 and Σ μ_r b_r < 0 (verified), or None. The dual comes from SoPlex, else
    from HiGHS's basis solved exactly, else from SoPlex with a long time limit."""
    rows2, target = phase1_rows(rows), {SLACK: Q(-1)}

    def duals():
        st, mu2, _ = soplex_solve(rows2, target)
        if st == "optimal":
            yield mu2
        lp = LP(rows2, target)
        if lp.status == OPT:
            for sup in lp.supports():
                yield exact_dual_target(rows2, target, sup)
        if st != "optimal":
            yield soplex_solve(rows2, target, timeout=900)[1]

    for mu2 in duals():
        if not mu2:
            continue
        for sign in (1, -1):
            mu = {}
            for key, m in mu2.items():
                if key[0] == "p":
                    mu[key[1]] = mu.get(key[1], Q(0)) + sign * m
                elif key[0] == "m":
                    mu[key[1]] = mu.get(key[1], Q(0)) - sign * m
            mu = {k: v for k, v in mu.items() if v != 0}
            try:
                b = verify_target(rows, {}, mu)
            except ValueError:
                continue
            if b < 0:
                return mu
    return None


def least_violation(rows):
    """The LP point with the smallest worst violation of `rows` (an LP object with value inf). For an infeasible
    system whose Farkas certificate could not be found: the caller branches from this point instead."""
    lp = LP(phase1_rows(rows), {SLACK: Q(-1)})
    if lp.status != OPT:
        raise RuntimeError(f"phase-1 LP status {lp.status}")
    lp.value = float("inf")
    return lp


def soplex_max(rows, target):
    """Exact optimal dual of max target·x over rows (SoPlex). Returns μ (verified by the caller) or None."""
    return soplex_solve(rows, target)[1]


def exact_max(rows, target, approx_ok=False, limit=None):
    """Exact certificate for max target·x over rows. Returns ("bound", μ, b) or ("farkas", μ) or None.
    approx_ok: if the exact dual of the optimal basis fails, accept a repaired float dual (slightly weaker).
    limit: a bound ≤ limit is all the caller needs, so a repaired float dual that gives one is taken before SoPlex."""
    lp = LP(rows, target)
    if lp.status == OPT:
        for attempt in range(3):
            for sup in lp.supports():
                mu = exact_dual_target(rows, target, sup)
                if mu is None:
                    continue
                try:
                    b = verify_target(rows, target, mu)
                except ValueError:
                    continue
                if float(b) > lp.value + 1e-7 * max(1.0, abs(lp.value)):
                    continue          # a valid but non-optimal dual (underdetermined support): too weak
                return ("bound", mu, b, lp)
            # tiny negative duals: re-solve from this basis with tighter tolerances (HiGHS pivots them out)
            tol = [1e-12, 1e-14][attempt] if attempt < 2 else None
            if tol is None or lp.soplex:
                break
            lp.h.setOptionValue("dual_feasibility_tolerance", tol)
            lp.h.setOptionValue("primal_feasibility_tolerance", tol)
            lp.h.setOptionValue("presolve", "off")
            lp.h.run()
            if lp.h.getModelStatus() != OPT:
                break
            lp.value = -lp.h.getInfo().objective_function_value
        if limit is not None and not lp.soplex and lp.value < float(limit) + 1e-6 * max(1.0, abs(float(limit))):
            mu = approx_dual(lp, rows, target)
            if mu is not None:
                try:
                    b = verify_target(rows, target, mu)
                    if b <= limit:
                        return ("bound", mu, b, lp)
                except ValueError:
                    pass
        mu0 = soplex_max(rows, target)     # exact rational LP solve (SoPlex)
        for sign in ((1, -1) if mu0 is not None else ()):    # whichever dual sign convention it uses
            mu = {k: sign * v for k, v in mu0.items()}
            try:
                b = verify_target(rows, target, mu)
            except ValueError:
                continue
            return ("bound", mu, b, lp)      # SoPlex's dual is exactly optimal; the float value may be off
        if approx_ok:
            mu = approx_dual(lp, rows, target)
            if mu is not None:
                try:
                    b = verify_target(rows, target, mu)
                    return ("bound", mu, b, lp)
                except ValueError:
                    pass
        return None
    if lp.status == INFEAS:
        sup = lp.farkas_support()
        if sup:
            PSEUDO = -1
            aug = {rid: (list(rows[rid][0]) + [(PSEUDO, rows[rid][1])], rows[rid][1], rows[rid][2]) for rid in sup}
            mu = exact_dual_target(aug, {PSEUDO: Q(-1)}, sup)
            if mu is not None:
                try:
                    b = verify_target(rows, {}, mu)
                    if b < 0:
                        return ("farkas", mu, b, lp)
                except ValueError:
                    pass
        mu = rounded_farkas(rows) or soplex_farkas(rows)
        if mu is not None:
            return ("farkas", mu, verify_target(rows, {}, mu), lp)
        st2, mu0, _ = soplex_solve(rows, target)      # HiGHS was wrong: the system is feasible, bound it exactly
        for sign in ((1, -1) if st2 == "optimal" and mu0 else ()):
            mu = {k: sign * v for k, v in mu0.items()}
            try:
                return ("bound", mu, verify_target(rows, target, mu), lp)
            except ValueError:
                continue
        return None
    return None


def exact_tie(rows, target, W, approx_ok=False):
    """`exact_max`, but when its bound is above W by a hair, ask SoPlex for the exactly optimal dual: the dual of a
    float basis can be valid and still off by 1e-9, which matters in a region whose optimum is W itself."""
    res = exact_max(rows, target, approx_ok=approx_ok, limit=W)
    if res is None or res[0] != "bound" or res[2] <= W:
        return res
    st, mu0, _ = soplex_solve(rows, target, timeout=900)
    for sign in ((1, -1) if st == "optimal" and mu0 else ()):
        mu = {k: sign * v for k, v in mu0.items()}
        try:
            b = verify_target(rows, target, mu)
        except ValueError:
            continue
        if b < res[2]:
            return ("bound", mu, b, res[3])
    return res


def ceil_q(x: Q) -> Q:
    return Q(math.ceil(x))


def dyadic_up(x: Q) -> Q:
    return Q(math.ceil(x * DYADIC), DYADIC)


_WORK = None


def _cut_worker(q):
    ctx, x, n0 = _WORK
    try:
        return ctx.cut_candidate(q, x, n0)
    except Exception:  # noqa: BLE001 (a failed candidate is skipped)
        return "side_fail"


def _scut_worker(t, singles):
    ctx, x, n0 = _WORK
    try:
        return ctx.state_cut_candidate(t, x, singles, n0)
    except Exception:  # noqa: BLE001
        return "scut_side_fail"


class Context:
    """One structural leaf: facts fixing the household program (and the states known so far)."""

    def __init__(self, case: Case, facts, log=print, parent: "Context | None" = None):
        """parent: the context this one refines (more facts). Its lemmas stay in scope (they were proved for
        every plan reaching the parent, so for every plan reaching this node); new ones are local."""
        self.case = case
        self.facts = facts
        self.leaf = LeafLP(case, facts)
        assert self.leaf.working is not None
        self.prog, self.hs = case.households[self.leaf.working]
        if parent is not None:
            assert parent.leaf.working == self.leaf.working
        self.lems = list(parent.lems) if parent else []    # (terms, rhs) in scope, in creation order
        self.chain = []         # local lemmas: (terms, rhs, proof tree) in creation order
        self.log = log
        self.bounds = dict(parent.bounds) if parent else {}     # var -> [L, U] (Q or None)
        self.tri_done = set(parent.tri_done) if parent else set()   # (sp, i) with a triangle row in scope
        self.items = []         # nonlinear nodes: (sp, i, op, var of node, var of input)
        for i, op in enumerate(self.prog.ops):
            if op[0] in ("relu", "step"):
                self.items.append((0, i, op, i, op[1]))
        for t in range(len(case.years)):
            s = self.leaf.only[t]
            if s is None:
                continue
            o = state_offset(t)
            for i, op in enumerate(case.years[t]["states"][s]["program"].ops):
                if op[0] in ("relu", "step"):
                    self.items.append((t + 1, i, op, o + i, o + op[1]))
        self.stats = {"bound": 0, "tri": 0, "cut": 0, "lp": 0}
        self.items_by = {(it[0], it[1]): it for it in self.items}

    def rows(self, extra=(), upto=None):
        """Rows of this context (plus extra facts), with the lemmas created so far (or the first `upto`)."""
        leaf = LeafLP(self.case, list(extra) + list(self.facts)) if extra else self.leaf
        rows, obj = leaf.rows()
        for j, (terms, rhs) in enumerate(self.lems[:upto] if upto is not None else self.lems):
            rows[("lem", j)] = (terms, rhs, False)
        return rows, obj

    def add_lemma(self, terms, rhs, proof):
        self.lems.append((terms, rhs))
        self.chain.append((terms, rhs, proof))

    def leaf_of(self, res, nlems):
        kind, mu, b, _ = res
        return leaf_json(mu, c=Q(1) if kind == "bound" else Q(0), nlems=nlems)

    # ------------------------------------------------------------------ lemmas
    def bound_k(self, k):
        """Bound lemmas -x_k ≤ -L and x_k ≤ U (whole dollars) from the current rows."""
        if k in self.bounds:
            return self.bounds[k]
        lo_hi = [None, None]
        for sign in (1, -1):
            rows, _ = self.rows()
            res = exact_max(rows, {k: Q(sign)}, approx_ok=True)
            if res is None or res[0] != "bound":
                self.stats.setdefault("bound_fail", 0)
                self.stats["bound_fail"] += 1
                continue
            d = ceil_q(res[2])
            self.add_lemma([(k, Q(sign))], d, self.leaf_of(res, len(self.lems)))
            self.stats["bound"] += 1
            if sign == 1:
                lo_hi[1] = d
            else:
                lo_hi[0] = -d
        self.bounds[k] = lo_hi
        return lo_hi

    def bounds_and_triangles(self):
        """In program order: bound each relu's input, then add its triangle row (so later nodes stay bounded)."""
        for sp, i, op, v, k in self.items:
            if op[0] != "relu" or (sp, i) in self.tri_done:
                continue
            L, U = self.bound_k(k)
            if L is None or U is None:
                continue
            b = op[2]
            if U <= b:
                terms, rhs = [(v, Q(1))], Q(0)
            elif L >= b:
                terms, rhs = [(v, Q(1)), (k, Q(-1))], -b
            else:
                terms, rhs = [(v, U - L), (k, -(U - b))], -(U - b) * L
            proof = self.split_proof(("reg", sp, i), dict(terms), rhs)
            if proof is None:
                self.log(f"  triangle {sp}/{i}: no proof")
                continue
            self.add_lemma(terms, rhs, proof)
            self.tri_done.add((sp, i))
            self.stats["tri"] += 1
        # upper bounds of the plan amounts (lets `absorb` repair residuals on them in both directions)
        for i, op in enumerate(self.prog.ops):
            if op[0] != "var" or i in self.bounds:
                continue
            rows, _ = self.rows()
            res = exact_max(rows, {i: Q(1)}, approx_ok=True)
            if res is None or res[0] != "bound":
                self.stats["bound_fail"] = self.stats.get("bound_fail", 0) + 1
                continue
            d = ceil_q(res[2])
            self.add_lemma([(i, Q(1))], d, self.leaf_of(res, len(self.lems)))
            self.stats["bound"] += 1
            self.bounds[i] = [Q(0), d]

    def split_proof(self, q, target, rhs):
        """Proof of target·x ≤ rhs by splitting on q. Returns the tree or None."""
        kids = {}
        nl = len(self.lems)
        for side in (True, False):
            rows, _ = self.rows([(q, side)])
            res = exact_max(rows, target)
            if res is None or (res[0] == "bound" and res[2] > rhs):
                return None
            kids[side] = self.leaf_of(res, nl)
        return {"split": list(q), "yes": kids[True], "no": kids[False]}

    # ------------------------------------------------------------------ cuts
    def violated(self, x):
        out = []
        for sp, i, op, v, k in self.items:
            xk, vi, b = x.get(k, 0.0), x.get(v, 0.0), float(op[2])
            if op[0] == "relu":
                true = max(0.0, xk - b)
            else:
                true = 1.0 if (xk > b if op[3] else xk >= b) else 0.0
            if abs(vi - true) > 1e-6:
                out.append((abs(vi - true), sp, i))
        out.sort(reverse=True)
        return out

    def cut_candidate(self, q, x, n0):
        """Lift-and-project cut for node q at x (rows with the first n0 lemmas). Returns (alpha, beta, results of
        the two exact side LPs) or a failure tag."""
        c = self.cglp(q, x, upto=n0)
        if c is None:
            return "cglp_none"
        alpha, viol = c
        res, beta = {}, None
        for side in (True, False):
            rows, _ = self.rows([(q, side)], upto=n0)
            r = exact_max(rows, alpha, approx_ok=True)
            if r is None:
                return "side_fail"
            res[side] = r[:3]
            if r[0] == "bound":
                beta = r[2] if beta is None else max(beta, r[2])
        if beta is None:
            return "side_fail"
        beta = dyadic_up(beta)
        if sum(float(a) * x.get(k, 0.0) for k, a in alpha.items()) - float(beta) <= 1e-7:
            return "weak"
        return (alpha, beta, res)

    def cut_round(self, x, per_round, max_tries=None):
        """Lift-and-project cuts at x for the most violated nonlinear nodes: up to per_round cuts, trying at most
        max_tries nodes (default 3·per_round) down the violation order. Candidates are computed in parallel
        (CUT_WORKERS processes) against the rows of this round's start; lemmas are then added in order, each
        proof's lemma references re-indexed for the lemmas in scope when it is added."""
        n0 = len(self.lems)       # x satisfies these rows; cuts made in this round must not be re-separated
        cand = [("reg", sp, i) for _, sp, i in self.violated(x)[:max_tries or 3 * per_round]]
        workers = int(os.environ.get("CUT_WORKERS", "1"))
        added = 0
        for b0 in range(0, len(cand), max(per_round, workers)):
            batch = cand[b0:b0 + max(per_round, workers)]
            if workers > 1 and len(batch) > 1:
                import multiprocessing as mp
                global _WORK
                _WORK = (self, x, n0)
                deadline = time.time() + float(os.environ.get("CUT_DEADLINE", "120"))
                pool = mp.get_context("fork").Pool(min(workers, len(batch)))
                try:
                    jobs = [pool.apply_async(_cut_worker, (q,)) for q in batch]
                    outs = []
                    for j in jobs:          # a candidate still running at the deadline is dropped
                        try:
                            outs.append(j.get(timeout=max(0.1, deadline - time.time())))
                        except mp.TimeoutError:
                            outs.append("timeout")
                finally:
                    pool.terminate()
            else:
                outs = [self.cut_candidate(q, x, n0) for q in batch]
            for q, out in zip(batch, outs):
                if isinstance(out, str):
                    self.stats[out] = self.stats.get(out, 0) + 1
                    continue
                if added >= per_round:
                    break
                alpha, beta, res = out
                nl = len(self.lems)
                kids = {side: self.leaf_of(res[side] + (None,), nl) for side in (True, False)}
                self.add_lemma(sorted(alpha.items()), beta, {"split": list(q), "yes": kids[True], "no": kids[False]})
                self.stats["cut"] += 1
                added += 1
            if added >= per_round:
                break
        return added

    def cglp(self, q, xs, upto=None):
        """Lift-and-project cut separating xs for the disjunction on q (float), with dyadic coefficients."""
        return self.cglp_terms([[(q, True)], [(q, False)]], xs, upto)

    def cglp_terms(self, terms, xs, upto=None, zero=lambda k: False):
        """Disjunctive cut α·x ≤ β separating xs from the union of the term polyhedra (each term: extra facts
        on top of this context's). Columns with zero(k) get α_k = 0 (e.g. state nodes of the year the terms
        disagree on, whose meaning changes from term to term). Normalization Σ u_ineq = 1. Returns (α, viol)."""
        As = []
        for extra in terms:
            rows, _ = self.rows(extra, upto)
            As.append(list(rows.values()))
        cols = {}
        for A in As:
            for terms_, _, _ in A:
                for k, _ in terms_:
                    cols.setdefault(k, len(cols))
        free = [k for k in cols if not zero(k)]
        acol = {k: j for j, k in enumerate(free)}
        na = len(free)
        offs, m = [], na + 1
        for A in As:
            offs.append(m)
            m += len(A)
        nv = m
        lo = np.full(nv, -INF)
        hi = np.full(nv, INF)
        for A, o in zip(As, offs):
            for r, (_, _, eq) in enumerate(A):
                if not eq:
                    lo[o + r] = 0
        h = highspy.Highs()
        h.setOptionValue("output_flag", False)
        h.setOptionValue("threads", 1)      # HiGHS threads do not survive the fork of a subtree process
        h.setOptionValue("time_limit", float(os.environ.get("CUT_LP_TIME_LIMIT", "100")))    # some never finish
        h.addVars(nv, lo, hi)
        cost = np.zeros(nv)
        for k, j in acol.items():
            cost[j] = -xs.get(k, 0.0)
        cost[na] = 1.0
        h.changeColsCost(nv, np.arange(nv, dtype=np.int32), cost)
        los, his, st, ix, vl = [], [], [], [], []

        def add(d, l, u):
            st.append(len(ix))
            ix.extend(d)
            vl.extend(d.values())
            los.append(l)
            his.append(u)
        for A, o in zip(As, offs):
            per = {}
            for r, (terms_, _, _) in enumerate(A):
                for k, a in terms_:
                    d = per.setdefault(k, {})
                    d[o + r] = d.get(o + r, 0.0) + float(a)
            for k, d in per.items():
                d = dict(d)
                if k in acol:
                    d[acol[k]] = -1.0
                add(d, 0.0, 0.0)
            for k in acol:               # a column this term does not use: α_k must be 0 here
                if k not in per:
                    add({acol[k]: 1.0}, 0.0, 0.0)
            d = {na: 1.0}
            for r, (_, rhs, _) in enumerate(A):
                if rhs != 0:
                    d[o + r] = -float(rhs)
            add(d, 0.0, INF)
        d = {}
        for A, o in zip(As, offs):
            for r, (_, _, eq) in enumerate(A):
                if not eq:
                    d[o + r] = 1.0
        add(d, 1.0, 1.0)
        h.addRows(len(los), np.array(los), np.array(his), len(ix), np.array(st, dtype=np.int32),
                  np.array(ix, dtype=np.int32), np.array(vl))
        h.run()
        if h.getModelStatus() != OPT:
            return None
        viol = -h.getInfo().objective_function_value
        if viol <= 1e-7:
            return None
        sol = np.array(h.getSolution().col_value)
        a = sol[:na]
        scale = max(abs(a).max(), 1e-300)
        alpha = {}
        for k, j in acol.items():
            v = a[j] / scale
            if abs(v) > 1e-9:
                alpha[k] = Q(round(v * DYADIC), DYADIC)
        alpha = {k: v for k, v in alpha.items() if v != 0}
        return (alpha, viol) if alpha else None

    # ------------------------------------------------------------------ state-choice cuts
    def state_terms(self, t, singles):
        """The disjunction 'which state in year t' inside this context: one term per state in `singles` (in
        order), then the rest of year t's mask. Returns [(extra facts, label)] (newest fact first, as the
        split tree `state_proof` makes them)."""
        idx = {s: n for n, s in enumerate(self.case.states)}
        out, nos = [], []
        for s in singles:
            q = ("mem", t, 1 << idx[s])
            out.append(([(q, True)] + nos, s))
            nos = [(q, False)] + nos
        out.append((nos, "rest"))
        return out

    def state_cut_candidate(self, t, x, singles, n0):
        """Data for a state-choice lemma of year t at x (rows with the first n0 lemmas): (alpha, beta, terms,
        {label: exact result or leaf}) or a failure tag."""
        from leantax.cert.leaf import STATE_STRIDE
        terms = self.state_terms(t, singles)
        live, kids = [], {}
        for extra, lab in terms:
            lf = LeafLP(self.case, list(extra) + list(self.facts))
            if lf.empty:
                kids[lab] = {"leaf": "empty"}
            elif lf.too_many_moves:
                kids[lab] = {"leaf": "moves"}
            else:
                live.append((extra, lab))
        if len(live) < 2:
            return "scut_trivial"
        o = state_offset(t)
        c = self.cglp_terms([e for e, _ in live], x, n0, zero=lambda k: o <= k < o + STATE_STRIDE)
        if c is None:
            return "scut_none"
        alpha, viol = c
        beta = None
        for extra, lab in live:
            rows, _ = self.rows(extra, upto=n0)
            res = exact_max(rows, alpha, approx_ok=True)
            if res is None:
                return "scut_side_fail"
            kids[lab] = res[:3]
            if res[0] == "bound":
                beta = res[2] if beta is None else max(beta, res[2])
        if beta is None:
            return "scut_side_fail"
        beta = dyadic_up(beta)
        if sum(float(a) * x.get(k, 0.0) for k, a in alpha.items()) - float(beta) <= 1e-7:
            return "scut_weak"
        return (alpha, beta, terms, kids)

    def add_state_cut(self, data):
        alpha, beta, terms, kids = data
        nl = len(self.lems)
        leaf = lambda v: v if isinstance(v, dict) else self.leaf_of(tuple(v) + (None,), nl)
        tree = leaf(kids["rest"])
        for extra, lab in reversed(terms[:-1]):
            tree = {"split": list(extra[0][0]), "yes": leaf(kids[lab]), "no": tree}
        self.add_lemma(sorted(alpha.items()), beta, tree)
        self.stats["scut"] = self.stats.get("scut", 0) + 1

    def state_cut_round(self, x, year_singles):
        """State-choice lemmas for several years at x, computed in parallel (CUT_WORKERS), added in order."""
        n0 = len(self.lems)
        workers = int(os.environ.get("CUT_WORKERS", "1"))
        if workers > 1 and len(year_singles) > 1:
            import multiprocessing as mp
            global _WORK
            _WORK = (self, x, n0)
            deadline = time.time() + float(os.environ.get("CUT_DEADLINE", "120")) * 2
            pool = mp.get_context("fork").Pool(min(workers, len(year_singles)))
            try:
                jobs = [pool.apply_async(_scut_worker, (t, sg)) for t, sg in year_singles]
                outs = []
                for j in jobs:
                    try:
                        outs.append(j.get(timeout=max(0.1, deadline - time.time())))
                    except mp.TimeoutError:
                        outs.append("scut_timeout")
            finally:
                pool.terminate()
        else:
            outs = [self.state_cut_candidate(t, x, sg, n0) for t, sg in year_singles]
        added = 0
        for out in outs:
            if isinstance(out, str):
                self.stats[out] = self.stats.get(out, 0) + 1
            else:
                self.add_state_cut(out)
                added += 1
        return added

    # ------------------------------------------------------------------ main
    def prove(self, W: Q, rounds=40, per_round=40, cache=None):
        t0 = time.time()
        import pickle
        if cache and Path(str(cache) + ".cuts").exists():
            self.lems, self.chain, self.bounds, self.stats = pickle.loads(Path(str(cache) + ".cuts").read_bytes())
        elif cache and Path(cache).exists():
            self.lems, self.chain, self.bounds, self.stats = pickle.loads(Path(cache).read_bytes())
        else:
            self.bounds_and_triangles()
            if cache:
                Path(cache).write_bytes(pickle.dumps((self.lems, self.chain, self.bounds, self.stats)))
        self.log(f"  bounds and triangles: {self.stats} ({time.time() - t0:.0f}s)")
        Wf = float(W)
        for rnd in range(rounds):
            rows, obj = self.rows()
            lp = LP(rows, {obj: Q(1)})
            if lp.status == INFEAS or (lp.status == OPT and lp.value <= Wf + 1e-6 * max(1.0, abs(Wf))):
                res = exact_max(rows, {obj: Q(1)})
                if res is not None and (res[0] == "farkas" or res[2] <= W):
                    self.log(f"  closed after {rnd} cut rounds: {self.stats} ({time.time() - t0:.0f}s)")
                    return self.tree(self.leaf_of(res, len(self.lems)))
                self.log(f"  round {rnd}: LP at W but no exact certificate "
                         f"({None if res is None else float(res[2] - W)}): finishing by splits")
                if cache:
                    import pickle
                    Path(str(cache) + ".cuts").write_bytes(pickle.dumps((self.lems, self.chain, self.bounds, self.stats)))
                fin = self.finish2(W, [], depth=0)
                if fin is not None:
                    self.log(f"  closed by splits after {rnd} cut rounds: {self.stats} ({time.time() - t0:.0f}s)")
                    return self.tree(fin)
            if lp.status != OPT:
                raise RuntimeError(f"context LP status {lp.status}")
            x = lp.x
            self.log(f"  round {rnd}: LP {lp.value:.2f} excess {lp.value - Wf:.2f} {self.stats} "
                     f"({time.time() - t0:.0f}s)")
            if self.cut_round(x, per_round) == 0:
                break
        raise RuntimeError(f"cuts stalled with LP above W: {self.stats}")

    def candidates(self, x, extra):
        """Nonlinear nodes without a side in `extra`: violated ones first, then those at their threshold."""
        fixed = {(q[1], q[2]) for q, _ in extra}
        out = []
        for sp, i, op, v, k in self.items:
            if (sp, i) in fixed:
                continue
            xk, vi, b = x.get(k, 0.0), x.get(v, 0.0), float(op[2])
            true = max(0.0, xk - b) if op[0] == "relu" else (1.0 if (xk > b if op[3] else xk >= b) else 0.0)
            gap = abs(vi - true)
            near = abs(xk - b) / max(1.0, abs(b))
            if gap > 1e-9 or near < 1e-6:
                out.append((-gap, near, sp, i))
        out.sort()
        return [("reg", sp, i) for _, _, sp, i in out]

    def finish(self, W, extra, depth, max_depth=12):
        """Exact leaf for this node, or split until every leaf is exact (W attained: zero slack allowed)."""
        rows, obj = self.rows(extra)
        lp = LP(rows, {obj: Q(1)})
        nl = len(self.lems)
        if lp.status == INFEAS or (lp.status == OPT and lp.value < float(W) - 1e-3):
            res = exact_max(rows, {obj: Q(1)}, approx_ok=True)
            if res is not None and (res[0] == "farkas" or res[2] <= W):
                return self.leaf_of(res, nl)
        elif lp.status == OPT:
            res = exact_max(rows, {obj: Q(1)})
            if res is not None and (res[0] == "farkas" or res[2] <= W):
                return self.leaf_of(res, nl)
        if lp.status != OPT or depth >= max_depth:
            return None
        for q in self.candidates(lp.x, extra)[:6]:
            kids = {}
            for side in (True, False):
                kids[side] = self.finish(W, [(q, side)] + extra, depth + 1, max_depth)
                if kids[side] is None:
                    break
            if kids.get(True) is not None and kids.get(False) is not None:
                self.stats["finish_splits"] = self.stats.get("finish_splits", 0) + 1
                return {"split": list(q), "yes": kids[True], "no": kids[False]}
        return None

    def set_optimum(self, plan):
        """Sides of every nonlinear node at the plan to prove optimal (guides `finish2`)."""
        res = self.case.evaluate(plan)
        vals = res["values"]
        self.opt_vals = {i: v for i, v in enumerate(vals)}
        for t in range(len(self.case.years)):
            s = self.leaf.only[t]
            if s is None:
                continue
            prog = self.case.years[t]["states"][s]["program"]
            for i, v in enumerate(prog.eval([vals[m] for m in self.hs[t]["inputs"]])):
                self.opt_vals[state_offset(t) + i] = v
        self.opt_side = {}
        for sp, i, op, v, k in self.items:
            if sp == 0:
                self.opt_side[(sp, i)] = op_test(op, vals)
            else:
                t = sp - 1
                prog = self.case.years[t]["states"][self.leaf.only[t]]["program"]
                sv = prog.eval([vals[m] for m in self.hs[t]["inputs"]])
                self.opt_side[(sp, i)] = op_test(op, sv)

    def tight_rows(self, rows):
        """Rows tight at the optimum (None if the optimum violates a row, i.e. is not in this region)."""
        out = {}
        for rid, (terms, rhs, eq) in rows.items():
            lhs = sum((a * self.opt_vals.get(k, Q(0)) for k, a in terms), Q(0))
            if lhs > rhs or (eq and lhs != rhs):
                return None
            if lhs == rhs:
                out[rid] = rows[rid]
        return out

    def finish2(self, W, extra, depth, max_depth=400):
        """Close the last gap exactly. On the optimum's path, the LP over rows tight at the optimum is either
        bounded (its exact dual is the leaf, bound = W by complementary slackness) or has an improving ray: split
        on the unfixed nonlinear nodes that ray moves. Off the path, the LP bound should be below W."""
        rows, obj = self.rows(extra)
        nl = len(self.lems)
        Wf = float(W)
        fixed = {(q[1], q[2]) for q, _ in extra}
        tight = self.tight_rows(rows)
        q = None
        if tight is not None:                      # the optimum is in this region
            lp = LP(tight, {obj: Q(1)})
            if lp.status == OPT:
                res = exact_max(tight, {obj: Q(1)})
                if res is not None and res[2] <= W:
                    return self.leaf_of(res, nl)
            ray = None
            if lp.status in (highspy.HighsModelStatus.kUnbounded, highspy.HighsModelStatus.kUnboundedOrInfeasible):
                _, has, r = lp.h.getPrimalRay()
                if has:
                    r = np.array(r)
                    ray = {k: r[j] for k, j in lp.cols.items()}
            if ray is not None:
                scale = max(abs(v) for v in ray.values()) or 1.0
                best = None
                for sp, i, op, v, k in self.items:
                    if (sp, i) in fixed:
                        continue
                    m = max(abs(ray.get(v, 0.0)), abs(ray.get(k, 0.0))) / scale
                    if m > 1e-9 and (best is None or m > best[0]):
                        best = (m, sp, i)
                if best is not None:
                    q = ("reg", best[1], best[2])
            if q is None:
                for sp, i, op, v, k in self.items:
                    if (sp, i) not in fixed:
                        q = ("reg", sp, i)
                        break
            if q is None or depth >= max_depth:
                self.log(f"    finish: stuck on the optimum's path at depth {depth} ({lp.status})")
                return None
            main = self.opt_side[(q[1], q[2])]
        else:                                      # a sibling region: should close by its LP bound
            lp = LP(rows, {obj: Q(1)})
            if lp.status == INFEAS or (lp.status == OPT and lp.value <= Wf - 1e-6 * max(1.0, abs(Wf))):
                res = exact_max(rows, {obj: Q(1)}, approx_ok=True)
                if res is not None and (res[0] == "farkas" or res[2] <= W):
                    return self.leaf_of(res, nl)
                if lp.status == INFEAS:            # HiGHS's infeasibility is not certified: exact solve
                    lp = LP(rows, {obj: Q(1)}, force_exact=True)
            if lp.status != OPT or depth >= max_depth:
                self.log(f"    finish: sibling stuck at depth {depth} ({lp.status}, "
                         f"{lp.value - Wf if lp.status == OPT else None})")
                return None
            x = lp.x
            best = None
            for sp, i, op, v, k in self.items:
                if (sp, i) in fixed:
                    continue
                xk, vi, b = x.get(k, 0.0), x.get(v, 0.0), float(op[2])
                true = max(0.0, xk - b) if op[0] == "relu" else (1.0 if (xk > b if op[3] else xk >= b) else 0.0)
                gap = abs(vi - true)
                if gap > 1e-9 and (best is None or gap > best[0]):
                    best = (gap, sp, i)
            if best is None:
                self.log(f"    finish: sibling LP above W with a consistent point (depth {depth})")
                return None
            q = ("reg", best[1], best[2])
            xk = x.get(self.items_by[(best[1], best[2])][4], 0.0)
            op = self.items_by[(best[1], best[2])][2]
            main = (xk >= float(op[2])) if op[0] == "relu" else ((xk > float(op[2])) if op[3] else (xk >= float(op[2])))
        kids = {}
        for side in (main, not main):
            kids[side] = self.finish2(W, [(q, side)] + extra, depth + 1, max_depth)
            if kids[side] is None:
                return None
        self.stats["finish_splits"] = self.stats.get("finish_splits", 0) + 1
        return {"split": list(q), "yes": kids[True], "no": kids[False]}

    def tree(self, final):
        t = final
        for terms, rhs, proof in reversed(self.chain):
            t = {"lemma": [[k, rat_str(a)] for k, a in terms], "d": rat_str(rhs), "proof": proof, "then": t}
        return t


def structural_tree(case: Case, path):
    """Splits fixing every year to the given path's states, closing all other branches with `moves` leaves.
    Only for scenarios where any other state forces too many moves (max_moves = 0)."""
    facts = []
    nodes = []
    for t, s in enumerate(path):
        q = ("mem", t, 1 << case.states.index(s))
        nodes.append(q)
        facts.append((q, True))
    return nodes, facts


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("export")
    ap.add_argument("plan")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--rounds", type=int, default=40)
    ap.add_argument("--per-round", type=int, default=40)
    ap.add_argument("--cache", default=None, help="pickle of the bounds/triangles stage (debugging)")
    a = ap.parse_args()
    sys.setrecursionlimit(100_000)         # a certificate nests one level per lemma and per split
    case = Case.load(a.export)
    plan = case.complete(json.loads(Path(a.plan).read_text()))
    res = case.evaluate(plan)
    if not res["legal"]:
        raise SystemExit(f"plan is not legal: {res['why']}")
    W = res["terminal_wealth"]
    path = [y["state"] for y in plan["years"]]
    if case.max_moves != 0:
        raise SystemExit("only max_moves = 0 for now")
    t0 = time.time()
    qs, facts = structural_tree(case, path)
    ctx = Context(case, facts, log=lambda m: print(m, flush=True))
    ctx.set_optimum(plan)
    inner = ctx.prove(W, a.rounds, a.per_round, cache=a.cache)
    # wrap: at year t, the 'no' branch (another state) forces a move
    tree = inner
    for q in reversed(qs):
        tree = {"split": list(q), "yes": tree, "no": {"leaf": "moves"}}
    states_needed = sorted({(t, s) for t, s in enumerate(path)})
    out = {"W": rat_str(W), "W_usd": f"{float(W):.2f}", "states_needed": [[t, s] for t, s in states_needed],
           "plan": plan_to_json(plan), "stats": {**ctx.stats, "lemmas": len(ctx.lems),
                                                "seconds": round(time.time() - t0, 1)}, "tree": tree}
    Path(a.out).write_text(json.dumps(out))
    print(json.dumps({"W_usd": out["W_usd"], **out["stats"]}))


if __name__ == "__main__":
    main()
