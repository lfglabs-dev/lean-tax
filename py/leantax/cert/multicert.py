"""Optimality certificates for scenarios where the household may move (max_moves ≥ 1).

Tree shape (all splits are on state membership `("mem", t, bit)`; LP leaves carry the lemmas in scope):

    root lemma chain (household program only: bounds, triangle rows, lift-and-project cuts)
      └─ split: home in year 0?
           no  → region "left home in year 0"        local lemmas, then a leaf (or finishing splits)
           yes → split: home in year 1?
                   no  → region "left home in year 1" ...
                   yes → ...
                          └─ home every year          local lemmas, then a leaf

In a region, the years still open have every state possible: the checker then uses the cheapest
cost-of-living multiplier and no state tax (a relaxation), and a move cost only where a move is forced.
Regions that do not contain the optimum must close strictly below W*; the optimum's region closes at W*
(cut rounds, then `finish2` on the optimum's path). Root lemmas are proved once and stay in scope below.

The household program must be the same in every region (wages not tied to residence, or tied only in years
the splits fix first); scenarios with wages tied to residence add the wage-pattern splits before the root
chain (see `pattern_splits`).
"""
from __future__ import annotations

import hashlib
import json
import os
import pickle
import sys
import time
from fractions import Fraction as Q
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from leantax.dsl import Case, VAR_ORDER, rat_str, plan_to_json  # noqa: E402
from leantax.cert.leaf import LeafLP  # noqa: E402
from leantax.cert.cutcert import Context, LP, exact_max, exact_tie, least_violation, soplex_solve, INF, OPT, INFEAS  # noqa: E402


def log(m):
    print(m, flush=True)


# ------------------------------------------------------------------------------------------------ checkpoints
# With --checkpoint DIR, every finished subtree and every chain that is about to branch is saved, so a build that
# stops can be started again and only redoes the nodes that were in progress. A file's name hashes the run, the lemmas
# in scope (subtrees refer to them by number) and the facts of the node. A saved tree bounds its region by the W of the
# run that made it, so a later run for a better plan (larger W) reuses it.
_CKPT = None       # (directory, run key)
_PRIOR, _START = 0.0, time.time()


def open_checkpoint(d: Path, export: bytes, plan, W):
    """The run key: the stored one if it is for the same case and a W no larger than this one, else a new one."""
    global _CKPT, _PRIOR
    d.mkdir(parents=True, exist_ok=True)
    case, run = hashlib.sha256(export).hexdigest(), d / "run.json"
    old = json.loads(run.read_text()) if run.exists() else None
    if old and old["case"] == case and Q(old["W"]) <= W:
        key = old["key"]
    else:
        key = hashlib.sha256(export + json.dumps(plan_to_json(plan)).encode()).hexdigest()
    run.write_text(json.dumps({"case": case, "W": rat_str(W), "key": key}))
    _CKPT = d, key
    spent = d / "seconds"
    if old and old.get("key") == key and spent.exists():
        _PRIOR = float(spent.read_text() or 0)


_BETTER = None     # where to write a plan better than W, if the search left one


def exact_gaps(ctx, x):
    """Undecided nodes whose value at the exact LP point x is not the model's, largest gap first."""
    fixed = {(q[1], q[2]) for q, _ in ctx.facts if q[0] == "reg"}
    out = []
    for sp, i, op, v, k in ctx.items:
        xk = x.get(k, Q(0))
        true = max(Q(0), xk - op[2]) if op[0] == "relu" else Q(int(xk > op[2] if op[3] else xk >= op[2]))
        if x.get(v, Q(0)) != true and (sp, i) not in fixed:
            out.append((abs(x.get(v, Q(0)) - true), sp, i))
    return [g[1:] for g in sorted(out, reverse=True)]


