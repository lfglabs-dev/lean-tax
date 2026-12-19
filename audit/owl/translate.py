#!/usr/bin/env python3
"""Translate Owl's yearly decisions into lean-tax plans, evaluate them with `lean-tax eval`, repair if needed.

Reads only the JSON written by oracles/owl/owl_run.py (evidence/owl/owl_out/<variant>.json). Owl itself is never
imported (it is GPL and runs out of process on a Boat VM).

Translation (per year t, Owl's nominal dollars, rounded to cents as Owl reports them):
  conv            = Owl x[Jack, t]  (Owl's x[Jill, t] is 0: noRothConversions = Jill)
  wiraJack/Jill   = Owl w[i, tax-deferred, t]
  wrothJack/Jill  = Owl w[i, tax-free, t]
  whsaJack/Jill   = Owl w[i, HSA, t]
  sell[k]         = Owl's total taxable withdrawal w[Jack, taxable, t] + w[Jill, taxable, t], split over our lots in
                    proportion to their start-of-year value (Owl uses average cost, so a pro-rata sale realizes the
                    same gain fraction), floored to the cent.
  spending, stateTaxPaid omitted (smallest legal values: the floor and the tax owed).
  state           = the path asked for (CA x6, or FL x6).

Repairs (only when the raw plan is illegal; each one is listed in the output):
  R1 Age eligibility: shift Medicare reimbursements to the eligible spouse up to available balance.
  R1 HSA cap: our model allows HSA withdrawals up to that year's Medicare premiums (RULES §2) as computed by our
     model; Owl's premiums differ by cents, so the HSA withdrawal is lowered to our premium (Jill's first).
  R2 Balance cap: a withdrawal or conversion larger than our model's start-of-year balance is lowered to it
     (Owl's float balances differ from our exact ones by cents).
  R3 Cash shortfall: if a year's deposit (RULES §6) is negative, add a Roth withdrawal equal to the shortfall
     (Jill's Roth first, then Jack's). A Roth withdrawal changes no tax, so it closes the gap exactly and touches
     nothing else; it is the smallest repair in dollars.
Years are processed in order, because lot values and balances in year t depend on earlier deposits.

Usage: python3 audit/owl/translate.py   (writes evidence/owl/plans/*.json, evidence/owl/evals/*.json, evidence/owl/results.json)
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tarfile
import tempfile
from fractions import Fraction as Q
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "py"))
from leantax.dsl import Case, rat_str  # noqa: E402  (our exact evaluator, stdlib only)

HERE = ROOT / "evidence/owl"
OWL = HERE / "owl_out"
if not OWL.exists() and (HERE / "owl_out.tar.gz").exists():
    tarfile.open(HERE / "owl_out.tar.gz").extractall(HERE)
SC = ROOT / "scenarios/free_1_move"
LEAN = ROOT / "lean/.lake/build/bin/lean-tax"
CASE_JSON = SC / "case.json"
CASE_EXPORT = Path(tempfile.mkdtemp()) / "case.export.json"
CASE_EXPORT.write_text(subprocess.run([str(LEAN), "export", str(CASE_JSON)], capture_output=True,
                                      text=True, check=True).stdout)
CASE = Case.load(CASE_EXPORT)
RAW = json.load(open(CASE_JSON))
YEARS = RAW["years"]
T = len(YEARS)

# The plan fields our model reads and their Owl source (person index 0 = Jack, 1 = Jill).
FIELDS = [("wiraJack", "w_ira", 0), ("wiraJill", "w_ira", 1), ("wrothJack", "w_roth", 0),
          ("wrothJill", "w_roth", 1), ("whsaJack", "w_hsa", 0), ("whsaJill", "w_hsa", 1)]


def cents(x: float) -> Q:
    return Q(round(float(x) * 100), 100)


def floor_cents(x: Q) -> Q:
    return Q((x * 100).numerator // (x * 100).denominator, 100)


def usd(x: Q) -> float:
    return round(float(x), 2)


def label(res: dict, name: str) -> Q:
    for nm, node in res["labels"]:
        if nm == name:
            return res["values"][node]
    raise KeyError(name)


def complete_plan(years_in: list) -> dict:
    """Pad a plan prefix with zero years (same state as the last one) so it can be evaluated; deposits of years
    <= t do not depend on later years (IRMAA looks back, never forward)."""
    ys = [dict(y) for y in years_in]
    last = ys[-1]["state"]
    for t in range(len(ys), T):
        ys.append({"state": last, "conv": "0", **{f: "0" for f, _, _ in FIELDS}, "sell": ["0"] * (2 + t)})
    return {"years": ys}


def py_eval(years_in: list) -> dict:
    plan = CASE.complete(complete_plan(years_in))
    return CASE.evaluate(plan)


def lean_eval(plan: dict, path: Path) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(plan, f, indent=1)
    out = subprocess.run([str(LEAN), "eval", str(CASE_JSON), str(path)], capture_output=True, text=True,
                         check=True).stdout
    return json.loads(out)


def build(owl: dict, path: list[str], repair: bool) -> tuple[dict, list]:
    """Owl decisions -> our plan along `path`. With repair=True apply R1-R3 year by year."""
    oy = owl["years"]
    ira = [Q(RAW["iraJack"]), Q(RAW["iraJill"])]
    roth = [Q(RAW["rothJack"]), Q(RAW["rothJill"])]
    hsa = [Q(RAW["hsaJack"]), Q(RAW["hsaJill"])]
    lots = [Q(l["value"]) for l in RAW["lots0"]]
    owner = [l["owner"] for l in RAW["lots0"]]
    years, notes = [], []
    for t in range(T):
        y, o = YEARS[t], oy[t]
        d = {"state": path[t], "conv": cents(o["conv"][0])}
        for f, key, i in FIELDS:
            d[f] = cents(o[key][i])
        assert abs(o["conv"][1]) < 0.005, "Owl converted for Jill"
        sale = cents(o["w_taxable"][0]) + cents(o["w_taxable"][1])
        pos = sum((v for v in lots if v > 0), Q(0))
        if sale > pos:
            notes.append({"year": y["year"], "repair": "R2", "what": "taxable sale capped at lot total",
                          "owl": usd(sale), "ours": usd(pos)})
            sale = pos
        d["sell"] = [floor_cents(sale * v / pos) if (sale > 0 and v > 0) else Q(0) for v in lots]

        if repair:
            # R2: balance caps (our exact start-of-year balances).
            if d["conv"] + d["wiraJack"] > ira[0]:
                cut = d["conv"] + d["wiraJack"] - ira[0]
                take = min(cut, d["wiraJack"])
                d["wiraJack"] -= take
                d["conv"] -= cut - take
                notes.append({"year": y["year"], "repair": "R2", "what": "Jack IRA outflow capped at balance",
                              "delta_usd": -usd(cut)})
            for f, bal in (("wiraJill", ira[1]), ("wrothJack", roth[0] + d["conv"]), ("wrothJill", roth[1]),
                           ("whsaJack", hsa[0]), ("whsaJill", hsa[1])):
                if d[f] > bal:
                    notes.append({"year": y["year"], "repair": "R2", "what": f"{f} capped at balance",
                                  "delta_usd": -usd(d[f] - bal)})
                    d[f] = bal
            for spouse in ("Jack", "Jill"):
                field = "whsa" + spouse
                if not y["medicare" + spouse] and d[field]:
                    other = "Jack" if spouse == "Jill" else "Jill"
                    dest = "whsa" + other
                    available = hsa[0 if other == "Jack" else 1] - d[dest]
                    shift = min(d[field], available) if y["medicare" + other] else Q(0)
                    d[dest] += shift
                    notes.append({"year": y["year"], "repair": "R1", "what": f"{spouse} under age 65",
                                  "shifted_to_spouse_usd": usd(shift), "delta_usd": usd(shift - d[field])})
                    d[field] = Q(0)
            # R1: HSA withdrawals <= our Medicare premiums.
            prem = label(py_eval([*years, _s(d)]), f"{y['year']}.medicare")
            over = d["whsaJack"] + d["whsaJill"] - prem
            if over > 0:
                for f in ("whsaJill", "whsaJack"):
                    cut = min(over, d[f])
                    d[f] -= cut
                    over -= cut
                notes.append({"year": y["year"], "repair": "R1", "what": "HSA withdrawal lowered to our premium",
                              "owl_hsa": usd(cents(o["w_hsa"][0]) + cents(o["w_hsa"][1])),
                              "our_premium": usd(prem)})
            # R3: cash shortfall -> Roth top-up.
            dep = label(py_eval([*years, _s(d)]), f"{y['year']}.deposit")
            if dep < 0:
                need = -dep
                for f, bal in (("wrothJill", roth[1]), ("wrothJack", roth[0] + d["conv"])):
                    room = bal - d[f]
                    add = min(need, room)
                    if add > 0:
                        d[f] += add
                        need -= add
                        notes.append({"year": y["year"], "repair": "R3",
                                      "what": f"{f} += shortfall", "delta_usd": usd(add)})
                assert need == 0, f"Roth cannot cover shortfall in {y['year']}"
                assert label(py_eval([*years, _s(d)]), f"{y['year']}.deposit") == 0

        years.append(_s(d))
        # Advance our model's balances (RULES §3, lean/LeanTax/Model/Build.lean) for the next year's caps / lots.
        res = py_eval(years)
        dep = label(res, f"{y['year']}.deposit")
        g = [Q(y["gJack"]), Q(y["gJill"]), Q(y["gJoint"])]
        div = Q(y["divYield"])
        k401 = [Q(y["k401Jack"]) if Q(y["wagesJack"]) > 0 else Q(0),
                Q(y["k401Jill"]) if Q(y["wagesJill"]) > 0 else Q(0)]
        ira = [(ira[0] - d["wiraJack"] - d["conv"]) * (1 + g[0]) + k401[0],
               (ira[1] - d["wiraJill"]) * (1 + g[1]) + k401[1]]
        roth = [(roth[0] - d["wrothJack"] + d["conv"]) * (1 + g[0]), (roth[1] - d["wrothJill"]) * (1 + g[1])]
        hsa = [(hsa[0] - d["whsaJack"]) * (1 + g[0]) + Q(y["hsaCJack"]),
               (hsa[1] - d["whsaJill"]) * (1 + g[1]) + Q(y["hsaCJill"])]
        lots = [(v - s) * (1 + g[w] - div) for v, s, w in zip(lots, d["sell"], owner)] + [dep]
        owner.append(2)
    return {"years": years}, notes


def _s(d: dict) -> dict:
    """Plan-year dict with exact amounts as strings (the plan file format)."""
    out = {"state": d["state"], "conv": rat_str(d["conv"])}
    for f, _, _ in FIELDS:
        out[f] = rat_str(d[f])
    out["sell"] = [rat_str(x) if isinstance(x, Q) else x for x in d["sell"]]
    return out


def swap_late_conversions(plan: dict, years=(2030, 2031)) -> tuple[dict, list]:
    """Diagnostic for Owl's "no Roth conversion in the last two years alive" rule, inside our model only.

    In each listed year, move s = min(cap - conv, deposit, wiraJack) from Jack's IRA withdrawal to his Roth
    conversion. Ordinary income, MAGI and every tax stay the same (RULES §4: ira_dist = Σ wira + conv), so the
    year's deposit falls by exactly s and stays >= 0; the money grows in the Roth instead of arriving as a
    year-end taxable deposit. Applied year by year (a 2030 swap changes 2031 dividends slightly)."""
    ys = [dict(y) for y in plan["years"]]
    notes = []
    for t, y in enumerate(YEARS):
        if y["year"] not in years:
            continue
        assert all(Q(x) == 0 for x in ys[t]["sell"]), "swap assumes no sales that year"
        dep = label(py_eval(ys[: t + 1]), f"{y['year']}.deposit")
        conv, wj = Q(ys[t]["conv"]), Q(ys[t]["wiraJack"])
        sw = max(Q(0), min(Q(y["convCap"]) - conv, dep, wj))
        ys[t]["conv"], ys[t]["wiraJack"] = rat_str(conv + sw), rat_str(wj - sw)
        notes.append({"year": y["year"], "moved_from_wiraJack_to_conv_usd": usd(sw)})
    return {"years": ys}, notes


def owl_tw_estimate(owl: dict) -> float | None:
    """Owl's own end-of-2031 balances valued with our TW formula (RULES §8): lots + Roth + 0.7 (IRA + HSA)."""
    if len(owl["years"]) != T:
        return None
    e = owl["end_balances"]
    h = float(Q(RAW["heirs"]))
    return round(sum(e["taxable"]) + sum(e["roth"]) + (1 - h) * (sum(e["ira"]) + sum(e["hsa"])), 2)


