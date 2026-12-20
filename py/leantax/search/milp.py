"""MILP search for the plan maximizing `terminalWealth` subject to `legal` (LeanTax.Model). Untrusted: its output
is a plan that `lean-tax eval` checks, and later a certificate the Lean kernel checks.

    python3 -m leantax.search.milp <case.export.json> --out .work/search/<scenario> [--soplex PATH] [--no-scip]

Formulation (one MILP per working pattern of the export, i.e. per set of wage-tied years spent at home):
* one column per household program node; `lin` -> equality row; `var` -> amount >= 0; `cons` nodes >= 0;
* `relu k b`: linear when the bounds of node k decide the sign of v_k - b, else a binary with big-M from the
  derived bounds (household), or the convex relaxation y >= 0, y >= v_k - b when the state tax is provably
  non-decreasing in y (state-tax programs: overstating tax only tightens `stateTaxPaid >= owed`);
* `step` / `gate`: binary indicator of the test; strict tests use a 1-cent epsilon (x > b  ->  x >= b + 0.01;
  not(x >= b)  ->  x <= b - 0.01), so every MILP solution is legal; `--eps 0` gives the closure (an upper bound);
* state choice: binary x[t,s] over the states kept by `analysis.state_reduction` (exact dominance/symmetry),
  move indicators m_t >= x[t,s] - x[t-1,s], sum m_t <= max_moves, spending_t >= spending*sum col_s x[t,s] +
  move_cost*m_t, and stateTaxPaid_t >= owed_s(inputs_t) - M (1 - x[t,s]) with one state-tax block per year and
  distinct state program;
* objective: the household `obj` node (terminal wealth).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from fractions import Fraction as Q
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from leantax.dsl import Case, VAR_ORDER, rat_str  # noqa: E402
from leantax.search.analysis import (INF, fbbt, interval_forward, lin_terms, monotonicity, obbt,  # noqa: E402
                                     round_bounds, state_reduction, test_decided, year_layout)
from leantax.search.model import LinModel  # noqa: E402

EPS = Q(1, 100)


# ============================================================================================ encoding

def encode_ops(m: LinModel, prog, lo, hi, var_col, relax, eps, tag, nlim=None, integer=True, name=""):
    """Add columns/rows for nodes 0..nlim-1 of `prog`. lo/hi: Q|None per node. var_col(j) -> existing column or
    None (then a fresh amount column >= 0). relax(i) -> True if relu node i may use the convex relaxation.
    Returns (node_col, binaries) where binaries = [(col, node, kind)]."""
    n = len(prog.ops) if nlim is None else nlim
    node_col = [None] * n
    bins = []
    for i in range(n):
        op = prog.ops[i]
        t = op[0]
        nm = f"{name}n{i}"
        if t == "var":
            c = var_col(op[1]) if var_col else None
            if c is None:
                lb = Q(0) if lo[i] is None else max(Q(0), lo[i])
                c = m.add_col(nm, lb, hi[i], tag=tag)
            node_col[i] = c
            continue
        if t == "lin":
            terms = lin_terms(op)
            if not terms:
                node_col[i] = m.add_col(nm, op[1], op[1], tag=tag)
                continue
            c = node_col[i] = m.add_col(nm, lo[i], hi[i], tag=tag)
            d = {c: Q(1)}
            for k, a in terms.items():
                d[node_col[k]] = d.get(node_col[k], Q(0)) - a
            m.add_row(d, op[1], op[1], tag)
            continue
        if t == "relu":
            k, b = op[1], op[2]
            L = None if lo[k] is None else lo[k] - b
            U = None if hi[k] is None else hi[k] - b
            if L is not None and L >= 0:
                c = node_col[i] = m.add_col(nm, max(Q(0), L), U, tag=tag)
                m.add_row({c: 1, node_col[k]: -1}, -b, -b, tag)
            elif U is not None and U <= 0:
                node_col[i] = m.add_col(nm, 0, 0, tag=tag)
            else:
                c = node_col[i] = m.add_col(nm, 0, U, tag=tag)
                m.add_row({c: 1, node_col[k]: -1}, -b, None, tag)             # y >= x - b
                if relax(i) or L is None or U is None:
                    if L is None or U is None:
                        if not relax(i):
                            raise ValueError(f"unbounded relu argument at node {i} ({name})")
                    else:                                                       # secant (valid upper hull)
                        s = U / (U - L)
                        m.add_row({c: 1, node_col[k]: -s}, None, s * (-b - L), tag)
                else:
                    dl = m.add_col(nm + "_d", 0, 1, "unit", integer, tag)
                    bins.append((dl, i, "relu"))
                    m.add_row({c: 1, dl: -U}, None, 0, tag)                     # y <= U d
                    m.add_row({c: 1, node_col[k]: -1, dl: -L}, None, -b - L, tag)  # y <= x - b - L (1 - d)
            continue
        # step / gate: indicator of the test on node k
        k, b, strict = op[1], op[2], op[3]
        lk, hk = lo[k], hi[k]
        dec = test_decided(-math.inf if lk is None else lk, math.inf if hk is None else hk, b, strict)
        if dec is None:
            if lk is None or hk is None:
                raise ValueError(f"unbounded test argument at node {i} ({name})")
            bt = b + eps if strict else b          # d = 1  ->  x >= bt
            bf = b if strict else b - eps          # d = 0  ->  x <= bf
            if t == "step":
                d = node_col[i] = m.add_col(nm, 0, 1, "unit", integer, tag)
            else:
                d = m.add_col(nm + "_d", 0, 1, "unit", integer, tag)
            bins.append((d, i, t))
            m.add_row({node_col[k]: 1, d: -(bt - lk)}, lk, None, tag)
            m.add_row({node_col[k]: 1, d: -(hk - bf)}, None, bf, tag)
        if t == "step":
            if dec is not None:
                node_col[i] = m.add_col(nm, int(dec), int(dec), "unit", tag=tag)
            continue
        x = op[4]
        if dec is True:
            c = node_col[i] = m.add_col(nm, lo[i], hi[i], tag=tag)
            m.add_row({c: 1, node_col[x]: -1}, 0, 0, tag)
        elif dec is False:
            node_col[i] = m.add_col(nm, 0, 0, tag=tag)
        else:
            xl, xh = lo[x], hi[x]
            if xl is None or xh is None:
                raise ValueError(f"unbounded gate value at node {i} ({name})")
            c = node_col[i] = m.add_col(nm, lo[i], hi[i], tag=tag)
            m.add_row({c: 1, d: -xh}, None, 0, tag)
            m.add_row({c: 1, d: -xl}, 0, None, tag)
            m.add_row({c: 1, node_col[x]: -1, d: -xl}, None, -xl, tag)
            m.add_row({c: 1, node_col[x]: -1, d: -xh}, -xh, None, tag)
    return node_col, bins


# ============================================================================================ problem

class Problem:
    """One case + one working pattern: bounds, analysis, and model builders."""

    def __init__(self, case: Case, pattern, kept_states, log=print):
        self.case = case
        self.pattern = tuple(pattern)
        self.prog, self.hs = case.households[self.pattern]
        self.kept = kept_states
        self.log = log
        self.starts, self.ends, self.j0 = year_layout(case)
        self.T = len(case.years)
        self.var_node = {op[1]: i for i, op in enumerate(self.prog.ops) if op[0] == "var"}
        home = case.home
        self.allowed = []
        for t, y in enumerate(case.years):
            if y["wages_tied"]:
                self.allowed.append([home] if self.pattern[t] else [s for s in kept_states if s != home])
            else:
                self.allowed.append(list(kept_states))
        self.feasible = all(self.allowed) and self._moves_feasible()
        self.lo = self.hi = None

    def _moves_feasible(self):
        # minimal moves needed: leave home in the first forced-away year, return for forced-home years
        need, here = 0, True
        for t in range(self.T):
            a = self.allowed[t]
            if here and self.case.home not in a:
                need, here = need + 1, False
            elif not here and a == [self.case.home]:
                need, here = need + 1, True
        return need <= self.case.max_moves

    # ------------------------------------------------------------------ bounds
    def min_floor(self, t):
        y = self.case.years[t]
        return min(y["spending"] * y["states"][s]["col"] for s in self.allowed[t])

    def derive_bounds(self, highspy=None, obbt_rounds=2, obbt_budget=300.0):
        n = len(self.prog.ops)
        lo, hi = [-INF] * n, [INF] * n
        for c in self.prog.cons:
            lo[c] = max(lo[c], 0.0)
        for t, h in enumerate(self.hs):
            lo[h["spend"]] = max(lo[h["spend"]], float(self.min_floor(t)))
        t0 = time.time()
        r = fbbt(self.prog, lo, hi)
        self.log(f"  FBBT: {r} rounds, {time.time() - t0:.2f}s; obj in [{lo[self.prog.obj]:.0f}, {hi[self.prog.obj]:.0f}]")
        if highspy is not None:
            targets = set()
            for op in self.prog.ops:
                if op[0] in ("relu", "step", "gate"):
                    targets.add(op[1])
                if op[0] == "gate":
                    targets.add(op[4])
            for h in self.hs:
                targets.update(h["inputs"])
            targets.add(self.prog.obj)
            targets = sorted(targets)
            for rnd in range(obbt_rounds):
                t0 = time.time()
                k = obbt(self.prog, lo, hi, self._relaxation, targets, highspy, obbt_budget)
                fbbt(self.prog, lo, hi)
                self.log(f"  OBBT round {rnd + 1}: {k} bounds tightened over {len(targets)} nodes in "
                         f"{time.time() - t0:.1f}s; obj in [{lo[self.prog.obj]:.0f}, {hi[self.prog.obj]:.0f}]")
        self.lo, self.hi = lo, hi
        self.Lq, self.Uq = round_bounds(lo, hi)

    def _relaxation(self, lo, hi):
        L, U = round_bounds(lo, hi)
        m = LinModel()
        # eps = 0: the closure of the strict tests, so the bounds hold for every legal plan (not only eps-ones)
        node_col, _ = encode_ops(m, self.prog, L, U, None, lambda i: False, Q(0), "hh", integer=False)
        for c in self.prog.cons:
            m.tighten(node_col[c], lb=0)
        for t, h in enumerate(self.hs):
            m.tighten(node_col[h["spend"]], lb=self.min_floor(t))
        m.obj = {node_col[self.prog.obj]: Q(1)}
        return m, node_col

    # ------------------------------------------------------------------ analysis
    def state_block_info(self, t, s):
        """(program, relax flags, node bounds) of the state-tax program of year t, state s on this pattern."""
        p = self.case.years[t]["states"][s]["program"]
        ins = self.hs[t]["inputs"]
        lo, hi = interval_forward(p, [self.lo[k] for k in ins], [self.hi[k] for k in ins])
        mono = monotonicity(p, {p.obj: 1}, lo, hi)
        return p, mono, lo, hi

    def household_relaxable(self):
        """Household relus whose every sink (objective, requirements, spending/tax rows) is provably non-increasing
        in the relu value: there the convex relaxation is exact."""
        seeds = {self.prog.obj: 1}
        for c in self.prog.cons:
            seeds[c] = _c(seeds.get(c, 0), 1)
        for t, h in enumerate(self.hs):
            seeds[h["tax_paid"]] = _c(seeds.get(h["tax_paid"], 0), 1)
            seeds[h["spend"]] = _c(seeds.get(h["spend"], 0), 1)
            for s in self.allowed[t]:
                p, mono, _, _ = self.state_block_info(t, s)
                for i, op in enumerate(p.ops):
                    if op[0] == "var" and mono[i] != 0:
                        k = h["inputs"][op[1]]
                        seeds[k] = _c(seeds.get(k, 0), None if mono[i] is None else -mono[i])
        g = monotonicity(self.prog, seeds, self.lo, self.hi)
        return {i for i, op in enumerate(self.prog.ops) if op[0] == "relu" and g[i] in (0, -1)}

    # ------------------------------------------------------------------ MILP
    def build(self, eps=EPS, upto_year=None, relax_household=None, integer=True):
        """MILP for years 0..upto_year (default: all, with terminal-wealth objective)."""
        case, prog, hs = self.case, self.prog, self.hs
        T = self.T if upto_year is None else upto_year + 1
        nlim = self.ends[T - 1]
        relaxable = relax_household if relax_household is not None else set()
        m = LinModel()
        node_col, bins = encode_ops(m, prog, self.Lq, self.Uq, None, lambda i: i in relaxable, eps, "hh",
                                    nlim=nlim, integer=integer)
        for c in prog.cons:
            if c < nlim:
                m.tighten(node_col[c], lb=0)
        home = case.home
        x = {}
        for t in range(T):
            for s in self.allowed[t]:
                x[t, s] = m.add_col(f"x_{t}_{s}", 0, 1, "unit", integer, ("x", t, s))
            m.add_row({x[t, s]: 1 for s in self.allowed[t]}, 1, 1, ("pick", t))
        mv = [m.add_col(f"m_{t}", 0, 1, "unit", False, ("m", t)) for t in range(T)]
        for t in range(T):
            prev = {home} if t == 0 else set(self.allowed[t - 1])
            for s in set(self.allowed[t]) | prev:
                d = {mv[t]: Q(1)}
                lo = Q(0)
                if (t, s) in x:
                    d[x[t, s]] = Q(-1)
                if t == 0:
                    lo = Q(-1) if s == home else Q(0)
                elif (t - 1, s) in x:
                    d[x[t - 1, s]] = d.get(x[t - 1, s], Q(0)) + 1
                m.add_row(d, lo, None, ("move", t, s))
        m.add_row({mv[t]: 1 for t in range(T)}, None, case.max_moves, ("moves",))
        for t in range(T):
            y = case.years[t]
            d = {node_col[hs[t]["spend"]]: Q(1), mv[t]: -y["move_cost"]}
            for s in self.allowed[t]:
                d[x[t, s]] = -y["spending"] * y["states"][s]["col"]
            m.add_row(d, 0, None, ("spend", t))
        # state tax blocks (shared per year and distinct program)
        blocks = {}
        block_of = {}
        sbins = []
        for t in range(T):
            ins = hs[t]["inputs"]
            for s in self.allowed[t]:
                p, mono, slo, shi = self.state_block_info(t, s)
                key = _prog_key(p)
                if (t, key) not in blocks:
                    op = p.ops[p.obj]
                    if op[0] == "lin" and not lin_terms(op) and op[1] == 0:
                        blocks[t, key] = None
                    else:
                        L, U = round_bounds(slo, shi)
                        tag = ("blk", t, len(blocks))
                        ncol, b2 = encode_ops(m, p, L, U, lambda j: node_col[ins[j]],
                                              lambda i: mono[i] in (0, 1), eps, tag, integer=integer,
                                              name=f"s{t}_{s}_")
                        sbins += [(c, i, k, t, s) for c, i, k in b2]
                        blocks[t, key] = (ncol[p.obj], U[p.obj], tag)
                block_of[t, s] = blocks[t, key]
                blk = blocks[t, key]
                if blk is None or blk[1] is None or blk[1] <= 0:
                    if blk is not None and blk[1] is None:
                        raise ValueError(f"unbounded state tax {s} {t}")
                    continue
                Lc, M, _ = blk
                m.add_row({node_col[hs[t]["tax_paid"]]: 1, Lc: -1, x[t, s]: -M}, -M, None, ("link", t, s))
        if upto_year is None:
            m.obj = {node_col[prog.obj]: Q(1)}
        self.built = dict(model=m, node_col=node_col, x=x, mv=mv, bins=bins, sbins=sbins, block_of=block_of,
                          T=T, eps=eps)
        return self.built

    # ------------------------------------------------------------------ solutions
    def chosen_states(self, vals, built=None):
        b = built or self.built
        out = []
        for t in range(b["T"]):
            best = max(self.allowed[t], key=lambda s: vals[b["x"][t, s]])
            out.append(best)
        return out

    def plan_from(self, vals, built=None, exact=False):
        b = built or self.built
        nc = b["node_col"]
        path = self.chosen_states(vals, b)
        years = []
        for t in range(b["T"]):
            y = {"state": path[t]}
            for idx, key in enumerate(VAR_ORDER):
                y[key] = vals[nc[self.var_node[self.j0[t] + idx]]]
            y["sell"] = [vals[nc[self.var_node[self.j0[t] + 9 + k]]] for k in range(self.case.lots0 + t)]
            years.append(y)
        return {"years": years}

    def int_fix(self, vals, built=None):
        b = built or self.built
        m = b["model"]
        return {j: Q(round(vals[j])) for j in range(m.ncols) if m.integer[j]}

    def polish_model(self, fix, built=None):
        """The LP left when integers are fixed; state-tax blocks of states not chosen are dropped."""
        b = built or self.built
        path = self.chosen_states(fix if isinstance(fix, list) else _dense(fix, b["model"].ncols), b)
        keep_blk = {b["block_of"][t, path[t]][2] for t in range(b["T"]) if b["block_of"][t, path[t]] is not None}

        def drop(tag):
            if not tag:
                return False
            if tag[0] == "blk":
                return tag not in keep_blk
            if tag[0] == "link":
                return tag[2] != path[tag[1]]
            return False
        return b["model"].restricted(fix, drop)


def _dense(fix, n):
    v = [0] * n
    for k, a in fix.items():
        v[k] = a
    return v


def _c(a, b):
    from leantax.search.analysis import _comb
    return _comb(a, b)


def _prog_key(p):
    from leantax.search.analysis import _opkey
    return (tuple(_opkey(o) for o in p.ops), p.obj)


# ============================================================================================ solvers

def solve_highs(lp_path, threads=None, time_limit=None, log_path=None, gap=1e-9, presolve=True):
    """HiGHS on the scaled LP file. With the tight tolerances used here, HiGHS presolve has been seen to declare a
    feasible model infeasible (a greedy prefix model with many fixed columns; SCIP and HiGHS without presolve both
    solved it), so an `Infeasible` verdict is re-checked once with presolve off."""
    import highspy
    h = highspy.Highs()
    if not presolve:
        h.setOptionValue("presolve", "off")
    h.setOptionValue("output_flag", log_path is not None)
    if log_path:
        h.setOptionValue("log_file", str(log_path))
        h.setOptionValue("log_to_console", False)
    if threads:
        for fn in ("resetGlobalScheduler", "resetThreadScheduler"):
            if hasattr(highspy.Highs, fn):
                getattr(highspy.Highs, fn)(True)
                break
        h.setOptionValue("threads", int(threads))
    if time_limit:
        h.setOptionValue("time_limit", float(time_limit))
    h.setOptionValue("mip_rel_gap", gap)
    h.setOptionValue("mip_abs_gap", 1e-7)
    h.setOptionValue("mip_feasibility_tolerance", 1e-9)
    h.setOptionValue("primal_feasibility_tolerance", 1e-9)
    h.setOptionValue("dual_feasibility_tolerance", 1e-9)
    if h.readModel(str(lp_path)) != highspy.HighsStatus.kOk:
        raise RuntimeError(f"HiGHS could not read {lp_path}")
    t0 = time.time()
    h.run()
    dt = time.time() - t0
    st = h.modelStatusToString(h.getModelStatus())
    info = h.getInfo()
    res = {"solver": "highs", "status": st, "time_s": dt}
    if presolve and h.getModelStatus() == highspy.HighsModelStatus.kInfeasible:
        r2 = solve_highs(lp_path, threads, time_limit, log_path, gap, presolve=False)
        r2["time_s"] += dt
        r2["note"] = "presolve reported infeasible; re-solved with presolve off"
        return r2
    if info.primal_solution_status >= 1 and h.getModelStatus() != highspy.HighsModelStatus.kInfeasible:
        names = h.getLp().col_names_
        vals = h.getSolution().col_value
        res.update(obj_k=info.objective_function_value, bound_k=info.mip_dual_bound, gap=info.mip_gap,
                   nodes=info.mip_node_count, values=dict(zip(names, vals)))
    return res


def solve_scip(lp_path, threads=None, time_limit=None, log_path=None, gap=1e-9):
    from pyscipopt import Model
    s = Model()
    s.hideOutput(True)
    if log_path:
        s.setLogfile(str(log_path))
    s.readProblem(str(lp_path))
    s.setParam("limits/gap", gap)
    s.setParam("limits/absgap", 1e-7)
    s.setParam("numerics/feastol", 1e-9)
    if time_limit:
        s.setParam("limits/time", float(time_limit))
    t0 = time.time()
    s.optimize()
    dt = time.time() - t0
    res = {"solver": "scip", "status": s.getStatus(), "time_s": dt}
    if s.getNSols() > 0:
        sol = s.getBestSol()
        res.update(obj_k=s.getObjVal(), bound_k=s.getDualbound(), gap=s.getGap(), nodes=s.getNNodes(),
                   values={v.name: s.getSolVal(sol, v) for v in s.getVars()})
    return res


def values_from(res, model: LinModel):
    S = [model.col_scale(j) for j in range(model.ncols)]
    v = res["values"]
    return [v.get(f"x{j}", 0.0) * S[j] for j in range(model.ncols)]


def soplex_exact(model: LinModel, soplex_bin, workdir, tag="polish"):
    """Solve an LP exactly with SoPlex (rational read + rational solve). Returns (info, values list of Q).
    Columns that appear in no row are not read by the LP parser; they get the point of their bounds nearest 0."""
    lp = Path(workdir) / f"{tag}.lp"
    sol = Path(workdir) / f"{tag}.sol"
    model.write_exact_lp(lp)
    if sol.exists():
        sol.unlink()
    cmd = [soplex_bin, "--readmode=1", "--solvemode=2", "-f0", "-o0", f"-X={sol}", str(lp)]
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True)
    dt = time.time() - t0
    (Path(workdir) / f"{tag}.soplex.log").write_text(p.stdout + p.stderr)
    status = None
    for line in p.stdout.splitlines():
        if line.startswith("SoPlex status"):
            status = line.split(":", 1)[1].strip()
    vals = [None] * model.ncols
    if sol.exists():
        for line in sol.read_text().splitlines():
            mm = re.match(r"^x(\d+)\s+(\S+)$", line.strip())
            if mm:
                vals[int(mm.group(1))] = Q(mm.group(2))
    used = set(model.obj)
    for d, _, _, _ in model.rows:
        used.update(d)
    for j in range(model.ncols):
        if vals[j] is None:
            lb, ub = model.lb[j], model.ub[j]
            if j not in used:
                v = Q(0)
                if lb is not None and v < lb:
                    v = lb
                if ub is not None and v > ub:
                    v = ub
                vals[j] = v
            else:
                vals[j] = Q(0)
    return {"status": status, "time_s": dt, "cmd": " ".join([Path(cmd[0]).name, *(c for c in cmd[1:] if c.startswith("--") or c[:2] in ("-f", "-o"))])}, vals


# ============================================================================================ driver

def patterns_of(case):
    return list(case.households.keys())


def solve_case(export_path, out_dir, soplex=None, threads=None, time_limit=None, scip=True, closure=True,
               obbt_rounds=2, log=print, no_reduction=False):
    import highspy
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    work = out / "work"
    work.mkdir(exist_ok=True)
    case = Case.load(export_path)
    if no_reduction:
        kept, dropped = list(case.states), {}
    else:
        kept, dropped = state_reduction(case)
    log(f"{case.name}: {len(case.states)} states, kept {len(kept)} after exact dominance: {kept}")
    results = []
    for pat in patterns_of(case):
        tag = "".join("W" if w else "n" for w in pat)
        pb = Problem(case, pat, kept, log)
        r = {"pattern": list(pat), "tag": tag}
        if not pb.feasible:
            log(f"[{tag}] infeasible pattern (moves/allowed states)")
            r["status"] = "infeasible-pattern"
            results.append(r)
            continue
        log(f"[{tag}] deriving bounds")
        t0 = time.time()
        pb.derive_bounds(highspy, obbt_rounds=obbt_rounds)
        r["bounds_time_s"] = time.time() - t0
        relaxable = pb.household_relaxable()
        log(f"[{tag}] household relus provably relaxable: {len(relaxable)}")
        for variant, eps in (("eps", EPS),) + ((("closure", Q(0)),) if closure else ()):
            b = pb.build(eps=eps, relax_household=relaxable)
            m = b["model"]
            nint = sum(m.integer)
            lp = work / f"milp_{tag}_{variant}.lp"
            m.write_float_lp(lp)
            log(f"[{tag}/{variant}] MILP: {m.ncols} cols ({nint} integer: {len(b['bins'])} household, "
                f"{len(b['sbins'])} state-block, {len(b['x'])} state choice), {len(m.rows)} rows")
            hr = solve_highs(lp, threads, time_limit, work / f"highs_{tag}_{variant}.log")
            log(f"[{tag}/{variant}] HiGHS {hr['status']} obj {hr.get('obj_k', float('nan')) * 1000:.4f} "
                f"bound {hr.get('bound_k', float('nan')) * 1000:.4f} gap {hr.get('gap')} in {hr['time_s']:.1f}s")
            rv = {"cols": m.ncols, "rows": len(m.rows), "integers": nint,
                  "household_binaries": len(b["bins"]), "state_block_binaries": len(b["sbins"]),
                  "state_choice_binaries": len(b["x"]),
                  "highs": {k: v for k, v in hr.items() if k != "values"}}
            if "values" in hr:
                rv["highs"]["obj_usd"] = hr["obj_k"] * 1000
                rv["highs"]["bound_usd"] = hr["bound_k"] * 1000
            if scip and variant == "eps":
                sr = solve_scip(lp, threads, time_limit, work / f"scip_{tag}_{variant}.log")
                log(f"[{tag}/{variant}] SCIP {sr['status']} obj {sr.get('obj_k', float('nan')) * 1000:.4f} "
                    f"in {sr['time_s']:.1f}s")
                rv["scip"] = {k: v for k, v in sr.items() if k != "values"}
                if "values" in sr:
                    rv["scip"]["obj_usd"] = sr["obj_k"] * 1000
                    rv["scip"]["bound_usd"] = sr["bound_k"] * 1000
            if variant == "eps" and "values" in hr:
                vals = values_from(hr, m)
                rv["path"] = pb.chosen_states(vals)
                r["_vals"] = vals
                r["_pb"] = pb
                r["_built"] = b
            r[variant] = rv
        results.append(r)
    # pick best pattern(s) and polish exactly
    cands = [r for r in results if "_vals" in r]
    if not cands:
        raise SystemExit("no feasible pattern")
    best_float = max(r["eps"]["highs"]["obj_usd"] for r in cands)
    polished = []
    for r in sorted(cands, key=lambda r: -r["eps"]["highs"]["obj_usd"]):
        if r["eps"]["highs"]["obj_usd"] < best_float - 1.0:
            continue
        pb, b, vals = r["_pb"], r["_built"], r["_vals"]
        fix = pb.int_fix(vals, b)
        lpm, mp = pb.polish_model(fix, b)
        pol = {"pattern": r["tag"]}
        if soplex and shutil.which(soplex) or (soplex and os.path.exists(soplex)):
            st, xv = soplex_exact(lpm, soplex, work, f"polish_{r['tag']}")
            pol.update(st)
            bad = lpm.check(xv)
            pol["exact_violations"] = bad[:20]
            full = [None] * b["model"].ncols
            for j in range(b["model"].ncols):
                full[j] = xv[mp[j]] if mp[j] >= 0 else Q(fix.get(j, 0))
            for j, v in fix.items():
                full[j] = v
            plan = pb.plan_from(full, b)
            wexact = lpm.objective(xv)
            pol["lp_objective"] = rat_str(wexact)
            pol["lp_objective_usd"] = float(wexact)
            log(f"[{r['tag']}] SoPlex {st['status']} exact LP objective {float(wexact):.6f} "
                f"({len(bad)} exact violations) in {st['time_s']:.1f}s")
        else:
            log(f"[{r['tag']}] SoPlex not available: plan from HiGHS floats (rounded to 1e-6), not exact")
            plan = pb.plan_from([Q(v).limit_denominator(10 ** 6) for v in vals], b)
            pol["status"] = "no-soplex"
        pol["plan"] = plan_json(plan)
        polished.append(pol)
    for r in results:
        for k in ("_vals", "_pb", "_built"):
            r.pop(k, None)
    return case, kept, dropped, results, polished


def plan_json(plan):
    def s(v):
        return rat_str(Q(v)) if not isinstance(v, str) else v
    return {"years": [{k: (s(v) if k not in ("state", "sell") else ([s(a) for a in v] if k == "sell" else v))
                       for k, v in y.items()} for y in plan["years"]]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("export")
    ap.add_argument("--out", required=True)
    ap.add_argument("--soplex", default=os.path.expanduser("~/opt/soplex/bin/soplex"))
    ap.add_argument("--threads", type=int, default=None)
    ap.add_argument("--time-limit", type=float, default=None)
    ap.add_argument("--no-scip", action="store_true")
    ap.add_argument("--no-closure", action="store_true")
    ap.add_argument("--obbt-rounds", type=int, default=2)
    ap.add_argument("--no-reduction", action="store_true", help="keep all 51 states (validates the dominance step)")
    a = ap.parse_args(argv)
    t0 = time.time()
    case, kept, dropped, results, polished = solve_case(
        a.export, a.out, a.soplex, a.threads, a.time_limit, not a.no_scip, not a.no_closure, a.obbt_rounds,
        no_reduction=a.no_reduction)
    out = Path(a.out)
    best = max((p for p in polished if "lp_objective" in p), key=lambda p: Q(p["lp_objective"]), default=None)
    if best is None:
        best = polished[0]
    (out / "best_plan.json").write_text(json.dumps(best["plan"], indent=1) + "\n")
    (out / "milp.json").write_text(json.dumps({
        "case": case.name, "kept_states": kept, "dominated_states": dropped, "patterns": results,
        "polish": [{k: v for k, v in p.items() if k != "plan"} for p in polished],
        "best_pattern": best["pattern"], "wall_s": time.time() - t0}, indent=1, default=str) + "\n")
    print(f"wrote {out / 'best_plan.json'} and {out / 'milp.json'} ({time.time() - t0:.1f}s)")


if __name__ == "__main__":
    main()