def strong_branch(ctx, cands, W, limit=40):
    """The candidate split whose two sides have the lowest LP bounds (a side at or below W, or infeasible, counts as
    W): the most violated node often does not move the bound at all. None if HiGHS does not solve the node's LP."""
    rows, obj = ctx.rows()
    lp = LP(rows, {obj: Q(1)})
    if lp.status != OPT or lp.soplex:
        return None
    h, Wf, n = lp.h, float(W), len(rows)
    h.setOptionValue("time_limit", h.getRunTime() + 60.0)
    basis = h.getBasis()

    def side_bound(q, side):
        new = [r for rid, r in ctx.rows([(q, side)])[0].items() if rows.get(rid) != r]
        if any(k not in lp.cols for terms, _, _ in new for k, _ in terms):
            return lp.value
        for terms, rhs, eq in new:
            acc = {}
            for k, a in terms:
                acc[lp.cols[k]] = acc.get(lp.cols[k], 0.0) + float(a)
            h.addRow(float(rhs) if eq else -INF, float(rhs), len(acc), np.array(list(acc), dtype=np.int32),
                     np.array(list(acc.values())))
        h.run()
        st = h.getModelStatus()
        v = Wf if st == INFEAS else max(Wf, -h.getInfo().objective_function_value) if st == OPT else lp.value
        h.deleteRows(len(new), np.arange(n, n + len(new), dtype=np.int32))
        h.setBasis(basis)
        return v

    best = None
    for c in cands[:limit]:
        a = side_bound(("reg", *c), True)
        b = side_bound(("reg", *c), False)
        score = (round(max(a, b), 4), round(min(a, b), 4))
        if best is None or score < best[0]:
            best = score, c
            strong_branch.bounds = [round(v - Wf, 2) for v in (a, b)]
        if score[0] <= Wf:
            break
    return best[1]


def better_plan(ctx, x, W, name):
    """x: exact optimum of a region's LP where every node has the model's value. If it is a legal plan worth more than W
    (the search's plan was not exactly optimal, for example by rounding at a bracket edge), save that plan."""
    if any(s is None for s in ctx.leaf.only):
        return
    amounts = {op[1]: x.get(i, Q(0)) for i, op in enumerate(ctx.prog.ops) if op[0] == "var"}
    years, j = [], 0
    for t, s in enumerate(ctx.leaf.only):
        n = ctx.case.lot_count(t)
        y = {k: amounts.get(j + i, Q(0)) for i, k in enumerate(VAR_ORDER)}
        j += len(VAR_ORDER)
        years.append({"state": s, **y, "sell": [amounts.get(j + i, Q(0)) for i in range(n)]})
        j += n
    plan = {"years": years}
    res = ctx.case.evaluate(plan)
    if not res["legal"] or res["terminal_wealth"] <= W:
        log(f"  [{name}] no better plan there: {res['why'] or float(res['terminal_wealth'] - W)}")
        return
    log(f"  [{name}] better plan: W + {float(res['terminal_wealth'] - W):.3e}")
    if _BETTER:
        Path(_BETTER).write_text(json.dumps(plan_to_json(plan), indent=1) + "\n")


def seal(ctx):
    """Hash of the lemmas in scope; call when the chain is final."""
    ctx.digest = hashlib.sha256(repr(ctx.lems).encode()).hexdigest() if _CKPT else ""


def ckpt_file(parent, facts, kind):
    if _CKPT is None:
        return None
    key = f"{_CKPT[1]}|{parent.digest if parent is not None else ''}|{facts!r}|{kind}"
    return _CKPT[0] / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.{kind}"


def ckpt_load(f):
    return pickle.loads(f.read_bytes()) if f is not None and f.exists() else None


def seconds():
    """Building time so far, earlier runs of a resumed build included (up to their last saved part)."""
    return round(_PRIOR + time.time() - _START, 1)


def ckpt_save(f, obj):
    if f is not None:
        (_CKPT[0] / "seconds").write_text(str(seconds()))
        tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
        tmp.write_bytes(pickle.dumps(obj))
        os.replace(tmp, f)


def chain_state(ctx):
    return ctx.lems, ctx.chain, ctx.bounds, ctx.stats, ctx.tri_done


def set_chain_state(ctx, st):
    ctx.lems, ctx.chain, ctx.bounds, ctx.stats, ctx.tri_done = st


def root_cuts(ctx: Context, rounds, per_round, min_gain):
    """Cut rounds on a context whose LP cannot reach W* (a relaxation of several regions): stop when a round
    gains less than min_gain dollars."""
    prev = None
    t0 = time.time()
    for rnd in range(rounds):
        rows, obj = ctx.rows()
        lp = LP(rows, {obj: Q(1)})
        if lp.status != OPT:
            raise RuntimeError(f"root LP status {lp.status}")
        log(f"  root round {rnd}: LP {lp.value:.2f} {ctx.stats} ({time.time() - t0:.0f}s)")
        if prev is not None and prev - lp.value < min_gain:
            break
        prev = lp.value
        if ctx.cut_round(lp.x, per_round) == 0:
            break


