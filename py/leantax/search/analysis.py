"""Static analysis of exported programs: bounds (FBBT + LP-based OBBT), monotonicity, year layout, state dominance.

Bounds are *valid* outer bounds on every node over all legal plans of one working pattern: FBBT uses only the
program semantics and the constraints of `legal` (amounts >= 0, `cons` nodes >= 0, spending >= the smallest
possible floor); OBBT maximizes/minimizes each node over an LP relaxation of the same constraints, built with the
current valid bounds. Results are padded outward and rounded to whole dollars before they become big-M values.
"""
from __future__ import annotations

import math
import os
import tempfile
from fractions import Fraction as Q

INF = math.inf


def lin_terms(op) -> dict:
    d: dict = {}
    for k, a in op[2]:
        d[k] = d.get(k, Q(0)) + a
    return {k: a for k, a in d.items() if a != 0}


def test_decided(lo, hi, b, strict):
    """True/False if `testGt(x, b, strict)` is decided for every x in [lo, hi], else None."""
    if strict:
        if lo > b:
            return True
        if hi <= b:
            return False
    else:
        if lo >= b:
            return True
        if hi < b:
            return False
    return None


# ---------------------------------------------------------------------------------------------- FBBT

def fbbt(prog, lo, hi, max_rounds=400, tol=1e-9):
    """Forward/backward interval propagation (in place on float lists `lo`, `hi`). Returns rounds used."""
    ops = prog.ops
    n = len(ops)
    terms = [lin_terms(op) if op[0] == "lin" else None for op in ops]
    tf = [{k: float(a) for k, a in t.items()} if t is not None else None for t in terms]
    cst = [float(op[1]) if op[0] == "lin" else 0.0 for op in ops]
    for rnd in range(max_rounds):
        change = 0.0

        def upd(i, l, u):
            nonlocal change
            if l > lo[i]:
                if lo[i] == -INF or l - lo[i] > tol * max(1.0, abs(l)):
                    change = max(change, 1.0)
                lo[i] = l
            if u < hi[i]:
                if hi[i] == INF or hi[i] - u > tol * max(1.0, abs(u)):
                    change = max(change, 1.0)
                hi[i] = u
            if lo[i] > hi[i] + 1e-6 * max(1.0, abs(hi[i])):
                raise ValueError(f"empty interval at node {i}: [{lo[i]}, {hi[i]}]")

        # forward
        for i, op in enumerate(ops):
            t = op[0]
            if t == "var":
                upd(i, 0.0, INF)
            elif t == "lin":
                l = u = cst[i]
                for k, a in tf[i].items():
                    if a > 0:
                        l += a * lo[k]
                        u += a * hi[k]
                    else:
                        l += a * hi[k]
                        u += a * lo[k]
                upd(i, l, u)
            elif t == "relu":
                k, b = op[1], float(op[2])
                upd(i, max(0.0, lo[k] - b), max(0.0, hi[k] - b))
            elif t == "step":
                d = test_decided(lo[op[1]], hi[op[1]], float(op[2]), op[3])
                upd(i, 0.0 if d is not True else 1.0, 1.0 if d is not False else 0.0)
            else:  # gate
                k, b, s, x = op[1], float(op[2]), op[3], op[4]
                d = test_decided(lo[k], hi[k], b, s)
                if d is True:
                    upd(i, lo[x], hi[x])
                elif d is False:
                    upd(i, 0.0, 0.0)
                else:
                    upd(i, min(0.0, lo[x]), max(0.0, hi[x]))
        # backward
        for i in range(n - 1, -1, -1):
            op = ops[i]
            t = op[0]
            if t == "lin":
                tt = tf[i]
                if not tt:
                    continue
                # contributions a*x_k
                Ls, Us, Lc, Uc = 0.0, 0.0, 0, 0
                cl, cu = {}, {}
                for k, a in tt.items():
                    l, u = (a * lo[k], a * hi[k]) if a > 0 else (a * hi[k], a * lo[k])
                    cl[k], cu[k] = l, u
                    if l == -INF:
                        Lc += 1
                    else:
                        Ls += l
                    if u == INF:
                        Uc += 1
                    else:
                        Us += u
                for k, a in tt.items():
                    # others' upper sum
                    if cu[k] == INF:
                        ou = Us if Uc == 1 else INF
                    else:
                        ou = Us - cu[k] if Uc == 0 else INF
                    if cl[k] == -INF:
                        ol = Ls if Lc == 1 else -INF
                    else:
                        ol = Ls - cl[k] if Lc == 0 else -INF
                    # a*x_k in [lo_i - c - ou, hi_i - c - ol]
                    al = lo[i] - cst[i] - ou if lo[i] > -INF and ou < INF else -INF
                    au = hi[i] - cst[i] - ol if hi[i] < INF and ol > -INF else INF
                    if a > 0:
                        upd(k, al / a if al > -INF else -INF, au / a if au < INF else INF)
                    else:
                        upd(k, au / a if au < INF else -INF, al / a if al > -INF else INF)
            elif t == "relu":
                k, b = op[1], float(op[2])
                l, u = -INF, INF
                if hi[i] < INF:
                    u = hi[i] + b
                if lo[i] > 0:
                    l = lo[i] + b
                upd(k, l, u)
            elif t == "gate":
                k, b, s, x = op[1], float(op[2]), op[3], op[4]
                if test_decided(lo[k], hi[k], b, s) is True:
                    upd(x, lo[i], hi[i])
        if change == 0.0:
            return rnd + 1
    return max_rounds


