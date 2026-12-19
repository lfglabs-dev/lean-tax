"""Summaries for `run_all.sh`: .work/search/<sc>/summary.json and .work/search/README.md.

    python3 -I py/leantax/search/report.py .work/search [scenario ...]
"""
from __future__ import annotations

import json
import sys
from fractions import Fraction as Q
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from leantax.dsl import Case, rat  # noqa: E402
from leantax.search.analysis import year_layout  # noqa: E402

ALL = ["stay_ca", "free_1_move", "multi_move_col", "high_gain_shock"]


def load(p):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else None


def usd(x):
    return None if x is None else f"{float(x):,.2f}"


def plan_facts(case: Case, plan_in):
    full = case.complete(plan_in)
    ev = case.evaluate(full)
    vals = ev["values"]
    labels = dict(ev["labels"])
    prog = case.households[case.working([y["state"] for y in full["years"]])][0]
    starts, ends, _ = year_layout(case)
    years = []
    prev = case.home
    for t, y in enumerate(full["years"]):
        yr = case.years[t]["year"]
        steps = [i for i in range(starts[t], ends[t]) if prog.ops[i][0] == "step"]
        tier = sum(int(vals[i]) for i in steps) if steps else None
        g = lambda n: float(vals[labels[f"{yr}.{n}"]]) if f"{yr}.{n}" in labels else None
        years.append({
            "year": yr, "state": y["state"], "moved": y["state"] != prev,
            "conv": float(y["conv"]), "wira": float(y["wiraJack"] + y["wiraJill"]),
            "wroth": float(y["wrothJack"] + y["wrothJill"]), "whsa": float(y["whsaJack"] + y["whsaJill"]),
            "sell": float(sum(y["sell"], Q(0))), "spending": float(y["spending"]),
            "state_tax": float(y["stateTaxPaid"]), "agi": g("agi"), "fed_income_tax": g("fed_income_tax"),
            "niit": g("niit"), "medicare": g("medicare"), "irmaa_tier": tier,
            "irmaa_lag_magi_year": yr - 2 if steps else None, "deposit": g("deposit")})
        prev = y["state"]
    return {"legal_python": ev["legal"], "tw_python": ev["terminal_wealth"], "years": years}