def close(ctx: Context, W: Q, on_path: bool, rounds, per_round, name, save_to=None):
    """Local lemmas and final tree of a region. Off the optimum's path the LP must end strictly below W;
    on it, at W (then exactly, by `finish2`)."""
    t0 = time.time()
    Wf = float(W)
    tol = 1e-6 * max(1.0, abs(Wf))
    for rnd in range(rounds):
        rows, obj = ctx.rows()
        lp = LP(rows, {obj: Q(1)})
        nl = len(ctx.lems)
        if lp.status == INFEAS:
            res = exact_max(rows, {obj: Q(1)})
            if res is not None and res[0] == "farkas":
                log(f"  [{name}] infeasible after {rnd} rounds")
                return ctx.tree(ctx.leaf_of(res, nl))
            if res is not None and res[2] <= W:
                log(f"  [{name}] HiGHS said infeasible; exact bound {float(res[2]):.2f} closes it")
                return ctx.tree(ctx.leaf_of(res, nl))
            lp = LP(rows, {obj: Q(1)}, force_exact=True)     # HiGHS is not certified: exact solve
            if lp.status != OPT:        # infeasible, or too hard for SoPlex
                log(f"  [{name}] no exact answer: branching")
                lp = least_violation(rows)
                break
            log(f"  [{name}] HiGHS said infeasible, SoPlex finds LP {lp.value:.2f}")
        if lp.status != OPT:
            raise RuntimeError(f"[{name}] LP status {lp.status}")
        if lp.value <= Wf + tol:
            res = exact_tie(rows, {obj: Q(1)}, W, approx_ok=lp.value < Wf - tol)
            if res is not None and (res[0] == "farkas" or res[2] <= W):
                log(f"  [{name}] closed after {rnd} rounds at {lp.value:.2f} ({W - res[2] if res[0] == 'bound' else 'farkas'}"
                    f" below W) {ctx.stats} ({time.time() - t0:.0f}s)")
                return ctx.tree(ctx.leaf_of(res, nl))
            if on_path:
                log(f"  [{name}] LP at W after {rnd} rounds: finishing by splits")
                fin = ctx.finish2(W, [], depth=0)
                if fin is not None:
                    log(f"  [{name}] closed by splits {ctx.stats} ({time.time() - t0:.0f}s)")
                    return ctx.tree(fin)
                raise RuntimeError(f"[{name}] finish failed")
        log(f"  [{name}] round {rnd}: LP {lp.value:.2f} excess {lp.value - Wf:.2f} {ctx.stats} "
            f"({time.time() - t0:.0f}s)")
        if ctx.cut_round(lp.x, per_round) == 0:
            # one more try further down the violation order before giving up on cuts
            if ctx.cut_round(lp.x, per_round, max_tries=10 ** 6) == 0:
                break
    # cuts stalled above W: branch and cut on the nonlinear nodes, these lemmas in scope
    log(f"  [{name}] cuts stalled at {lp.value:.2f}: branching {ctx.stats}")
    return bnc_split(ctx, W, on_path, lp.value, lp.x, name, 0, 6, per_round, save_to=save_to)


def bnc(ctx: Context, parent: Context, W: Q, on: bool, name, depth, *a):
    """`bnc_node`, or its saved result."""
    f = ckpt_file(parent, ctx.facts, "bnc")
    saved = ckpt_load(f)
    if saved is not None:
        tree, ctx.stats = saved
        log(f"  {'  ' * depth}[{name}] from checkpoint")
        return tree
    g = ckpt_file(parent, ctx.facts, "bncchain")
    part = ckpt_load(g)
    if part is not None:            # its cuts are done: go straight to the split
        st, value, x, q = part
        set_chain_state(ctx, st)
        tree = bnc_split(ctx, W, on, value, x, name, depth, *a, q=q)
    else:
        tree = bnc_node(ctx, W, on, name, depth, *a, save_to=g)
    ckpt_save(f, (tree, ctx.stats))
    return tree