# ---------------------------------------------------------------------------------------------- monotonicity

def _comb(a, b):
    if a == 0:
        return b
    if b == 0:
        return a
    if a is None or b is None:
        return None
    return a if a == b else None


def _mul(sg, s):
    if sg == 0 or s == 0:
        return 0
    if s is None or sg is None:
        return None
    return sg * s


def monotonicity(prog, seeds: dict, lo, hi):
    """Sign of d(goodness)/d(node) for every node: +1 non-decreasing, -1 non-increasing, 0 no influence, None
    unknown. `seeds` maps sink nodes to the sign of goodness in that node (combined if repeated)."""
    n = len(prog.ops)
    s = [0] * n
    for k, v in seeds.items():
        s[k] = _comb(s[k], v)
    for i in range(n - 1, -1, -1):
        si = s[i]
        if si == 0:
            continue
        op = prog.ops[i]
        t = op[0]
        if t == "lin":
            for k, a in lin_terms(op).items():
                s[k] = _comb(s[k], _mul(1 if a > 0 else -1, si))
        elif t in ("relu", "step"):
            s[op[1]] = _comb(s[op[1]], si)
        elif t == "gate":
            k, x = op[1], op[4]
            s[x] = _comb(s[x], si)
            sg = 1 if lo[x] >= 0 else (-1 if hi[x] <= 0 else None)
            s[k] = _comb(s[k], _mul(sg, si))
    return s


# ---------------------------------------------------------------------------------------------- layout

def year_layout(case):
    """For each year t: (first node, end node) of its block in every household program (all patterns share the
    layout), and the var index of its first decision."""
    prog = next(iter(case.households.values()))[0]
    nyears = len(case.years)
    j0 = []
    j = 0
    for t in range(nyears):
        j0.append(j)
        j += 9 + case.lots0 + t
    var_node = {op[1]: i for i, op in enumerate(prog.ops) if op[0] == "var"}
    starts = [var_node[j0[t]] for t in range(nyears)]
    ends = starts[1:] + [len(prog.ops)]
    return starts, ends, j0


# ---------------------------------------------------------------------------------------------- states

def state_reduction(case):
    """Exact dominance among states. State A dominates B (B is never needed) when B is not home, A is not home
    or no year ties wages to home, col_A <= col_B every year, and every year either A and B have identical state
    programs or A's program is identically 0 (state tax is never negative). Replacing B by A everywhere keeps
    every amount legal, never adds moves or move costs, and keeps terminal wealth. Returns (kept states,
    {dropped: dominating kept state})."""
    home = case.home
    tied = any(y["wages_tied"] for y in case.years)
    states = case.states

    def sig(s, t):
        p = case.years[t]["states"][s]["program"]
        return (tuple(_opkey(o) for o in p.ops), p.obj)

    def zero(s, t):
        p = case.years[t]["states"][s]["program"]
        op = p.ops[p.obj]
        return op[0] == "lin" and op[1] == 0 and not lin_terms(op)

    T = range(len(case.years))
    sigs = {s: [sig(s, t) for t in T] for s in states}
    zeros = {s: all(zero(s, t) for t in T) for s in states}
    cols = {s: [case.years[t]["states"][s]["col"] for t in T] for s in states}

    def dominates(a, b):
        if b == home or a == b:
            return False
        if a == home and tied:
            return False
        if any(cols[a][t] > cols[b][t] for t in T):
            return False
        return all(sigs[a][t] == sigs[b][t] or zeros[a] for t in T)

    order = sorted(states, key=lambda s: (s != home, sum(cols[s]), not zeros[s], s))
    kept, dropped = [], {}
    for b in order:
        dom = next((a for a in kept if dominates(a, b)), None)
        if dom is None:
            kept.append(b)
        else:
            dropped[b] = dom
    kept = [s for s in states if s in kept]   # JURIS order
    return kept, dropped


