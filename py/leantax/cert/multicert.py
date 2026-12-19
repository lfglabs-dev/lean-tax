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

import json
import os
import pickle
import sys
import time
from fractions import Fraction as Q
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from leantax.dsl import Case, rat_str, plan_to_json  # noqa: E402
from leantax.cert.leaf import LeafLP  # noqa: E402
from leantax.cert.cutcert import Context, LP, exact_max, OPT, INFEAS  # noqa: E402


def log(m):
    print(m, flush=True)


def save(ctx: Context, path):
    Path(path).write_bytes(pickle.dumps((ctx.lems, ctx.chain, ctx.bounds, ctx.stats, ctx.tri_done)))


def load(ctx: Context, path):
    ctx.lems, ctx.chain, ctx.bounds, ctx.stats, ctx.tri_done = pickle.loads(Path(path).read_bytes())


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


def close(ctx: Context, W: Q, on_path: bool, rounds, per_round, name):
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
            lp = LP(rows, {obj: Q(1)}, force_exact=True)     # HiGHS's infeasibility is not certified: exact solve
            if lp.status == INFEAS:
                raise RuntimeError(f"[{name}] infeasible LP without an exact Farkas certificate")
            log(f"  [{name}] HiGHS said infeasible, SoPlex finds LP {lp.value:.2f}")
        if lp.status != OPT:
            raise RuntimeError(f"[{name}] LP status {lp.status}")
        if lp.value < Wf - tol or (on_path and lp.value <= Wf + tol):
            res = exact_max(rows, {obj: Q(1)}, approx_ok=lp.value < Wf - tol)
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
    return bnc_split(ctx, W, on_path, lp, name, 0, rounds=6, per_round=per_round)


def bnc(ctx: Context, W: Q, on: bool, name, depth, rounds, per_round, min_gain=20.0, max_depth=40):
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
            lp = LP(rows, {obj: Q(1)}, force_exact=True)     # HiGHS's infeasibility is not certified: exact solve
            if lp.status == INFEAS:
                raise RuntimeError(f"[{name}] infeasible without a Farkas certificate")
            log(f"  {'  ' * depth}[{name}] HiGHS said infeasible, SoPlex finds LP {lp.value:.2f}")
        if lp.status != OPT:
            raise RuntimeError(f"[{name}] LP status {lp.status}")
        if lp.value < Wf - tol or (on and lp.value <= Wf + tol):
            res = exact_max(rows, {obj: Q(1)}, approx_ok=lp.value < Wf - tol)
            if res is not None and (res[0] == "farkas" or res[2] <= W):
                log(f"  {'  ' * depth}[{name}] closed at {lp.value:.2f} {ctx.stats} ({time.time() - t0:.0f}s)")
                return ctx.tree(ctx.leaf_of(res, nl))
            if on:                      # at W up to cut slack: zero-gap finish on the optimum's path
                fin = ctx.finish2(W, [], depth=0)
                if fin is not None:
                    log(f"  {'  ' * depth}[{name}] closed by finish {ctx.stats} ({time.time() - t0:.0f}s)")
                    return ctx.tree(fin)
        hist.append(lp.value)
        if rnd == rounds or (len(hist) >= 2 and hist[-2] - hist[-1] < min_gain):
            break
        if ctx.cut_round(lp.x, per_round) == 0:
            break
    return bnc_split(ctx, W, on, lp, name, depth, rounds, per_round, min_gain, max_depth)


def bnc_split(ctx, W, on, lp, name, depth, rounds, per_round, min_gain=20.0, max_depth=40):
    if depth >= max_depth:
        raise RuntimeError(f"[{name}] branch and cut too deep")
    viol = ctx.violated(lp.x)
    fixed = {(q[1], q[2]) for q, _ in ctx.facts if q[0] == "reg"}
    viol = [v for v in viol if (v[1], v[2]) not in fixed]
    if not viol:
        raise RuntimeError(f"[{name}] LP {lp.value:.2f} above W at a point consistent with every node")
    _, sp, i = viol[0]
    q = ("reg", sp, i)
    log(f"  {'  ' * depth}[{name}] LP {lp.value:.2f} (excess {lp.value - float(W):.2f}): split {sp}/{i}")
    opt = ctx.opt_side.get((sp, i)) if on else None
    kids = {}
    for side in (True, False):
        child = Context(ctx.case, [(q, side)] + list(ctx.facts), log=ctx.log, parent=ctx)
        if on:
            child.opt_vals, child.opt_side = ctx.opt_vals, ctx.opt_side
        kids[side] = bnc(child, W, on and side == opt, f"{name}/{sp}.{i}{'+' if side else '-'}", depth + 1,
                         rounds, per_round, min_gain, max_depth)
        for k, v in child.stats.items():
            if isinstance(v, int):
                ctx.stats[k] = ctx.stats.get(k, 0) + v
    return ctx.tree({"split": list(q), "yes": kids[True], "no": kids[False]})


def region(case, facts, parent, W, on_path, plan, a, name):
    leaf = LeafLP(case, facts)
    if leaf.empty:
        return {"leaf": "empty"}, None
    if leaf.too_many_moves:
        return {"leaf": "moves"}, None
    ctx = Context(case, facts, log=log, parent=parent)
    ctx.bounds_and_triangles()          # state-program relus of the years fixed here (household ones inherited)
    if on_path:
        ctx.set_optimum(plan)
    tree = close(ctx, W, on_path, a.rounds, a.per_round, name)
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