def bnc_node(ctx: Context, W: Q, on: bool, name, depth, rounds, per_round, min_gain=20.0, max_depth=400, save_to=None):
    """Branch and cut inside a context whose state choices are settled enough: local cut rounds, then a split
    on the most violated relu/step node. `on`: the optimum lies in this node's region (it must close at W)."""
    t0 = time.time()
    Wf = float(W)
    tol = 1e-6 * max(1.0, abs(Wf))
    hist = []
    lp = None
    for rnd in range(rounds + 1):
        rows, obj = ctx.rows()
        lp = LP(rows, {obj: Q(1)})
        nl = len(ctx.lems)
        if lp.status == INFEAS:
            res = exact_max(rows, {obj: Q(1)})
            if res is not None and res[0] == "farkas":
                return ctx.tree(ctx.leaf_of(res, nl))
            lp = LP(rows, {obj: Q(1)}, force_exact=True)     # HiGHS is not certified: exact solve
            if lp.status != OPT:        # infeasible, or too hard for SoPlex
                log(f"  {'  ' * depth}[{name}] no exact answer: branching")
                lp = least_violation(rows)
                break
            log(f"  {'  ' * depth}[{name}] HiGHS said infeasible, SoPlex finds LP {lp.value:.2f}")
        if lp.status != OPT:
            raise RuntimeError(f"[{name}] LP status {lp.status}")
        if lp.value <= Wf + tol:       # a region beside the optimum can tie with it: decide exactly
            res = exact_tie(rows, {obj: Q(1)}, W, approx_ok=lp.value < Wf - tol)
            if res is not None and (res[0] == "farkas" or res[2] <= W):
                log(f"  {'  ' * depth}[{name}] closed at {lp.value:.2f} {ctx.stats} ({time.time() - t0:.0f}s)")
                return ctx.tree(ctx.leaf_of(res, nl))
            if res is not None:
                log(f"  {'  ' * depth}[{name}] exact bound is W + {float(res[2] - W):.3e}")
            if on:                      # at W up to cut slack: zero-gap finish on the optimum's path
                fin = ctx.finish2(W, [], depth=0)
                if fin is not None:
                    log(f"  {'  ' * depth}[{name}] closed by finish {ctx.stats} ({time.time() - t0:.0f}s)")
                    return ctx.tree(fin)
        hist.append(lp.value)
        if lp.value <= Wf + tol:        # a tie: cuts cannot settle it, deciding more nodes does
            break
        if rnd == rounds or (len(hist) >= 2 and hist[-2] - hist[-1] < min_gain):
            break
        if ctx.cut_round(lp.x, per_round) == 0:
            break
    return bnc_split(ctx, W, on, lp.value, lp.x, name, depth, rounds, per_round, min_gain, max_depth, save_to=save_to)


def bnc_split(ctx, W, on, value, x, name, depth, rounds, per_round, min_gain=20.0, max_depth=400, q=None, save_to=None):
    if depth >= max_depth:
        raise RuntimeError(f"[{name}] branch and cut too deep")
    if q is None:
        fixed = {(q[1], q[2]) for q, _ in ctx.facts if q[0] == "reg"}
        cands = [v[1:] for v in ctx.violated(x)]
        if value == float("inf"):       # no LP point (infeasible, not certified): any node still open will do
            cands += [it[:2] for it in ctx.items]
        cands = [v for v in cands if v not in fixed]
        if not cands:                   # consistent up to rounding: look at the exact point
            rows, obj = ctx.rows()
            _, _, xq = soplex_solve(rows, {obj: Q(1)}, primal=True, timeout=900)
            if xq is not None:
                cands = exact_gaps(ctx, xq)
                if not cands:
                    better_plan(ctx, xq, W, name)
        if not cands:
            raise RuntimeError(f"[{name}] LP {value:.2f} above W at a point consistent with every node")
        t0 = time.time()
        pick = strong_branch(ctx, cands, W) if len(cands) > 1 and value != float("inf") else None
        if pick:
            log(f"  {'  ' * depth}[{name}] best of {len(cands)} splits {pick}, sides {strong_branch.bounds}"
                f" ({time.time() - t0:.0f}s)")
        q = ("reg", *(pick or cands[0]))
        ckpt_save(save_to, (chain_state(ctx), value, x, q))
    seal(ctx)
    _, sp, i = q
    log(f"  {'  ' * depth}[{name}] LP {value:.2f} (excess {value - float(W):.2f}): split {sp}/{i}")
    opt = ctx.opt_side.get((sp, i)) if on else None

    def solve(side):
        child = Context(ctx.case, [(q, side)] + list(ctx.facts), log=ctx.log, parent=ctx)
        if on:
            child.opt_vals, child.opt_side = ctx.opt_vals, ctx.opt_side
        tree = bnc(child, ctx, W, on and side == opt, f"{name}/{sp}.{i}{'+' if side else '-'}", depth + 1,
                   rounds, per_round, min_gain, max_depth)
        return tree, child.stats

    other = _spawn(solve, False)        # in a forked process when a slot is free
    yes, st_yes = solve(True)
    no, st_no = _join(other)
    for k, v in (*st_yes.items(), *st_no.items()):
        if isinstance(v, int):
            ctx.stats[k] = ctx.stats.get(k, 0) + v
    return ctx.tree({"split": list(q), "yes": yes, "no": no})