def _opkey(o):
    if o[0] == "lin":
        return ("lin", o[1], tuple(sorted(lin_terms(o).items())))
    return o


# ---------------------------------------------------------------------------------------------- OBBT

def obbt(prog, lo, hi, build_relaxation, targets, highspy, time_budget=120.0):
    """LP-based bound tightening: for each target node, min and max its value over the LP relaxation produced by
    `build_relaxation(lo, hi) -> (LinModel, node_col)`. Updates lo/hi in place (padded). Returns #tightened."""
    import time
    m, node_col = build_relaxation(lo, hi)
    fd, path = tempfile.mkstemp(suffix=".lp")
    os.close(fd)
    try:
        S = m.write_float_lp(path, relax=True)
        h = highspy.Highs()
        h.setOptionValue("output_flag", False)
        st = h.readModel(path)
        if st != highspy.HighsStatus.kOk:
            raise RuntimeError(f"HiGHS could not read the OBBT relaxation ({st})")
    finally:
        os.unlink(path)
    ncol = h.getNumCol()
    hidx = {nm: j for j, nm in enumerate(h.getLp().col_names_)}
    h.changeObjectiveSense(highspy.ObjSense.kMinimize)
    zero = [0.0] * ncol
    h.changeColsCost(ncol, list(range(ncol)), zero)
    t0 = time.time()
    count = 0
    for i in targets:
        if time.time() - t0 > time_budget:
            break
        if node_col[i] is None or f"x{node_col[i]}" not in hidx:
            continue
        sc = S[node_col[i]]
        c = hidx[f"x{node_col[i]}"]
        for sense in (1.0, -1.0):
            h.changeColCost(c, sense)
            h.run()
            st = h.getModelStatus()
            if st == highspy.HighsModelStatus.kOptimal:
                v = sense * h.getInfo().objective_function_value * sc
                pad = 1e-6 * abs(v) + 1e-3
                if sense > 0 and v - pad > lo[i]:
                    lo[i] = v - pad
                    count += 1
                if sense < 0 and v + pad < hi[i]:
                    hi[i] = v + pad
                    count += 1
            h.changeColCost(c, 0.0)
    return count


def round_bounds(lo, hi):
    """Pad outward and round to whole dollars (exact rationals for big-M)."""
    L, U = [], []
    for l, u in zip(lo, hi):
        L.append(None if l == -INF else Q(math.floor(l - 1e-7 * abs(l) - 1e-3)))
        U.append(None if u == INF else Q(math.ceil(u + 1e-7 * abs(u) + 1e-3)))
    return L, U


def interval_forward(prog, in_lo, in_hi):
    """Forward interval propagation of a state program whose var j has bounds (in_lo[j], in_hi[j])."""
    n = len(prog.ops)
    lo, hi = [-INF] * n, [INF] * n
    for i, op in enumerate(prog.ops):
        if op[0] == "var":
            lo[i], hi[i] = in_lo[op[1]], in_hi[op[1]]
    # one forward pass is exact interval arithmetic for a DAG evaluated in order
    ops = prog.ops
    for i, op in enumerate(ops):
        t = op[0]
        if t == "lin":
            l = u = float(op[1])
            for k, a in lin_terms(op).items():
                a = float(a)
                if a > 0:
                    l += a * lo[k]
                    u += a * hi[k]
                else:
                    l += a * hi[k]
                    u += a * lo[k]
            lo[i], hi[i] = l, u
        elif t == "relu":
            k, b = op[1], float(op[2])
            lo[i], hi[i] = max(0.0, lo[k] - b), max(0.0, hi[k] - b)
        elif t == "step":
            d = test_decided(lo[op[1]], hi[op[1]], float(op[2]), op[3])
            lo[i], hi[i] = (1.0, 1.0) if d is True else (0.0, 0.0) if d is False else (0.0, 1.0)
        elif t == "gate":
            k, b, s, x = op[1], float(op[2]), op[3], op[4]
            d = test_decided(lo[k], hi[k], b, s)
            lo[i], hi[i] = (lo[x], hi[x]) if d is True else (0.0, 0.0) if d is False else \
                (min(0.0, lo[x]), max(0.0, hi[x]))
    return lo, hi
