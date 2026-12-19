"""Leaf LPs of the certificate tree, mirroring `LeanTax.Cert.Check` row for row.

A leaf is described by its facts: `(("reg", sp, i), side)` or `(("mem", t, mask), side)`. `LeafLP` builds every
row `checkLP` can use, keyed by the same identifiers the Lean certificate uses:
  ("house", i, kind) · ("state", t, i, kind) · ("cons", pos) · ("floor", t) · ("tax", t).
LP variables are node values: household node i is variable i; state program node i of year t is
`STATE_BASE + t * STATE_STRIDE + i`.
"""
from __future__ import annotations

from fractions import Fraction as Q

ALL = 2 ** 51 - 1
STATE_BASE = 4096
STATE_STRIDE = 1024


def state_offset(t):
    return STATE_BASE + t * STATE_STRIDE


def op_test(op, vals) -> bool:
    """`Op.test` (outcome a region split refers to)."""
    t = op[0]
    g = lambda k: vals[k] if 0 <= k < len(vals) else Q(0)
    if t == "relu":
        return op[2] <= g(op[1])
    if t in ("step", "gate"):
        x, b, strict = g(op[1]), op[2], op[3]
        return b < x if strict else b <= x
    return False


def op_row(o, link, i, reg, op, kind):
    """`opRow`: returns (terms, rhs, eq) or None. terms is a list of (var, coef) in Lean's order."""
    t = op[0]
    if t == "var":
        if kind != 0:
            return None
        j = op[1]
        if link is None:
            return ([(o + i, Q(-1))], Q(0), False)
        return ([(o + i, Q(1))] + ([(link[j], Q(-1))] if j < len(link) else []), Q(0), True)
    if t == "lin":
        if kind != 0:
            return None
        return ([(o + i, Q(1))] + [(o + k, -a) for k, a in op[2]], op[1], True)
    if t == "relu":
        k, b = op[1], op[2]
        if kind == 0:
            return ([(o + i, Q(-1))], Q(0), False)
        if kind == 1:
            return ([(o + k, Q(1)), (o + i, Q(-1))], b, False)
        if reg is None:
            return None
        if kind == 2:
            return ([(o + i, Q(1)), (o + k, Q(-1))], -b, True) if reg else ([(o + i, Q(1))], Q(0), True)
        if kind == 3:
            return ([(o + k, Q(-1))], -b, False) if reg else ([(o + k, Q(1))], b, False)
        return None
    if t == "step":
        k, b = op[1], op[2]
        if kind == 0:
            return ([(o + i, Q(-1))], Q(0), False)
        if kind == 1:
            return ([(o + i, Q(1))], Q(1), False)
        if reg is None:
            return None
        if kind == 2:
            return ([(o + i, Q(1))], Q(1) if reg else Q(0), True)
        if kind == 3:
            return ([(o + k, Q(-1))], -b, False) if reg else ([(o + k, Q(1))], b, False)
        return None
    if t == "gate":
        k, b, x = op[1], op[2], op[4]
        if reg is None:
            return None
        if kind == 2:
            return ([(o + i, Q(1)), (o + x, Q(-1))], Q(0), True) if reg else ([(o + i, Q(1))], Q(0), True)
        if kind == 3:
            return ([(o + k, Q(-1))], -b, False) if reg else ([(o + k, Q(1))], b, False)
        return None
    raise ValueError(t)


def mask_of(facts, t):
    m = ALL
    for (q, side) in reversed(facts):   # Lean folds from the head (newest) — order is irrelevant for &&&
        if q[0] == "mem" and q[1] == t:
            m = m & q[2] if side else m & (ALL ^ q[2])
    return m


def reg_of(facts, sp, i):
    for (q, side) in facts:             # `List.find?` from the head
        if q[0] == "reg" and q[1] == sp and q[2] == i:
            return side
    return None


class LeafLP:
    def __init__(self, case, facts):
        self.case = case
        self.facts = facts
        T = len(case.years)
        self.T = T
        self.idx = {s: n for n, s in enumerate(case.states)}
        bit = lambda s: 1 << self.idx[s]
        self.masks = [mask_of(facts, t) for t in range(T)]
        self.empty = any(m == 0 for m in self.masks)
        self.forced = []
        for t in range(T):
            prev = bit(case.home) if t == 0 else self.masks[t - 1]
            self.forced.append((self.masks[t] & prev) == 0)
        self.too_many_moves = sum(self.forced) > case.max_moves
        # wage pattern
        w = []
        self.working = None
        for t, y in enumerate(case.years):
            m = self.masks[t]
            if not y["wages_tied"]:
                w.append(True)
            elif m == bit(case.home):
                w.append(True)
            elif m & bit(case.home) == 0:
                w.append(False)
            else:
                w = None
                break
        self.working = tuple(w) if w is not None else None
        self.only = []
        for t in range(T):
            m = self.masks[t]
            hits = [s for s in case.states if m == bit(s)]
            self.only.append(hits[0] if hits else None)

    def floor_bound(self, t):
        y = self.case.years[t]
        cols = [y["states"][s]["col"] for s in self.case.states if (self.masks[t] >> self.idx[s]) & 1]
        cm = min(cols) if cols else Q(0)
        return y["spending"] * cm + (y["move_cost"] if self.forced[t] else Q(0))

    def rows(self, exact_years=None):
        """All rows checkLP may use. exact_years: years whose state program is included (default: every year
        with a single possible state)."""
        prog, hs = self.case.households[self.working]
        out = {}
        for i, op in enumerate(prog.ops):
            reg = reg_of(self.facts, 0, i)
            for kind in range(4):
                r = op_row(0, None, i, reg, op, kind)
                if r is not None:
                    out[("house", i, kind)] = r
        if exact_years is None:
            exact_years = [t for t in range(self.T) if self.only[t] is not None]
        for t in exact_years:
            s = self.only[t]
            sp = self.case.years[t]["states"][s]["program"]
            o = state_offset(t)
            link = hs[t]["inputs"]
            for i, op in enumerate(sp.ops):
                reg = reg_of(self.facts, t + 1, i)
                for kind in range(4):
                    r = op_row(o, link, i, reg, op, kind)
                    if r is not None:
                        out[("state", t, i, kind)] = r
            out[("tax", t)] = ([(o + sp.obj, Q(1)), (hs[t]["tax_paid"], Q(-1))], Q(0), False)
        for pos, c in enumerate(prog.cons):
            out[("cons", pos)] = ([(c, Q(-1))], Q(0), False)
        for t in range(self.T):
            out[("floor", t)] = ([(hs[t]["spend"], Q(-1))], -self.floor_bound(t), False)
        return out, prog.obj

    def regions_from_point(self, plan_vals, state_vals=None):
        """Facts fixing every nonlinear node to the side a concrete evaluation lies on (for tests)."""
        prog, _ = self.case.households[self.working]
        fs = []
        for i, op in enumerate(prog.ops):
            if op[0] in ("relu", "step", "gate"):
                fs.append((("reg", 0, i), op_test(op, plan_vals)))
        for t, vals in (state_vals or {}).items():
            sp = self.case.years[t]["states"][self.only[t]]["program"]
            for i, op in enumerate(sp.ops):
                if op[0] in ("relu", "step", "gate"):
                    fs.append((("reg", t + 1, i), op_test(op, vals)))
        return fs
