"""Non-triviality table: the proved optimum W* vs the greedy baselines and Owl, with the time each step took.

    python3 audit/nontrivial.py            # -> evidence/baselines/nontrivial.md, evidence/baselines/nontrivial.json

Reads only files already produced: scenarios/<sc>/ (search, greedy plans and their lean-tax evaluations,
certificate.json.gz for the certificate builder stats), evidence/proof/build.log (Lean kernel check times),
evidence/owl/results.json (Owl on free_1_move), evidence/timing/timing.json (builder wall times, when recorded).
"""
from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCEN = [("stay_ca", "StayCa"), ("free_1_move", "Free1Move"), ("high_gain_shock", "HighGainShock"),
        ("multi_move_col", "MultiMoveCol")]


def load(p: Path):
    return json.loads(p.read_text()) if p.exists() else None


def count_lemmas(tree) -> int:
    n, st = 0, [tree]
    while st:
        x = st.pop()
        if isinstance(x, dict):
            n += "lemma" in x and "proof" in x
            st.extend(v for v in x.values() if isinstance(v, (dict, list)))
        elif isinstance(x, list):
            st.extend(v for v in x if isinstance(v, (dict, list)))
    return n


def usd(x):
    return f"{float(x):,.2f}" if x is not None else "—"


def main():
    rows = []
    lean_t = {}
    # kernel-check time of each certificate: the `BUILD TIME <Name> <s> s` lines that audit/proof_integrity.sh
    # writes to evidence/proof/build.log (a clean build; the model is built first and is not counted)
    log = ROOT / "evidence/proof/build.log"
    for m in re.finditer(r"BUILD TIME (\w+) (\d+) s", log.read_text() if log.exists() else ""):
        lean_t[m.group(1)] = int(m.group(2))
    timing = load(ROOT / "evidence/timing/timing.json") or {}
    for sc, name in SCEN:
        d = ROOT / "scenarios" / sc
        summ = load(d / "search/summary.json") or {}
        W = float((load(d / "search/eval.json") or {}).get("terminal_wealth_usd", "nan"))
        g = {k: load(d / f"baselines/greedy_{k}.eval.json") for k in ("rule", "myopic")}
        gw = {k: (float(v["terminal_wealth_usd"]) if v and v.get("legal") else None) for k, v in g.items()}
        best_g = max((v for v in gw.values() if v is not None), default=None)
        cert = json.load(gzip.open(d / "certificate.json.gz"))
        evaluation = load(d / "search/eval.json")
        if (not cert or not evaluation["legal"] or cert["W"] != evaluation["terminal_wealth"]
                or cert["plan"] != load(d / "plan.json") or name not in lean_t):
            raise SystemExit(f"{sc}: missing or stale proof evidence, refusing to publish W*")
        cst = dict(cert.get("stats", {}))
        if cert and not cst.get("lemmas"):
            cst["lemmas"] = count_lemmas(cert["tree"])
        rows.append({
            "scenario": sc, "W_star": W, "path": (load(d / "search/eval.json") or {}).get("years") and
            [y.get("state") for y in load(d / "search/eval.json")["years"]],
            "greedy_rule": gw["rule"], "greedy_myopic": gw["myopic"],
            "gap_best_greedy": None if best_g is None else W - best_g,
            "gap_best_greedy_pct": None if best_g is None else 100 * (W - best_g) / W,
            "kept_states": summ.get("kept_states"),
            "search_s": summ.get("milp_wall_s"), "highs_s": summ.get("highs_time_total_s"),
            "scip_s": summ.get("scip_time_total_s"),
            "cert_s": (timing[sc]["seconds"] if isinstance(timing.get(sc), dict) else timing.get(sc, cst.get("seconds"))),
            "cert_note": timing[sc].get("note") if isinstance(timing.get(sc), dict) else None,
            "cert_lemmas": cst.get("lemmas"),
            "lean_s": lean_t.get(name),
        })
    owl = load(ROOT / "evidence/owl/results.json")
    out = {"scenarios": rows}
    lines = ["# Non-triviality: proved optimum vs greedy baselines and Owl", "",
             "W* is the terminal wealth proved optimal in Lean. Greedy baselines (`py/leantax/search/greedy.py`):",
             "`greedy_rule` = rule of thumb (move once to the lowest-tax state if the savings beat the move cost; cover",
             "cash from lots, then IRAs, then Roths; no conversions); `greedy_myopic` = each year minimizes that year's",
             "taxes and costs with no regard for later years. All values are `lean-tax eval` on the same case.", "",
             "| Scenario | W* (USD) | greedy_rule | greedy_myopic | W* − best greedy (% of W*) | Search (HiGHS + SCIP) | Certificate builder | Lean kernel check |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        gap = "—" if r["gap_best_greedy"] is None else f"{usd(r['gap_best_greedy'])} ({r['gap_best_greedy_pct']:.1f}%)"
        lines.append(f"| {r['scenario']} | {usd(r['W_star'])} | {usd(r['greedy_rule'])} | {usd(r['greedy_myopic'])} "
                     f"| {gap} | {r['search_s'] or 0:.1f} s | "
                     f"{'—' if r['cert_s'] is None else format(float(r['cert_s']), '.0f') + ' s'} "
                     f"({r['cert_lemmas'] or '—'} lemmas) | {'—' if r['lean_s'] is None else str(r['lean_s']) + ' s'} |")
    if owl:
        res = {x["id"]: x for x in owl["results"]}
        W1 = owl["references"]["W_star_free_1_move"]["usd"]
        lines += ["", "## Owl on free_1_move (out of process, `evidence/owl/README.md`)", "",
                  "All raw translations failed legality checks. See the repair log in [results.json](../owl/results.json).", "",
                  "| Owl run | Owl solve | Repaired wealth | Gap to W* |", "|---|---|---|---|"]
        for k, label in [("owl_ca6__CA", "Owl in CA (its base location)"),
                         ("owl_fl6__FL", "Owl re-solved as a FL resident (+$20k move)"),
                         ("owl_fl6_bnb__FL", "same, Owl's exact-MILP option"),
                         ("owl_fl6_pin__FL", "Owl as a FL resident, with its last two conversion years pinned at the cap (Owl's own override)")]:
            x = res.get(k)
            if not x:
                continue
            repaired = x["repaired"]
            if not repaired["legal"] or W1 != next(r["W_star"] for r in rows if r["scenario"] == "free_1_move"):
                raise SystemExit(f"{k}: invalid repaired plan or stale Owl reference")
            tw = repaired["terminal_wealth_usd"]
            lines.append(f"| {label} | {x.get('owl_solve_wall_s')} s | {usd(tw)} | "
                         f"{usd(repaired['gap_to_W_star_usd'])} ({repaired['gap_to_W_star_pct']:.2f}%) |")
        for dg in owl.get("diagnostics", []):
            if dg["id"] == "owl_fl6__FL.repaired.swap2030_31":
                w = next(r["W_star"] for r in rows if r["scenario"] == "free_1_move")
                lines.append(f"| Owl's FL plan, its 2030–31 IRA withdrawals turned into conversions (our diagnostic) | — | "
                             f"{usd(dg['terminal_wealth_usd'])} | {usd(dg['gap_to_W_star_usd'])} ({100 * dg['gap_to_W_star_usd'] / w:.2f}%) |")
        sw = owl.get("owl_location_sweep") or {}
        if sw:
            lines.append(f"| Owl looped over all one-move options ({sw.get('candidates', 301)} solves) | "
                         f"{sw.get('wall_s_total', '—')} s | best = the FL row | |")
        lines += ["", "Owl's own rule forbids conversions in the last two years of its plan. The last two rows relax it and come within about",
                  "0.1% of W*."]
        out["owl"] = {"W_star": W1}
    lines += ["", "Timing notes: search times are wall clock on the Boat VM (16 vCPU), certificate builder times are",
              "the builder's own wall clock (below), and Lean kernel times are the clean `lake build` of each certificate in",
              "evidence/proof/build.log (12 parts in two batches of 6)."]
    notes = [f"- {r['scenario']}: {r['cert_note']}" for r in rows if r.get("cert_note")]
    if notes:
        lines += ["", "Certificate builder timings (`evidence/timing/timing.json`):", *notes]
    (ROOT / "evidence/baselines").mkdir(parents=True, exist_ok=True)
    (ROOT / "evidence/baselines/nontrivial.md").write_text("\n".join(lines) + "\n")
    (ROOT / "evidence/baselines/nontrivial.json").write_text(json.dumps(out, indent=1) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