def region(case, facts, parent, W, on_path, plan, a, name):
    leaf = LeafLP(case, facts)
    if leaf.empty:
        return {"leaf": "empty"}, None
    if leaf.too_many_moves:
        return {"leaf": "moves"}, None
    ctx = Context(case, facts, log=log, parent=parent)
    f = ckpt_file(parent, facts, "region")
    saved = ckpt_load(f)
    if saved is not None:
        tree, st = saved
        set_chain_state(ctx, st)
        log(f"  [{name}] from checkpoint")
        return tree, ctx
    g = ckpt_file(parent, facts, "regionchain")
    part = ckpt_load(g)
    if part is not None:
        set_chain_state(ctx, part[0])
    else:
        ctx.bounds_and_triangles()      # state-program relus of the years fixed here (household ones inherited)
    if on_path:
        ctx.set_optimum(plan)
    if part is not None:                # its cuts are done: go straight to the split
        tree = bnc_split(ctx, W, on_path, part[1], part[2], name, 0, 6, a.per_round, q=part[3])
    else:
        tree = close(ctx, W, on_path, a.rounds, a.per_round, name, save_to=g)
    ckpt_save(f, (tree, chain_state(ctx)))
    return tree, ctx


def leave_home_tree(case: Case, plan, W, root: Context, a):
    """Splits 'home in year t?' for t = 0, 1, ...; each 'no' is a region, and 'home every year' is the last."""
    path = [y["state"] for y in plan["years"]]
    home, T = case.home, len(case.years)
    bit = 1 << case.states.index(home)
    stats, needed = {}, set()

    def run(facts, on, name):
        tree, ctx = region(case, facts, root, W, on, plan, a, name)
        if ctx is not None:
            stats[name] = dict(ctx.stats, lemmas=len(ctx.chain))
            needed.update((t, s) for t, s in enumerate(ctx.leaf.only) if s is not None)
        return tree

    def rec(t, facts):
        if t == T:
            return run(facts, path == [home] * T, f"{home}x{T}")
        q = ("mem", t, bit)
        on = path[:t] == [home] * t and path[t] != home
        no = run([(q, False)] + facts, on, f"{home}x{t}-leave")
        yes = rec(t + 1, [(q, True)] + facts)
        return {"split": list(q), "yes": yes, "no": no}

    return rec(0, []), stats, sorted(needed)


# ---------------------------------------------------------------------------------------------- branch and cut
def zero_tax(case: Case, t, s):
    """The state's program for year t has the constant 0 as its objective (no tax whatever the income)."""
    p = case.years[t]["states"][s]["program"]
    op = p.ops[p.obj]
    return op[0] == "lin" and op[1] == 0 and all(a == 0 for _, a in op[2])


def singles_for(ctx: Context, t):
    """States of year t that get their own term in the state-choice disjunction: the previous year's state (if
    known: staying there costs no move) and every taxed state cheaper to live in than the cheapest tax-free one.
    The rest's relaxation (cheapest cost of living, no tax) is then exactly that tax-free state."""
    case = ctx.case
    idx = {s: n for n, s in enumerate(case.states)}
    mask = ctx.leaf.masks[t]
    inm = [s for s in case.states if (mask >> idx[s]) & 1]
    col = {s: case.years[t]["states"][s]["col"] for s in inm}
    zt = [s for s in inm if zero_tax(case, t, s)]
    cstar = min((col[s] for s in zt), default=None)
    cheap = sorted((s for s in inm if s not in zt and (cstar is None or col[s] < cstar)), key=lambda s: col[s])
    prev = case.home if t == 0 else ctx.leaf.only[t - 1]
    out = [prev] if prev in inm else []
    return out + [s for s in cheap if s != prev]


def open_years(ctx: Context):
    return [t for t in range(len(ctx.case.years)) if ctx.leaf.only[t] is None]


def on_path(case, facts, path):
    lf = LeafLP(case, facts)
    idx = {s: n for n, s in enumerate(case.states)}
    return all((lf.masks[t] >> idx[s]) & 1 for t, s in enumerate(path))


# ---------------------------------------------------------------- parallel subtrees
# The two sides of a split are independent: each may run in a forked process (BC_PROCS of them at once, default 1 = no
# forking). A child writes (tree, stats) to a temporary file; the parent joins it after its own branch.
_SLOTS = None


def _spawn(fn, *args):
    import pickle
    import tempfile
    if _SLOTS is None or not _SLOTS.acquire(block=False):
        return ("done", fn(*args))
    fd, out = tempfile.mkstemp(prefix="bc_", suffix=".pkl")
    os.close(fd)
    pid = os.fork()
    if pid == 0:                      # child: compute, save, give the slot back, exit without cleanup
        code = 0
        try:
            res = ("ok", fn(*args))
        except BaseException as e:    # noqa: BLE001
            res, code = ("err", repr(e)), 1
        try:
            with open(out, "wb") as fh:
                pickle.dump(res, fh)
        finally:
            _SLOTS.release()
            os._exit(code)
    return ("proc", pid, out)