def per_year(ev: dict) -> list:
    lab = {nm: v for nm, _, v in ev["labels"]}
    out = []
    for y in ev["years"]:
        yr = y["year"]
        out.append({"year": yr, "state": y["state"], "agi": lab.get(f"{yr}.agi"),
                    "fed_income_tax": lab.get(f"{yr}.fed_income_tax"), "niit": lab.get(f"{yr}.niit"),
                    "state_tax": y["state_tax_owed"], "medicare": lab.get(f"{yr}.medicare"),
                    "deposit": lab.get(f"{yr}.deposit"), "spending_floor": y["spending_floor"]})
    return out


def owl_per_year(owl: dict) -> list:
    return [{"year": y["year"], "state": y["state"], "conv_jack": round(y["conv"][0], 2),
             "w_ira": [round(x, 2) for x in y["w_ira"]], "w_roth": [round(x, 2) for x in y["w_roth"]],
             "w_hsa": [round(x, 2) for x in y["w_hsa"]], "w_taxable": [round(x, 2) for x in y["w_taxable"]],
             "deposit_total": round(sum(y["deposit"]), 2), "spending": round(y["spending"], 2),
             "magi": round(y["magi"], 2), "fed_tax": round(y["fed_ordinary_tax"] + y["ltcg_tax"], 2),
             "niit": round(y["niit"], 2), "state_tax": round(y["state_tax"], 2),
             "medicare": round(y["medicare"], 2), "ss": round(sum(y["ss"]), 2)} for y in owl["years"][:T]]


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    summ = json.load(open(SC / "search/summary.json"))
    w_star = Q(summ["lean_eval"]["terminal_wealth"])
    stay = json.load(open(ROOT / "scenarios/stay_ca/search/summary.json"))
    refs = {
        "W_star_free_1_move": {"usd": usd(w_star), "path": summ["path"],
                               "source": "scenarios/free_1_move/search/summary.json"},
        "stay_ca_optimum": {"usd": usd(Q(stay["lean_eval"]["terminal_wealth"])), "path": stay["path"],
                            "source": "scenarios/stay_ca/search/summary.json (legal in free_1_move too, same TW)"},
        "greedy_rule": {"usd": usd(Q(summ["greedy_rule"]["terminal_wealth"])), "path": summ["greedy_rule"]["path"]},
        "greedy_myopic": {"usd": usd(Q(summ["greedy_myopic"]["terminal_wealth"])),
                          "path": summ["greedy_myopic"]["path"]},
    }
    # Re-evaluate the reference plans with the same lean-tax binary used for the Owl plans.
    for key, pth in (("W_star_free_1_move", SC / "plan.json"),
                     ("stay_ca_optimum", ROOT / "scenarios/stay_ca/plan.json"),
                     ("greedy_rule", SC / "baselines/greedy_rule.json"), ("greedy_myopic", SC / "baselines/greedy_myopic.json")):
        out = subprocess.run([str(LEAN), "eval", str(CASE_JSON), str(pth)], capture_output=True, text=True,
                             check=True).stdout
        ev = json.loads(out)
        refs[key]["plan"] = str(pth.relative_to(ROOT))
        refs[key]["reeval_legal"] = ev["legal"]
        refs[key]["reeval_terminal_wealth_usd"] = usd(Q(ev["terminal_wealth"]))
        assert ev["legal"] and usd(Q(ev["terminal_wealth"])) == refs[key]["usd"], (key, ev.get("terminal_wealth_usd"))
    runs = [  # (id, Owl variant, our path, what it isolates)
        ("owl_ca6__CA", "ca6", ["CA"] * T, "Owl solved for CA (its own location); evaluated in CA"),
        ("owl_ca6__FL", "ca6", ["FL"] * T, "Owl's CA decisions, but living in FL from 2026 (our optimum's location)"),
        ("owl_fl6__FL", "fl6", ["FL"] * T, "Owl re-solved as FL resident from 2026 with the $20k move cost"),
        ("owl_fl6_bnb__FL", "fl6_bnb", ["FL"] * T, "as owl_fl6__FL, Owl's exact MILP breakpoints"),
        ("owl_ca6_bnb__CA", "ca6_bnb", ["CA"] * T, "as owl_ca6__CA, Owl's exact MILP breakpoints"),
        ("owl_ca_life__CA", "ca_life", ["CA"] * T, "Owl lifetime plan (to 2058), first six years, in CA"),
        ("owl_ca_life__FL", "ca_life", ["FL"] * T, "Owl lifetime plan (to 2058), first six years, in FL"),
        ("owl_fl6_pin__FL", "fl6_pin", ["FL"] * T,
         "diagnostic: as owl_fl6__FL with Jack's 2030-31 conversions pinned at the $100k cap (Owl's own override)"),
        ("owl_sweep_AK__AK", "sweep/sw_AK", ["AK"] * T,
         "Owl location sweep, tie-pick AK (Owl: same objective as FL; ours: 0.5% AK payroll tax on wages)"),
        ("owl_sweep_WA__WA", "sweep/sw_WA", ["WA"] * T,
         "Owl location sweep, tie-pick WA (Owl: same objective as FL; ours: WA capital-gains tax rules)"),
    ]
    results = []
    for rid, var, path, what in runs:
        owl = json.load(open(OWL / f"{var}.json"))
        row = {"id": rid, "owl_variant": var, "what": what, "path": path,
               "owl_solve_wall_s": round(owl["solve"]["wall_s"], 3),
               "owl_solve_wall_s_repeats": [round(x, 3) for x in owl["solve"]["wall_s_all_repeats"]],
               "owl_status": owl["solve"]["caseStatus"],
               "owl_breakpoints": owl["solve"]["breakpointMethodUsed"],
               "owl_bequest_todays_usd": round(owl["bequest_todays_usd"], 2),
               "owl_end2031_tw_formula_usd": owl_tw_estimate(owl) if path[0] == owl["years"][0]["state"] else None}
        for mode in ("raw", "repaired"):
            plan, notes = build(owl, path, repair=(mode == "repaired"))
            ev = lean_eval(plan, HERE / "plans" / f"{rid}.{mode}.json")
            (HERE / "evals").mkdir(exist_ok=True)
            with open(HERE / "evals" / f"{rid}.{mode}.eval.json", "w") as f:
                json.dump(ev, f, indent=1)
            tw = Q(ev["terminal_wealth"]) if ev.get("terminal_wealth") else None
            row[mode] = {"plan": f"evidence/owl/plans/{rid}.{mode}.json",
                         "eval": f"evidence/owl/evals/{rid}.{mode}.eval.json",
                         "legal": ev["legal"], "failed_requirements": ev.get("failed_requirements"),
                         "terminal_wealth": ev.get("terminal_wealth"),
                         "terminal_wealth_usd": usd(tw) if tw is not None else None,
                         "gap_to_W_star_usd": usd(w_star - tw) if tw is not None else None,
                         "gap_to_W_star_pct": round(float((w_star - tw) / w_star * 100), 3) if tw is not None else None,
                         "minus_stay_ca_optimum_usd": usd(tw - Q(stay["lean_eval"]["terminal_wealth"]))
                         if tw is not None else None,
                         "minus_greedy_rule_usd": usd(tw - Q(summ["greedy_rule"]["terminal_wealth"]))
                         if tw is not None else None,
                         "minus_greedy_myopic_usd": usd(tw - Q(summ["greedy_myopic"]["terminal_wealth"]))
                         if tw is not None else None,
                         "repairs": notes, "per_year": per_year(ev)}
        row["owl_per_year"] = owl_per_year(owl)
        results.append(row)
        r, p = row["raw"], row["repaired"]
        print(f"{rid:18s} owl {row['owl_solve_wall_s']:.3f}s  raw legal={r['legal']} TW={r['terminal_wealth_usd']}  "
              f"repaired legal={p['legal']} TW={p['terminal_wealth_usd']} gap={p['gap_to_W_star_usd']} "
              f"({p['gap_to_W_star_pct']}%) repairs={len(p['repairs'])}")
    diags = []
    for rid in ("owl_fl6__FL", "owl_ca6__CA"):
        base = json.load(open(HERE / "plans" / f"{rid}.repaired.json"))
        plan, notes = swap_late_conversions(base)
        ev = lean_eval(plan, HERE / "plans" / f"{rid}.repaired.swap2030_31.json")
        with open(HERE / "evals" / f"{rid}.repaired.swap2030_31.eval.json", "w") as f:
            json.dump(ev, f, indent=1)
        b = next(r for r in results if r["id"] == rid)["repaired"]
        tw = Q(ev["terminal_wealth"])
        diags.append({"id": f"{rid}.repaired.swap2030_31", "base": rid,
                      "what": "our-model diagnostic: Owl's plan with 2030-31 IRA withdrawals turned into Roth "
                              "conversions up to the cap and the year's deposit (what Owl's last-two-years rule "
                              "forbids); taxes unchanged",
                      "plan": f"evidence/owl/plans/{rid}.repaired.swap2030_31.json",
                      "legal": ev["legal"], "terminal_wealth_usd": usd(tw),
                      "gain_vs_base_usd": usd(tw - Q(b["terminal_wealth"])),
                      "gap_to_W_star_usd": usd(w_star - tw), "swaps": notes})
        print(f"{rid}.swap2030_31  legal={ev['legal']} TW={usd(tw)} gain={usd(tw - Q(b['terminal_wealth']))} "
              f"gap={usd(w_star - tw)}")
    sw = json.load(open(OWL / "sweep.json"))
    best_by = {}
    for r in sw["rows"]:
        if r["status"] != "solved":
            continue
        key = "start_2026" if r["move"] is None else f"move_{r['move'][0]}"
        v = round(r["bequest_todays_usd"], 2)
        if key not in best_by or v > best_by[key]["owl_bequest_todays_usd"] + 0.005:
            best_by[key] = {"owl_bequest_todays_usd": v, "options": [r["name"]]}
        elif abs(v - best_by[key]["owl_bequest_todays_usd"]) <= 0.005:
            best_by[key]["options"].append(r["name"])
    fl = json.load(open(OWL / "sweep/sw_FL.json"))
    f6 = json.load(open(OWL / "fl6.json"))
    same = all(abs(a - b) < 1e-6 for ya, yb in zip(fl["years"], f6["years"])
               for k in ("conv", "w_ira", "w_roth", "w_hsa", "w_taxable") for a, b in zip(ya[k], yb[k]))
    sweep = {"what": "free_1_move as an Owl user would run it: every one-move option solved by Owl (51 starting "
                     "states on Jan 1 2026, and CA -> X on Jan 1 of 2027..2031), best by Owl's own objective",
             "candidates": sw["candidates"], "solved": sw["solved"],
             "wall_s_total": round(sw["sweep_wall_s"], 2), "solve_wall_s_sum": round(sw["solve_wall_s_sum"], 2),
             "owl_best_bequest_todays_usd": round(sw["best_bequest_todays_usd"], 2),
             "owl_best_ties": sw["best_ties"], "best_by_move_year": best_by,
             "stay_CA_bequest_todays_usd": next(round(r["bequest_todays_usd"], 2) for r in sw["rows"]
                                                if r["name"] == "sw_CA"),
             "sw_FL_decisions_equal_fl6": same,
             "our_TW_of_owl_pick": {"FL (= owl_fl6__FL)": next(r for r in results if r["id"] == "owl_fl6__FL")
                                    ["repaired"]["terminal_wealth_usd"],
                                    "AK": next(r for r in results if r["id"] == "owl_sweep_AK__AK")
                                    ["repaired"]["terminal_wealth_usd"],
                                    "WA": next(r for r in results if r["id"] == "owl_sweep_WA__WA")
                                    ["repaired"]["terminal_wealth_usd"]}}
    print("sweep:", json.dumps({k: v for k, v in sweep.items() if k not in ("what",)}))
    owl0 = json.load(open(OWL / "ca6.json"))
    out = {
        "item": "non-triviality vs Owl (final audit)",
        "scenario": "free_1_move",
        "case": "scenarios/free_1_move/case.json",
        "owl": {"package": "owlplanner", "version": owl0["owl_version"], "commit": owl0["owl_commit"],
                "license": "GPL-3.0, run out of process on a Boat VM (oracles/owl/owl_run.py)",
                "python": owl0["python"], "solver": "HiGHS (Owl 'default'; no MOSEK licence)",
                "run_date": owl0["today"]},
        "references": refs,
        "results": results,
        "owl_location_sweep": sweep,
        "diagnostics": diags,
    }
    with open(HERE / "results.json", "w") as f:
        json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