# ---------------------------------------------------------------- parallel subtrees (bc mode)
# Off-path subtrees are independent: each may run in a forked process (BC_PROCS of them at once, default 1 = no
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
    os.waitpid(pid, 0)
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
    ctx.bounds_and_triangles()
    if on:
        ctx.set_optimum(plan)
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
            lp = LP(rows, {obj: Q(1)}, force_exact=True)
            if lp.status == INFEAS:
                raise RuntimeError(f"[{name}] infeasible LP without an exact Farkas certificate")
            log(f"  [{name}] HiGHS said infeasible, SoPlex finds LP {lp.value:.2f}")
        if lp.status != OPT:
            raise RuntimeError(f"[{name}] LP status {lp.status}")
        if lp.value < Wf - tol or (on and lp.value <= Wf + tol):
            res = exact_max(rows, {obj: Q(1)}, approx_ok=lp.value < Wf - tol)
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
        ys_sg = [(t, singles_for(ctx, t)) for t in open_years(ctx)]
        added = ctx.state_cut_round(lp.x, [(t, sg) for t, sg in ys_sg if sg])
        added += ctx.cut_round(lp.x, a.per_round)
        if added == 0:
            break
    rows, obj = ctx.rows()
    lp = LP(rows, {obj: Q(1)})
    ctx.final_lp = lp.value if lp.status == OPT else None
    ys = open_years(ctx)
    if not ys:                          # one path: branch and cut on the nonlinear nodes
        log(f"  [{name}] path fixed, LP {lp.value:.2f}: branching on nodes")
        tree = bnc_split(ctx, W, on, lp, name, 0, rounds=6, per_round=a.per_round)
        stats[name] = dict(ctx.stats, lemmas=len(ctx.chain), result="bnc")
        return tree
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
    log(f"  [{name}] LP {lp.value:.2f}: split year {t} on {s}")
    stats[name] = dict(ctx.stats, lemmas=len(ctx.chain), result=f"split {t} {s}")
    yes, no = _bc_pair(case, q, facts, ctx, W, plan, a, f"{name}/{t}{s}", f"{name}/{t}!{s}", depth + 1, stats)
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
    ap.add_argument("--root-only", action="store_true", help="leave-home: build the root chain, save --cache, stop")
    ap.add_argument("--mode", choices=["leave-home", "bc"], default="leave-home")
    ap.add_argument("--min-gain", type=float, default=50.0, help="bc: branch when 2 rounds gain less")
    a = ap.parse_args()
    case = Case.load(a.export)
    plan = case.complete(json.loads(Path(a.plan).read_text()))
    res = case.evaluate(plan)
    if not res["legal"]:
        raise SystemExit(f"plan is not legal: {res['why']}")
    W = res["terminal_wealth"]
    t0 = time.time()
    path = [y["state"] for y in plan["years"]]
    if a.mode == "bc" or any(y["wages_tied"] for y in case.years):
        global _SLOTS
        nproc = int(os.environ.get("BC_PROCS", "1"))
        if nproc > 1:
            import multiprocessing as mp
            _SLOTS = mp.get_context("fork").BoundedSemaphore(nproc - 1)
        stats = {}
        tree = bc_node(case, [], None, W, plan, a, "root", 0, stats)
        out = {"W": rat_str(W), "W_usd": f"{float(W):.2f}",
               "states_needed": [[t, s] for t, s in states_needed(tree, case)],
               "plan": plan_to_json(plan), "path": path,
               "stats": {"nodes": stats, "seconds": round(time.time() - t0, 1)}, "tree": tree}
        Path(a.out).write_text(json.dumps(out))
        log(json.dumps({"W_usd": out["W_usd"], "seconds": out["stats"]["seconds"], "nodes": len(stats)}))
        return
    root = Context(case, [], log=log)
    if a.cache and Path(a.cache).exists():
        load(root, a.cache)
        log(f"root chain from cache: {root.stats}")
    else:
        root.bounds_and_triangles()
        log(f"root bounds and triangles: {root.stats} ({time.time() - t0:.0f}s)")
        root_cuts(root, a.root_rounds, a.per_round, a.root_min_gain)
        if a.cache:
            save(root, a.cache)
        log(f"root chain done: {root.stats} ({time.time() - t0:.0f}s)")
    if a.root_only:
        return
    inner, stats, needed = leave_home_tree(case, plan, W, root, a)
    tree = root.tree(inner)
    path = [y["state"] for y in plan["years"]]
    out = {"W": rat_str(W), "W_usd": f"{float(W):.2f}",
           "states_needed": [[t, s] for t, s in states_needed(tree, case)],
           "plan": plan_to_json(plan), "path": path,
           "stats": {"root": dict(root.stats, lemmas=len(root.chain)), "regions": stats,
                     "seconds": round(time.time() - t0, 1)},
           "tree": tree}
    Path(a.out).write_text(json.dumps(out))
    log(json.dumps({"W_usd": out["W_usd"], **out["stats"]}))


if __name__ == "__main__":
    main()