def _join(h):
    import pickle
    if h[0] == "done":
        return h[1]
    _, pid, out = h
    _SLOTS.release()                  # this process only waits now: let another one run
    os.waitpid(pid, 0)
    _SLOTS.acquire()
    with open(out, "rb") as fh:
        st, res = pickle.load(fh)
    os.unlink(out)
    if st != "ok":
        raise RuntimeError(f"subtree process failed: {res}")
    return res


def _bc_sub(case, facts, parent, W, plan, a, name, depth):
    st = {}
    return bc_node(case, facts, parent, W, plan, a, name, depth, st), st


def _bc_pair(case, q, facts, parent, W, plan, a, name_yes, name_no, depth, stats):
    """yes and no subtrees of a split; the off-path one (or `no`) may run in a forked process."""
    path = [y["state"] for y in plan["years"]]
    yes_f, no_f = [(q, True)] + facts, [(q, False)] + facts
    first_no = on_path(case, yes_f, path) or not on_path(case, no_f, path)
    if first_no:     # fork `no`, compute `yes` here
        h = _spawn(_bc_sub, case, no_f, parent, W, plan, a, name_no, depth)
        yes = bc_node(case, yes_f, parent, W, plan, a, name_yes, depth, stats)
        no, st = _join(h)
    else:
        h = _spawn(_bc_sub, case, yes_f, parent, W, plan, a, name_yes, depth)
        no = bc_node(case, no_f, parent, W, plan, a, name_no, depth, stats)
        yes, st = _join(h)
    stats.update(st)
    return yes, no


def bc_node(case, facts, parent, W, plan, a, name, depth, stats):
    """`bc_tree`, or its saved result."""
    f = ckpt_file(parent, facts, "bc")
    saved = ckpt_load(f)
    if saved is None:
        st = {}
        saved = bc_tree(case, facts, parent, W, plan, a, name, depth, st), st
        ckpt_save(f, saved)
    else:
        log(f"  [{name}] from checkpoint")
    stats.update(saved[1])
    return saved[0]


