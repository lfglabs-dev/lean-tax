"""Exact (rational) linear/MILP model, its scaled float LP file for HiGHS/SCIP, and an exact LP file for SoPlex.

A `LinModel` keeps every coefficient as a `Fraction`, so the polish LP (integers fixed) is exactly the MILP the
float solvers saw, before scaling. The float file is scaled: money columns are in thousands of dollars, unit
columns (binaries, move indicators) are unscaled, and every row that touches a money column is divided by 1000.
"""
from __future__ import annotations

import math
from fractions import Fraction as Q

MONEY_SCALE = 1000


class LinModel:
    def __init__(self):
        self.name: list[str] = []
        self.lb: list = []          # Q or None (= -inf)
        self.ub: list = []          # Q or None (= +inf)
        self.kind: list[str] = []   # "money" | "unit"
        self.integer: list[bool] = []
        self.tag: list = []
        self.rows: list = []        # (coefs: dict[int, Q], lo: Q|None, hi: Q|None, tag)
        self.obj: dict[int, Q] = {}
        self.sense = "max"

    # ------------------------------------------------------------------ building
    def add_col(self, name, lb=None, ub=None, kind="money", integer=False, tag=None) -> int:
        self.name.append(name)
        self.lb.append(None if lb is None else Q(lb))
        self.ub.append(None if ub is None else Q(ub))
        self.kind.append(kind)
        self.integer.append(integer)
        self.tag.append(tag)
        return len(self.name) - 1

    def add_row(self, coefs, lo=None, hi=None, tag=None):
        d = {}
        for k, a in coefs.items() if isinstance(coefs, dict) else coefs:
            if a:
                d[k] = d.get(k, Q(0)) + Q(a)
        d = {k: a for k, a in d.items() if a != 0}
        lo = None if lo is None else Q(lo)
        hi = None if hi is None else Q(hi)
        if not d:
            if (lo is not None and lo > 0) or (hi is not None and hi < 0):
                raise ValueError(f"constant row infeasible: 0 in [{lo}, {hi}] ({tag})")
            return
        self.rows.append((d, lo, hi, tag))

    def tighten(self, j, lb=None, ub=None):
        if lb is not None:
            lb = Q(lb)
            if self.lb[j] is None or lb > self.lb[j]:
                self.lb[j] = lb
        if ub is not None:
            ub = Q(ub)
            if self.ub[j] is None or ub < self.ub[j]:
                self.ub[j] = ub

    @property
    def ncols(self):
        return len(self.name)

    # ------------------------------------------------------------------ restriction (polish)
    def restricted(self, fix: dict, drop_tags=lambda tag: False) -> tuple["LinModel", list[int]]:
        """Copy with integer columns fixed (`fix`: col -> value) and tagged columns/rows dropped.
        Returns the new model and the old->new column map (-1 for dropped)."""
        m = LinModel()
        m.sense = self.sense
        mp = [-1] * self.ncols
        for j in range(self.ncols):
            if drop_tags(self.tag[j]):
                continue
            lb, ub = self.lb[j], self.ub[j]
            if j in fix:
                lb = ub = Q(fix[j])
            mp[j] = m.add_col(self.name[j], lb, ub, self.kind[j], False, self.tag[j])
        for d, lo, hi, tag in self.rows:
            if drop_tags(tag):
                continue
            nd = {}
            off = Q(0)
            for k, a in d.items():
                if mp[k] < 0:
                    raise ValueError(f"row {tag} references dropped column {self.name[k]}")
                if j_fixed(m, mp[k]):
                    off += a * m.lb[mp[k]]
                else:
                    nd[mp[k]] = a
            m.add_row(nd, None if lo is None else lo - off, None if hi is None else hi - off, tag)
        m.obj = {mp[k]: a for k, a in self.obj.items() if mp[k] >= 0}
        return m, mp

    # ------------------------------------------------------------------ checks
    def check(self, x: dict | list, tol=Q(0)) -> list[str]:
        """Exact feasibility check of a solution (list or dict indexed by column)."""
        bad = []
        for j in range(self.ncols):
            v = x[j]
            if self.lb[j] is not None and v < self.lb[j] - tol:
                bad.append(f"col {self.name[j]} = {float(v)} < lb {float(self.lb[j])}")
            if self.ub[j] is not None and v > self.ub[j] + tol:
                bad.append(f"col {self.name[j]} = {float(v)} > ub {float(self.ub[j])}")
        for i, (d, lo, hi, tag) in enumerate(self.rows):
            s = sum((a * x[k] for k, a in d.items()), Q(0))
            if lo is not None and s < lo - tol:
                bad.append(f"row {i} {tag}: {float(s)} < {float(lo)}")
            if hi is not None and s > hi + tol:
                bad.append(f"row {i} {tag}: {float(s)} > {float(hi)}")
        return bad

    def objective(self, x) -> Q:
        return sum((a * x[k] for k, a in self.obj.items()), Q(0))

    # ------------------------------------------------------------------ writers
    def col_scale(self, j) -> int:
        return MONEY_SCALE if self.kind[j] == "money" else 1

    def write_float_lp(self, path, relax=False):
        """Scaled float CPLEX-LP file (HiGHS and SCIP read the same file)."""
        S = [self.col_scale(j) for j in range(self.ncols)]
        out = ["\\ lean-tax search MILP (money columns in thousands of dollars)",
               "Maximize" if self.sense == "max" else "Minimize", " obj:"]
        terms = [_term(_f(a * S[k] / MONEY_SCALE), k) for k, a in sorted(self.obj.items())]
        out += terms or [" + 0 x0"]
        out.append("Subject To")
        for i, (d, lo, hi, tag) in enumerate(self.rows):
            R = MONEY_SCALE if any(self.kind[k] == "money" for k in d) else 1
            body = [_term(_f(a * S[k] / R), k) for k, a in d.items()]
            for nm, sense, rhs in _senses(i, lo, hi):
                out.append(f" {nm}:")
                out += body
                out.append(f" {sense} {_f(rhs / R)}")
        out.append("Bounds")
        for j in range(self.ncols):
            lb = "-inf" if self.lb[j] is None else _f(self.lb[j] / S[j])
            ub = "+inf" if self.ub[j] is None else _f(self.ub[j] / S[j])
            out.append(f" {lb} <= x{j} <= {ub}")
        ints = [j for j in range(self.ncols) if self.integer[j]] if not relax else []
        if ints:
            out.append("General")
            out += [f" x{j}" for j in ints]
        out.append("End")
        with open(path, "w") as fh:
            fh.write("\n".join(out) + "\n")
        return S

    def write_exact_lp(self, path):
        """Exact CPLEX-LP file: every row is multiplied by the lcm of its denominators, so all coefficients are
        integers (no decimal rounding anywhere). Non-integer column bounds are written as rows. Integrality is not
        written (polish LPs have none)."""
        out = ["\\ lean-tax exact polish LP (dollars, rows scaled to integer coefficients)",
               "Maximize" if self.sense == "max" else "Minimize", " obj:"]
        L = _lcm_den(self.obj.values())
        terms = [_term(_i(a * L), k) for k, a in sorted(self.obj.items())]
        out += terms or [" + 0 x0"]
        out.append("Subject To")
        rows = list(self.rows)
        bounds = []
        for j in range(self.ncols):
            lb, ub = self.lb[j], self.ub[j]
            if (lb is None or lb.denominator == 1) and (ub is None or ub.denominator == 1):
                bounds.append((j, lb, ub))
            else:
                rows.append(({j: Q(1)}, lb, ub, ("bound", j)))
                bounds.append((j, None, None))
        for i, (d, lo, hi, tag) in enumerate(rows):
            vals = list(d.values()) + [v for v in (lo, hi) if v is not None]
            L = _lcm_den(vals)
            body = [_term(_i(a * L), k) for k, a in d.items()]
            for nm, sense, rhs in _senses(i, lo, hi):
                out.append(f" {nm}:")
                out += body
                out.append(f" {sense} {_i(rhs * L)}")
        out.append("Bounds")
        for j, lb, ub in bounds:
            if lb is not None and ub is not None and lb == ub:
                out.append(f" x{j} = {_i(lb)}")
            else:
                out.append(f" {_bnd(lb, '-inf')} <= x{j} <= {_bnd(ub, '+inf')}")
        out.append("End")
        with open(path, "w") as fh:
            fh.write("\n".join(out) + "\n")


def j_fixed(m: LinModel, j: int) -> bool:
    return m.lb[j] is not None and m.ub[j] is not None and m.lb[j] == m.ub[j]


def _senses(i, lo, hi):
    if lo is not None and hi is not None and lo == hi:
        return [(f"r{i}", "=", lo)]
    res = []
    if lo is not None:
        res.append((f"r{i}" if hi is None else f"r{i}l", ">=", lo))
    if hi is not None:
        res.append((f"r{i}" if lo is None else f"r{i}u", "<=", hi))
    return res


def _term(c: str, k: int) -> str:
    return f" - {c[1:]} x{k}" if c.startswith("-") else f" + {c} x{k}"


def _f(q) -> str:
    return repr(float(q))


def _i(q) -> str:
    q = Q(q)
    assert q.denominator == 1, q
    return str(q.numerator)


def _bnd(q, inf):
    if q is None:
        return inf
    q = Q(q)
    if q.denominator != 1:
        raise ValueError(f"exact LP bound must be an integer, got {q}")
    return str(q.numerator)


def _lcm_den(vals) -> int:
    L = 1
    for v in vals:
        L = L * Q(v).denominator // math.gcd(L, Q(v).denominator)
    return L
