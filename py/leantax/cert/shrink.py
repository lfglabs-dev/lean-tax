"""Make a certificate smaller: drop the lemmas nothing uses, and shorten the multipliers of each leaf.

    python3 py/leantax/cert/shrink.py <case.export.json> <cert.cut.json> [-o out] [--procs N]

Exact LP duals are fractions with hundreds of digits, but most leaves have some slack (a cut's right-hand side is rounded
up, a region off the optimum's path closes well below W). For each leaf: round the multipliers to a few bits, repair the
combination exactly (`absorb`), and keep the result if the bound it gives is still good enough and the leaf got shorter.
Leaves without slack keep their exact duals. W and the splits do not change. Like the rest of this folder it is
not trusted: the Lean checker reads the result.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
from fractions import Fraction as Q
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from leantax.dsl import Case, rat  # noqa: E402
from leantax.cert.cutcert import absorb  # noqa: E402
from leantax.cert.leaf import LeafLP  # noqa: E402
from leantax.cert.solve import leaf_json, verify_target  # noqa: E402

BITS = (16, 24, 32, 40, 48, 64, 80, 104, 128, 192)


def leaf_mu(x, nlems):
    """Inverse of `leaf_json`."""
    mu = {("house", i, kind): rat(m) for i, (kind, m) in x["house"]}
    mu.update({("state", t, i, kind): rat(m) for t, v in x["states"] for i, (kind, m) in v})
    for name, key in (("cons", "cons"), ("floors", "floor"), ("taxes", "tax")):
        mu.update({(key, i): rat(m) for i, m in x[name]})
    mu.update({("lem", nlems - 1 - j): rat(m) for j, m in x["lems"]})
    return mu


def shorten(case, facts, lems, goal, x):
    """A shorter leaf proving goal = (terms, rhs), or None for the objective (terms None); or x itself."""
    rows, obj = LeafLP(case, facts).rows()
    for j, (terms, rhs) in enumerate(lems):
        rows[("lem", j)] = (terms, rhs, False)
    terms, rhs = goal
    c = rat(x["c"])
    target = {} if c == 0 else {obj: Q(1)} if terms is None else {}
    if c != 0 and terms is not None:
        for k, a in terms:
            target[k] = target.get(k, Q(0)) + a
    mu = leaf_mu(x, len(lems))
    if c not in (0, 1):
        return x
    ok = (lambda b: b < 0) if c == 0 else (lambda b: b <= rhs)
    assert ok(verify_target(rows, target, mu)), "the input leaf does not check"
    best, size = x, len(json.dumps(x))
    for bits in BITS:
        short = {r: Q(round(m * 2 ** bits), 2 ** bits) for r, m in mu.items()}
        fixed = absorb(rows, {r: m for r, m in short.items() if m != 0}, target)
        if fixed is None:
            continue
        try:
            b = verify_target(rows, target, fixed)
        except ValueError:
            continue
        if ok(b):
            y = leaf_json(fixed, c=c, nlems=len(lems))
            if len(json.dumps(y)) < size:
                best = y
            break
    return best


_JOBS = _CASE = None


def _work(n):
    return n, shorten(_CASE, *_JOBS[n][0])


def prune(tree):
    """(tree without the lemmas that no later leaf in their scope uses, number dropped)."""
    dropped = 0

    def used(x, n):         # leaves: positions (newest lemma = 0) -> creation numbers; returns the numbers used below
        nonlocal dropped
        if "split" in x:
            x["yes"], a = used(x["yes"], n)
            x["no"], b = used(x["no"], n)
            return x, a | b
        if "lemma" in x:
            x["then"], a = used(x["then"], n + 1)
            if n not in a:
                dropped += 1
                return x["then"], a
            x["proof"], b = used(x["proof"], n)
            x["n"] = n
            a.discard(n)
            return x, a | b
        if x.get("leaf") == "lp":
            x["lems"] = [[n - 1 - j, m] for j, m in x["lems"]]
            return x, {j for j, _ in x["lems"]}
        return x, set()

    def renumber(x, new, n):        # new: creation number -> its number among the n lemmas kept so far
        if "split" in x:
            renumber(x["yes"], new, n)
            renumber(x["no"], new, n)
        elif "lemma" in x:
            renumber(x["proof"], new, n)
            renumber(x["then"], {**new, x.pop("n"): n}, n + 1)
        elif x.get("leaf") == "lp":
            x["lems"] = sorted([n - 1 - new[j], m] for j, m in x["lems"])

    tree, _ = used(tree, 0)
    renumber(tree, {}, 0)
    return tree, dropped


def collect(tree, W):
    """[((facts, lemmas in scope, goal, leaf), set the new leaf)] for every LP leaf."""
    out, stack = [], [(tree, None, None, (), [], (None, W))]
    while stack:
        x, box, key, facts, lems, goal = stack.pop()
        if "split" in x:
            q = tuple(x["split"])
            for side in ("yes", "no"):
                stack.append((x[side], x, side, ((q, side == "yes"), *facts), lems, goal))
        elif "lemma" in x:
            row = ([(k, rat(a)) for k, a in x["lemma"]], rat(x["d"]))
            stack.append((x["proof"], x, "proof", facts, lems, row))
            stack.append((x["then"], x, "then", facts, lems + [row], goal))
        elif x.get("leaf") == "lp":
            out.append(((facts, lems, goal, x), (box, key)))
    return out


def main():
    global _JOBS, _CASE
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export")
    ap.add_argument("cert")
    ap.add_argument("-o", "--out", help="default: rewrite <cert>")
    ap.add_argument("--procs", type=int, default=os.cpu_count())
    a = ap.parse_args()
    sys.setrecursionlimit(100_000)
    _CASE = Case.load(a.export)
    cert = json.loads(Path(a.cert).read_text())
    before = os.path.getsize(a.cert)
    cert["tree"], dropped = prune(cert["tree"])
    _JOBS = collect(cert["tree"], rat(cert["W"]))
    kept = 0
    with mp.get_context("fork").Pool(a.procs) as pool:
        for n, y in pool.imap_unordered(_work, range(len(_JOBS)), chunksize=4):
            (_, _, _, x), (box, key) = _JOBS[n]
            kept += y == x
            if box is None:
                cert["tree"] = y
            else:
                box[key] = y
    cert["tree"], more = prune(cert["tree"])
    out = Path(a.out or a.cert)
    out.write_text(json.dumps(cert))
    print(f"{dropped + more} unused lemmas dropped; {len(_JOBS)} leaves, {kept} kept exact; {before / 1e6:.1f} MB -> {out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