def bc_tree(case, facts, parent, W, plan, a, name, depth, stats):
    """Branch and cut over the state choices. Returns a tree (the local lemma chain wraps whatever follows)."""
    path = [y["state"] for y in plan["years"]]
    leaf = LeafLP(case, facts)
    if leaf.empty:
        return {"leaf": "empty"}
    if leaf.too_many_moves:
        return {"leaf": "moves"}
    idx = {s: n for n, s in enumerate(case.states)}
    if leaf.working is None:            # wage pattern not fixed yet: home or not in the first such year
        t = next(t for t, y in enumerate(case.years)
                 if y["wages_tied"] and leaf.masks[t] != 1 << idx[case.home] and leaf.masks[t] & (1 << idx[case.home]))
        q = ("mem", t, 1 << idx[case.home])
        yes, no = _bc_pair(case, q, facts, parent, W, plan, a, f"{name}/{t}{case.home}", f"{name}/{t}!{case.home}",
                           depth + 1, stats)
        return {"split": list(q), "yes": yes, "no": no}
    if parent is not None and parent.leaf.working != leaf.working:
        parent = None
    on = on_path(case, facts, path)
    ctx = Context(case, facts, log=log, parent=parent)
    t0 = time.time()
    g = ckpt_file(parent, facts, "bcchain")
    part = ckpt_load(g)
    if part is not None:
        set_chain_state(ctx, part[0])
    else:
        ctx.bounds_and_triangles()
    if on:
        ctx.set_optimum(plan)
    if part is not None:                # its cuts are done: go straight to the split
        _, ctx.final_lp, value, x, q = part
        return bc_branch(ctx, W, on, plan, a, name, depth, stats, value, x, q)
    Wf = float(W)
    tol = 1e-6 * max(1.0, abs(Wf))
    hist = []
    for rnd in range(a.rounds):
        rows, obj = ctx.rows()
        lp = LP(rows, {obj: Q(1)})
        nl = len(ctx.lems)
        if lp.status == INFEAS:
            res = exact_max(rows, {obj: Q(1)})
            if res is not None and res[0] == "farkas":
                stats[name] = dict(ctx.stats, lemmas=len(ctx.chain), result="infeasible")
                return ctx.tree(ctx.leaf_of(res, nl))
            lp = LP(rows, {obj: Q(1)}, force_exact=True)     # HiGHS is not certified: exact solve
            if lp.status != OPT:        # infeasible, or too hard for SoPlex
                log(f"  [{name}] no exact answer: branching")
                break
            log(f"  [{name}] HiGHS said infeasible, SoPlex finds LP {lp.value:.2f}")
        if lp.status != OPT:
            raise RuntimeError(f"[{name}] LP status {lp.status}")
        if lp.value <= Wf + tol:
            res = exact_tie(rows, {obj: Q(1)}, W, approx_ok=lp.value < Wf - tol)
            if res is not None and (res[0] == "farkas" or res[2] <= W):
                log(f"  [{name}] closed after {rnd} rounds at {lp.value:.2f} {ctx.stats} ({time.time() - t0:.0f}s)")
                stats[name] = dict(ctx.stats, lemmas=len(ctx.chain), result="leaf")
                return ctx.tree(ctx.leaf_of(res, nl))
            if on and not open_years(ctx):
                break
        hist.append(lp.value)
        log(f"  [{name}] round {rnd}: LP {lp.value:.2f} excess {lp.value - Wf:.2f} {ctx.stats} "
            f"({time.time() - t0:.0f}s)")
        if len(hist) >= 3 and hist[-3] - hist[-1] < a.min_gain:
            break
        if (rnd == 0 and parent is not None and getattr(parent, "final_lp", None) is not None
                and abs(lp.value - parent.final_lp) < 0.005 and open_years(ctx)):
            # the split did not move the LP point: the parent's cut search at this same point found nothing
            # more, so branch again at once (a chain of destination exclusions costs seconds per node, not minutes)
            break
        pending = open_years(ctx)
        if on and pending and a.branch_within is not None and lp.value - Wf < a.branch_within:
            break                       # on the optimal path and close to W*: branch now instead of cutting further
        ys_sg = [(t, singles_for(ctx, t)) for t in pending]
        added = ctx.state_cut_round(lp.x, [(t, sg) for t, sg in ys_sg if sg])
        added += ctx.cut_round(lp.x, a.per_round)
        if added == 0:
            break
    rows, obj = ctx.rows()
    lp = LP(rows, {obj: Q(1)})
    ctx.final_lp = lp.value if lp.status == OPT else None
    if lp.status != OPT:
        lp = least_violation(rows)
    ys = open_years(ctx)
    if not ys:                          # one path: branch and cut on the nonlinear nodes
        ckpt_save(g, (chain_state(ctx), ctx.final_lp, lp.value, lp.x, None))
        return bc_branch(ctx, W, on, plan, a, name, depth, stats, lp.value, lp.x, None)
    t = ys[0]
    prev = case.home if t == 0 else ctx.leaf.only[t - 1]
    if on:
        s = path[t]
    elif prev is not None and (ctx.leaf.masks[t] >> idx[prev]) & 1:
        # stay or move: the LP mixes staying (no move cost) with moving (no tax / cheaper living); fixing that
        # first is what lowers the bound. Excluding destinations one by one does not, while staying is open.
        s = prev
    else:                               # a move this year: the state this LP point would pick
        hs = case.households[ctx.leaf.working][1]
        ins = [Q(lp.x.get(m, 0.0)).limit_denominator(10 ** 6) for m in hs[t]["inputs"]]
        y = case.years[t]
        cands = [s for s in case.states if (ctx.leaf.masks[t] >> idx[s]) & 1]
        s = min(cands, key=lambda s: y["states"][s]["col"] * y["spending"] + case.liability(t, s, ins))
    q = ("mem", t, 1 << idx[s])
    ckpt_save(g, (chain_state(ctx), ctx.final_lp, lp.value, lp.x, q))
    return bc_branch(ctx, W, on, plan, a, name, depth, stats, lp.value, lp.x, q)


def bc_branch(ctx, W, on, plan, a, name, depth, stats, value, x, q):
    """The split of a node whose chain is final: on a state choice q, or (q None: one path) on nonlinear nodes."""
    case = ctx.case
    if q is None:
        log(f"  [{name}] path fixed, LP {value:.2f}: branching on nodes")
        tree = bnc_split(ctx, W, on, value, x, name, 0, 6, a.per_round)
        stats[name] = dict(ctx.stats, lemmas=len(ctx.chain), result="bnc")
        return tree
    seal(ctx)
    t = q[1]
    s = next(s for n, s in enumerate(case.states) if q[2] == 1 << n)
    log(f"  [{name}] LP {value:.2f}: split year {t} on {s}")
    stats[name] = dict(ctx.stats, lemmas=len(ctx.chain), result=f"split {t} {s}")
    yes, no = _bc_pair(case, q, ctx.facts, ctx, W, plan, a, f"{name}/{t}{s}", f"{name}/{t}!{s}", depth + 1, stats)
    return ctx.tree({"split": list(q), "yes": yes, "no": no})