def summarize(runs: Path, sc: str):
    d = runs / sc
    caseinp = load(d / "case.json") or {}
    milp = load(d / "milp.json")
    ev = load(d / "eval.json")
    s = {"scenario": sc,
         "states_sha256": (d / "states.sha256").read_text().strip() if (d / "states.sha256").exists() else None,
         "lean_tax_sha256": (d / "lean-tax.sha256").read_text().strip() if (d / "lean-tax.sha256").exists() else None,
         "compile_mode": (d / "compile.mode").read_text().strip() if (d / "compile.mode").exists() else None,
         "placeholder_states": caseinp.get("_missing_states"),
         "max_moves": caseinp.get("maxMoves")}
    if ev:
        s["lean_eval"] = {"legal": ev["legal"], "terminal_wealth": ev["terminal_wealth"],
                          "terminal_wealth_usd": ev["terminal_wealth_usd"], "moves": ev["moves"]}
    if milp:
        pats = milp["patterns"]
        best = next((p for p in pats if p["tag"] == milp["best_pattern"]), None)
        s["kept_states"] = milp["kept_states"]
        s["dominated_states"] = len(milp["dominated_states"])
        s["milp_wall_s"] = milp["wall_s"]
        s["patterns"] = []
        for p in pats:
            e = p.get("eps", {})
            row = {"pattern": p["tag"], "status": p.get("status", "solved")}
            if e:
                h, c = e.get("highs", {}), e.get("scip", {})
                row.update(size=f"{e['cols']} cols / {e['rows']} rows / {e['integers']} int",
                           highs_obj_usd=h.get("obj_usd"), highs_bound_usd=h.get("bound_usd"),
                           highs_gap=h.get("gap"), highs_time_s=h.get("time_s"), highs_status=h.get("status"),
                           scip_obj_usd=c.get("obj_usd"), scip_time_s=c.get("time_s"), scip_status=c.get("status"),
                           path=e.get("path"))
                cl = p.get("closure", {}).get("highs", {})
                row.update(closure_ub_usd=cl.get("bound_usd"), closure_obj_usd=cl.get("obj_usd"))
            s["patterns"].append(row)
        solved = [r for r in s["patterns"] if r.get("highs_obj_usd") is not None]
        s["highs_time_total_s"] = sum(r["highs_time_s"] for r in solved)
        s["scip_time_total_s"] = sum(r["scip_time_s"] or 0 for r in solved)
        s["milp_obj_usd"] = max(r["highs_obj_usd"] for r in solved)
        s["milp_bound_usd"] = max(r["highs_bound_usd"] for r in solved)
        s["scip_obj_usd"] = max((r["scip_obj_usd"] for r in solved if r["scip_obj_usd"] is not None), default=None)
        s["closure_ub_usd"] = max((r["closure_ub_usd"] for r in solved if r["closure_ub_usd"] is not None),
                                  default=None)
        pol = next((p for p in milp["polish"] if p["pattern"] == milp["best_pattern"]), None)
        if pol:
            s["polish"] = {k: pol.get(k) for k in ("status", "time_s", "lp_objective", "lp_objective_usd",
                                                   "exact_violations")}
        if ev and pol and pol.get("lp_objective"):
            s["polish"]["equals_lean"] = Q(pol["lp_objective"]) == rat(ev["terminal_wealth"])
            s["milp_minus_lean_usd"] = s["milp_obj_usd"] - float(rat(ev["terminal_wealth"]))
        exp = d / "case.export.json"
        if (d / "best_plan.json").exists() and exp.exists():
            case = Case.load(exp)
            f = plan_facts(case, load(d / "best_plan.json"))
            s["plan"] = f["years"]
            s["path"] = [y["state"] for y in f["years"]]
    bc = load(d / "bounds_check.json")
    if bc:
        s["bounds_check"] = [{"plan": Path(r["plan"]).name, "legal": r["legal"],
                              "household_out_of_bounds": len(r["household_out_of_bounds"]),
                              "state_block_out_of_bounds": len(r["state_block_out_of_bounds"])} for r in bc]
    for g in ("rule", "myopic"):
        ge = load(d / f"greedy_{g}.eval.json")
        gi = load(d / f"greedy_{g}.info.json")
        if ge:
            r = {"legal": ge["legal"], "terminal_wealth": ge["terminal_wealth"],
                 "terminal_wealth_usd": ge["terminal_wealth_usd"],
                 "path": [y["state"] for y in ge["years"]]}
            if gi:
                r["info"] = {k: v for k, v in gi.items() if k not in ("python_why",)}
            if ev:
                gap = rat(ev["terminal_wealth"]) - rat(ge["terminal_wealth"])
                r["gap_usd"] = float(gap)
                r["gap_pct"] = float(gap / rat(ev["terminal_wealth"]) * 100)
            s[f"greedy_{g}"] = r
    (d / "summary.json").write_text(json.dumps(s, indent=1, default=str) + "\n")
    return s


def fmt_t(x):
    return "-" if x is None else f"{x:.1f}s"