def states_needed(tree, case, facts=()):
    """(year, state) pairs whose program some LP leaf uses (years with one possible state at that leaf)."""
    out = set()

    def walk(t, facts):
        if "split" in t:
            q = tuple(t["split"])
            walk(t["yes"], [(q, True)] + facts)
            walk(t["no"], [(q, False)] + facts)
        elif "lemma" in t:
            walk(t["proof"], facts)
            walk(t["then"], facts)
        elif t.get("leaf") == "lp":
            lf = LeafLP(case, facts)
            for y, s in enumerate(lf.only):
                if s is not None:
                    out.add((y, s))
    walk(tree, list(facts))
    return sorted(out)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("export")
    ap.add_argument("plan")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--rounds", type=int, default=60)
    ap.add_argument("--per-round", type=int, default=40)
    ap.add_argument("--root-rounds", type=int, default=30)
    ap.add_argument("--root-min-gain", type=float, default=100.0)
    ap.add_argument("--cache", default=None, help="pickle of the root chain")
    ap.add_argument("--checkpoint", metavar="DIR", default=None,
                    help="save finished parts here; the same command then resumes instead of starting over")
    ap.add_argument("--root-only", action="store_true", help="leave-home: build the root chain, save --cache, stop")
    ap.add_argument("--mode", choices=["leave-home", "bc"], default="leave-home")
    ap.add_argument("--min-gain", type=float, default=50.0, help="bc: branch when 2 rounds gain less")
    ap.add_argument("--branch-within", type=float, default=None, metavar="USD",
                    help="bc: on the optimal path, branch as soon as the LP bound is within USD of W* "
                         "(default: keep cutting while cuts are found)")
    a = ap.parse_args()
    sys.setrecursionlimit(100_000)         # a certificate nests one level per lemma and per split
    case = Case.load(a.export)
    plan = case.complete(json.loads(Path(a.plan).read_text()))
    res = case.evaluate(plan)
    if not res["legal"]:
        raise SystemExit(f"plan is not legal: {res['why']}")
    W = res["terminal_wealth"]
    t0 = time.time()
    path = [y["state"] for y in plan["years"]]
    if a.checkpoint:
        open_checkpoint(Path(a.checkpoint), Path(a.export).read_bytes(), plan, W)
        a.cache = a.cache or str(_CKPT[0] / f"{_CKPT[1][:32]}.root")
    global _BETTER
    _BETTER = a.out + ".better.json"
    global _SLOTS
    nproc = int(os.environ.get("BC_PROCS", "1"))
    if nproc > 1:
        import multiprocessing as mp
        _SLOTS = mp.get_context("fork").Semaphore(nproc - 1)
    if a.mode == "bc" or any(y["wages_tied"] for y in case.years):
        stats = {}
        tree = bc_node(case, [], None, W, plan, a, "root", 0, stats)
        out = {"W": rat_str(W), "W_usd": f"{float(W):.2f}",
               "states_needed": [[t, s] for t, s in states_needed(tree, case)],
               "plan": plan_to_json(plan), "path": path,
               "stats": {"nodes": stats, "seconds": seconds()}, "tree": tree}
        Path(a.out).write_text(json.dumps(out))
        log(json.dumps({"W_usd": out["W_usd"], "seconds": out["stats"]["seconds"], "nodes": len(stats)}))
        return
    root = Context(case, [], log=log)
    if a.cache and Path(a.cache).exists():
        set_chain_state(root, ckpt_load(Path(a.cache)))
        log(f"root chain from cache: {root.stats}")
    else:
        root.bounds_and_triangles()
        log(f"root bounds and triangles: {root.stats} ({time.time() - t0:.0f}s)")
        root_cuts(root, a.root_rounds, a.per_round, a.root_min_gain)
        if a.cache:
            ckpt_save(Path(a.cache), chain_state(root))
        log(f"root chain done: {root.stats} ({time.time() - t0:.0f}s)")
    if a.root_only:
        return
    seal(root)
    inner, stats, needed = leave_home_tree(case, plan, W, root, a)
    tree = root.tree(inner)
    path = [y["state"] for y in plan["years"]]
    out = {"W": rat_str(W), "W_usd": f"{float(W):.2f}",
           "states_needed": [[t, s] for t, s in states_needed(tree, case)],
           "plan": plan_to_json(plan), "path": path,
           "stats": {"root": dict(root.stats, lemmas=len(root.chain)), "regions": stats,
                     "seconds": seconds()},
           "tree": tree}
    Path(a.out).write_text(json.dumps(out))
    log(json.dumps({"W_usd": out["W_usd"], **out["stats"]}))


if __name__ == "__main__":
    main()