def readme(runs: Path, sums):
    L = ["# Search results (untrusted MILP search, Lean-verified plans)", ""]
    shas = {s.get("states_sha256") for s in sums}
    L.append(f"State-law snapshot: sha256 of `cat inputs/law/2026/states/*.json` = `{', '.join(sorted(x for x in shas if x))}`; "
             f"`lean-tax` binary sha256 `{', '.join(sorted({s.get('lean_tax_sha256') or '?' for s in sums}))[:16]}…`.")
    ph = sorted({x for s in sums for x in (s.get("placeholder_states") or [])})
    L.append(f"Placeholder (no-tax) states: {', '.join(ph) if ph else 'none'}. "
             f"Case compiler: {', '.join(sorted({s.get('compile_mode') or '?' for s in sums}))}.")
    L += ["", "W* is `terminal_wealth` from `lean-tax eval` on `best_plan.json` (legal: true). MILP = HiGHS objective "
          "of the best working pattern (eps model: strict tests use a 1-cent margin, so every MILP point is legal); "
          "closure UB = HiGHS bound with eps = 0 (relaxes the open side of every strict test, an upper bound on "
          "sup TW); polish = exact SoPlex LP with the integers fixed. Times are summed over working patterns.", ""]
    L.append("| scenario | W* (Lean) | path | MILP (HiGHS) | MILP − Lean | HiGHS time | SCIP obj | SCIP time | "
             "closure UB | polish = Lean | rule of thumb | myopic | gap rule / myopic |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for s in sums:
        le = s.get("lean_eval", {})
        gr, gm = s.get("greedy_rule", {}), s.get("greedy_myopic", {})
        path = s.get("path") or []
        comp = []
        for st in path:
            if not comp or comp[-1][0] != st:
                comp.append([st, 1])
            else:
                comp[-1][1] += 1
        ps = "→".join(f"{a}×{n}" for a, n in comp)
        dl = s.get("milp_minus_lean_usd")
        L.append("| {} | {} {} | {} | {} | {} | {} | {} | {} | {} | {} | {}{} | {}{} | {} / {} |".format(
            s["scenario"], usd(le.get("terminal_wealth_usd")), "" if le.get("legal") else "(ILLEGAL)", ps,
            usd(s.get("milp_obj_usd")), "-" if dl is None else f"{dl:.1e}",
            fmt_t(s.get("highs_time_total_s")), usd(s.get("scip_obj_usd")),
            fmt_t(s.get("scip_time_total_s")), usd(s.get("closure_ub_usd")),
            (s.get("polish") or {}).get("equals_lean"),
            usd(gr.get("terminal_wealth_usd")), "" if gr.get("legal", True) else " (ILLEGAL)",
            usd(gm.get("terminal_wealth_usd")), "" if gm.get("legal", True) else " (ILLEGAL)",
            f"{gr.get('gap_pct', float('nan')):.2f}%", f"{gm.get('gap_pct', float('nan')):.2f}%"))
    L += ["", "Exact W* (rational):", ""]
    for s in sums:
        le = s.get("lean_eval", {})
        L.append(f"- `{s['scenario']}`: `{le.get('terminal_wealth')}`")
    L += ["", "Per-year decisions of each optimal plan are in `<scenario>/summary.json` (`plan`), the plan itself in "
          "`<scenario>/best_plan.json`, the Lean report in `<scenario>/eval.json`.", ""]
    notes = runs / "notes.md"
    if notes.exists():
        L += [notes.read_text().rstrip(), ""]
    L += ["## Rerun", "", "```bash",
          "# everything (compile + export locally, solvers on a fresh Boat VM, Lean eval + report locally)",
          "py/leantax/search/run_all.sh",
          "# a subset, or on an already running VM (left running), or with local solvers",
          "py/leantax/search/run_all.sh stay_ca high_gain_shock",
          "SEARCH_VM=bx_... py/leantax/search/run_all.sh",
          "py/leantax/search/run_all.sh --local          # needs .venv-search (highspy, pyscipopt) and SOPLEX=<soplex binary>",
          "# pieces",
          "python3 -m leantax.search.milp .work/search/<sc>/case.export.json --out .work/search/<sc>   # from py/",
          "python3 -m leantax.search.greedy .work/search/<sc>/case.export.json --out .work/search/<sc> # from py/",
          "lean/.lake/build/bin/lean-tax eval .work/search/<sc>/case.json .work/search/<sc>/best_plan.json",
          "```", ""]
    (runs / "README.md").write_text("\n".join(L))


def main():
    runs = Path(sys.argv[1])
    scen = sys.argv[2:] or ALL
    for sc in scen:
        summarize(runs, sc)
    sums = [load(runs / sc / "summary.json") for sc in ALL if (runs / sc / "summary.json").exists()]
    readme(runs, sums)
    print(f"wrote {runs / 'README.md'}")


if __name__ == "__main__":
    main()
