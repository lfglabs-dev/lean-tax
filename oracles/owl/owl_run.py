# SPDX-License-Identifier: GPL-3.0-or-later
# This driver imports owlplanner (GPL-3.0), so it carries that license; see NOTICE.
"""Owl (owlplanner) driver for the "non-triviality vs Owl" audit item.

Owl is GPL-3.0 (https://github.com/mdlacasse/Owl, pinned at 3220bc1587c6bbb38e29f2e5f3710326230debaf).
This script is only ever run as a separate process, in Owl's own venv on a Boat VM:

    ~/venvs/owl/bin/python -I oracles/owl/owl_run.py --inputs inputs --out <dir> [--variants ca6,fl6,...]

Nothing in this repository imports Owl, and this script imports nothing from this repository: it reads
inputs/household.json and inputs/assumptions.json as plain JSON, builds an Owl case (TOML + HFP workbook, both
written to <dir> so the case can be reopened in Owl's own UI), solves it through Owl's public API
(owlplanner.config.load_toml / config_to_plan / Plan.solve, the same path as `owlcli run`) and writes Owl's
yearly decisions and tax numbers to <dir>/<variant>.json. Translation into our plan format and evaluation with
`lean-tax eval` happen elsewhere (audit/owl/translate.py), in our own process, from that JSON only.

Variants (see evidence/owl/README.md):
  ca6       CA all six years, horizon 2026-2031 (life expectancies 68/65), maxBequest at our spending floor.
  fl6       Same, but resident in FL from 2026 (Owl cannot move in its first year, so FL is the starting state)
            with our $20,000 move cost entered as a 2026 big-ticket expense.
  ca6_bnb   ca6 with breakpointMethod="branch-and-bound" (SS taxability, LTCG, NIIT, IRMAA, senior bonus
            solved as MILP binaries instead of Owl's default self-consistent loop).
  fl6_bnb   fl6 with breakpointMethod="branch-and-bound".
  ca_life   CA, Owl's own horizon (life expectancies 89/92 from Case_jack+jill.toml), maxBequest at the same
            spending floor (flat in real terms), plus the vacation-condo sale of 2035 from Owl's HFP (without it a
            33-year $100k real floor is infeasible); only its first six years are used downstream.
  --sweep   free_1_move as an Owl user would run it: every one-move option (51 starting states, CA -> X in
            2027..2031), best by Owl's objective; writes <dir>/sweep.json and <dir>/sweep/<option>.json.
  fl6_pin   fl6 with Jack's 2030 and 2031 conversions pinned at the $100k cap via Owl's 'Roth conv fixed' column
            (diagnostic for Owl's "no Roth conversion in the last two years alive" rule).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import sys
import time
from datetime import date

import numpy as np
import pandas as pd
import toml

import owlplanner
from owlplanner.config import config_to_plan, load_toml
from owlplanner.config.schema import parse_solver_options

NAMES = ["Jack", "Jill"]
KEYS = ["jack", "jill"]
ACCOUNTS = ["taxable", "ira", "roth", "hsa"]  # Owl's j = 0..3


def owl_commit() -> str | None:
    import glob
    for p in glob.glob(os.path.join(os.path.dirname(os.path.dirname(owlplanner.__file__)),
                                    "owlplanner-*.dist-info", "direct_url.json")):
        with open(p) as f:
            return json.load(f).get("vcs_info", {}).get("commit_id")
    return None


def k(x) -> float:
    """Dollars -> Owl's $k units."""
    return float(x) / 1000.0


def hfp_tables(hh: dict, last_year: int, move_cost_2026: float, pins: dict | None = None) -> dict:
    """Owl Household Financial Profile (one sheet per person + Debts), rows 2021..last_year.

    Owl's convention (#221): 'anticipated wages' are the wages in AGI (pay minus pre-tax 401k and payroll HSA
    contributions) and contributions are deposited without leaving the cash flow. Our model (RULES §4, §6) takes
    gross wages into cash and pays k401 + hsaC out of it, so the AGI and the net cash are the same when Owl's
    wages = gross - k401 - hsaC. An HSA contribution in a year without wages is entered with an equal negative
    'other inc' (Owl's documented way to get the above-the-line deduction and pay it from cash).
    Pre-2026 rows are left at zero: our model has no Roth 5-year bookkeeping, so the Owl example's 2021-2025
    Roth history (which only tightens Owl's Roth maturation rows) is omitted.
    """
    y0 = hh["start_year"]
    by = hh["by_year"]
    cols = ["year", "anticipated wages", "other inc", "net inv", "taxable ctrb", "401k ctrb", "Roth 401k ctrb",
            "IRA ctrb", "Roth IRA ctrb", "HSA ctrb", "Roth conv", "Roth conv fixed", "QCD", "big-ticket items"]
    out = {}
    for name, key in zip(NAMES, KEYS):
        rows = []
        for year in range(y0 - 5, last_year + 1):
            t = year - y0
            r = {c: 0.0 for c in cols}
            r["year"] = year
            r["Roth conv fixed"] = False
            if 0 <= t < hh["years"]:
                wage = float(by["wages"][key][t])
                k401 = float(by["k401"][key][t]) if wage > 0 else 0.0
                hsac = float(by["hsa_contrib"][key][t])
                r["401k ctrb"] = k401
                r["HSA ctrb"] = hsac
                if wage > 0:
                    r["anticipated wages"] = wage - k401 - hsac
                else:
                    r["other inc"] = -hsac
                if key == "jack" and isinstance(move_cost_2026, dict) and year in move_cost_2026:
                    r["big-ticket items"] = -float(move_cost_2026[year])
                elif t == 0 and key == "jack" and move_cost_2026 and not isinstance(move_cost_2026, dict):
                    r["big-ticket items"] = -float(move_cost_2026)
                if key == "jack" and pins and year in pins:
                    # Owl's own override of its "no conversion in the last two years alive" rule.
                    r["Roth conv"] = float(pins[year])
                    r["Roth conv fixed"] = True
            rows.append(r)
        out[name] = pd.DataFrame(rows, columns=cols)
    m = hh["mortgage"]
    out["Debts"] = pd.DataFrame([{"active": True, "name": "Primary mortgage", "type": "mortgage",
                                  "year": m["start_year"], "term": m["term_years"], "amount": m["principal"],
                                  "rate": 100 * float(m["rate"]), "property": None}])
    fa_cols = ["active", "name", "type", "year", "basis", "value", "rate", "yod", "commission"]
    if last_year >= 2035:
        # Lifetime horizon only: the vacation condo of Owl's HFP_jack+jill.xlsx (sold 2035, 6% commission). Inside
        # 2026-2031 it is a constant (household.json constant_terminal_items) and is left out.
        out["Fixed Assets"] = pd.DataFrame([{"active": True, "name": "Vacation condo", "type": "real estate",
                                             "year": 2026, "basis": 120000, "value": 180000, "rate": 0,
                                             "yod": 2035, "commission": 6}], columns=fa_cols)
    else:
        out["Fixed Assets"] = pd.DataFrame(columns=fa_cols)
    return out


def case_config(hh: dict, asm: dict, v: dict, hfp_name: str) -> dict:
    ppl = hh["people"]
    acc = hh["accounts"]
    lots = {l["owner"]: l for l in acc["taxable_lots"]}
    ss = {b["owner"]: b for b in hh["social_security"]}
    pen = {p["owner"]: p for p in hh["pension"]}
    conv = hh["roth_conversion"]
    no_conv = [n for n, kk in zip(NAMES, KEYS) if kk not in conv["owners"]]
    floor = float(asm["spending_floor_2026"])
    rates = asm["returns"]
    opts = {
        "maxRothConversion": k(conv["cap_per_year"]),
        "noRothConversions": no_conv[0] if no_conv else "none",
        "startRothConversions": hh["start_year"],
        "netSpending": k(floor),
        "spendingSlack": 0,
        "previousMAGIs": [k(hh["magi_before_start"][str(hh["start_year"] - 2)]),
                          k(hh["magi_before_start"][str(hh["start_year"] - 1)])],
        "withMedicare": "optimize",       # as in Owl's Case_jack+jill.toml
        "withSSTaxability": "loop",       # as in Owl's Case_jack+jill.toml
        "solver": "default",              # HiGHS (no MOSEK licence on the VM)
    }
    opts.update(v.get("options", {}))
    return {
        "case_name": f"lean-tax audit {v['name']}",
        "description": "Owl configured as close as its features allow to lean-tax's free_1_move base case "
                       "(inputs/household.json, inputs/assumptions.json). Generated by oracles/owl/owl_run.py.",
        "basic_info": {
            "status": "married",
            "names": NAMES,
            "sexes": ["M", "F"],
            "date_of_birth": [f"{ppl[kk]['birth_year']}-{ppl[kk]['birth_month']:02d}-15" for kk in KEYS],
            "life_expectancy": v["life_expectancy"],
            "start_date": f"{hh['start_year']}-01-01",
            "state": v["state"],
            **({"moves": v["moves"]} if v.get("moves") else {}),
        },
        "savings_assets": {
            "taxable_savings_balances": [k(lots[kk]["value"]) for kk in KEYS],
            "tax_deferred_savings_balances": [k(acc["ira"][kk]) for kk in KEYS],
            "tax_free_savings_balances": [k(acc["roth"][kk]) for kk in KEYS],
            "hsa_savings_balances": [k(acc["hsa"][kk]) for kk in KEYS],
            "taxable_cost_basis": [k(lots[kk]["basis"]) for kk in KEYS],
            "beneficiary_fractions": [1.0, 1.0, 1.0, 1.0],
            "spousal_surplus_deposit_fraction": 0.5,
        },
        "household_financial_profile": {"HFP_file_name": hfp_name},
        "fixed_income": {
            "pension_monthly_amounts": [float(pen[kk]["monthly"]) if kk in pen else 0.0 for kk in KEYS],
            "pension_ages": [float(pen[kk]["start_age"]) if kk in pen else 65.0 for kk in KEYS],
            "pension_indexed": [bool(pen[kk]["indexed"]) if kk in pen else False for kk in KEYS],
            "pension_survivor_fraction": [0.0, 0.5],  # Owl example; irrelevant while both live
            "social_security_pia_amounts": [int(ss[kk]["pia_monthly_2026"]) for kk in KEYS],
            "social_security_ages": [ss[kk]["claim_age_years"] + ss[kk]["claim_age_months"] / 12 for kk in KEYS],
        },
        "rates_selection": {
            "heirs_rate_on_tax_deferred_estate": 100 * float(hh["heirs_rate"]),
            "dividend_rate": 100 * float(asm["dividend_yield"]),
            "obbba_expiration_year": 2032,
            # Owl "conservative" = stocks 6%, Baa bonds 4%, T-notes 3.3%, inflation 2.8%; with the allocations
            # below this is exactly assumptions.json (Jack 5.2%, Jill 5.0%, joint 5.1%, inflation 2.8%).
            "method": "conservative",
        },
        "asset_allocation": {
            "interpolation_method": "linear",
            "type": "individual",
            # Owl example's initial allocations, held fixed (no glide path), as in assumptions.json.
            "generic": [[[60, 40, 0, 0], [60, 40, 0, 0]], [[50, 50, 0, 0], [50, 50, 0, 0]]],
        },
        "optimization_parameters": {
            "spending_profile": "flat",
            "surviving_spouse_spending_percent": 60,
            "objective": "maxBequest",
        },
        "solver_options": opts,
        "results": {"default_plots": "nominal"},
        "_rates_check": rates,
    }


VARIANTS = {
    "ca6": {"state": "CA", "life_expectancy": [68, 65], "move_cost_2026": 0},
    "fl6": {"state": "FL", "life_expectancy": [68, 65], "move_cost_2026": "assumptions"},
    "ca6_bnb": {"state": "CA", "life_expectancy": [68, 65], "move_cost_2026": 0,
                "options": {"breakpointMethod": "branch-and-bound"}},
    "fl6_bnb": {"state": "FL", "life_expectancy": [68, 65], "move_cost_2026": "assumptions",
                "options": {"breakpointMethod": "branch-and-bound"}},
    "ca_life": {"state": "CA", "life_expectancy": [89, 92], "move_cost_2026": 0},
    # fl6 with Jack's 2030 and 2031 conversions pinned at the $100k cap through Owl's "Roth conv fixed" column
    # (diagnostic: lifts Owl's last-two-years rule; Owl still optimizes everything else).
    "fl6_pin": {"state": "FL", "life_expectancy": [68, 65], "move_cost_2026": "assumptions",
                "pins": {2030: 100000, 2031: 100000}},
}


def jsonable(o):
    if isinstance(o, dict):
        return {str(kk): jsonable(vv) for kk, vv in o.items()}
    if isinstance(o, (list, tuple, np.ndarray)):
        return [jsonable(x) for x in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        return float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return o if isinstance(o, (int, str, bool)) or o is None else str(o)


def arr(a, n=None):
    a = np.asarray(a, dtype=float)
    return [float(x) for x in (a if n is None else a[:n])]


def extract(plan) -> dict:
    Nn = plan.N_n
    years = []
    for n in range(Nn):
        y = {"year": int(plan.year_n[n])}
        y["state"] = plan._states_n()[n] if hasattr(plan, "_states_n") else plan.state
        y["conv"] = arr(plan.x_in[:, n])
        for j, a in enumerate(ACCOUNTS):
            y[f"w_{a}"] = arr(plan.w_ijn[:, j, n])
            y[f"bal_start_{a}"] = arr(plan.b_ijn[:, j, n])
        y["deposit"] = arr(plan.d_in[:, n])
        y["spending"] = float(plan.g_n[n])
        y["fed_ordinary_tax"] = float(plan.T_n[n])
        y["ltcg_tax"] = float(plan.U_n[n])
        y["niit"] = float(plan.J_n[n])
        y["state_tax"] = float(plan.st_T_n[n])
        y["medicare"] = float(plan.medicare_n[n])
        y["payroll"] = float(plan.payroll_n[n])
        y["magi"] = float(plan.MAGI_n[n])
        y["fed_taxable_ordinary_income"] = float(plan.G_n[n])
        y["divs_and_gains"] = float(plan.Q_n[n])
        y["ss"] = arr(plan.zetaBar_in[:, n])
        y["ss_taxable_fraction"] = float(plan.Psi_n[n])
        y["pension"] = arr(plan.piBar_in[:, n])
        y["wages_agi"] = arr(plan.omega_in[:, n])
        y["debt_payment"] = float(plan.debt_payments_n[n])
        y["big_ticket"] = arr(plan.Lambda_in[:, n])
        y["inflation_factor"] = float(plan.gamma_n[n])
        years.append(y)
    end = {a: arr(plan.b_ijn[:, j, Nn]) for j, a in enumerate(ACCOUNTS)}
    return {"years": years, "end_balances": end}


def run_variant(name: str, hh: dict, asm: dict, out: str, repeat: int = 1, v: dict | None = None,
                quiet: bool = False) -> dict:
    v = dict(VARIANTS[name] if v is None else v)
    v["name"] = name
    if v["move_cost_2026"] == "assumptions":
        v["move_cost_2026"] = float(asm["move_cost_2026"])
    last_year = max(hh["people"][kk]["birth_year"] + e for kk, e in zip(KEYS, v["life_expectancy"]))
    hfp_name = f"HFP_{name}.xlsx"
    with pd.ExcelWriter(os.path.join(out, hfp_name), engine="openpyxl") as xw:
        for sheet, df in hfp_tables(hh, last_year, v["move_cost_2026"], v.get("pins")).items():
            df.to_excel(xw, sheet_name=sheet, index=False)
    conf = case_config(hh, asm, v, hfp_name)
    conf.pop("_rates_check")
    toml_path = os.path.join(out, f"Case_{name}.toml")
    with open(toml_path, "w") as f:
        toml.dump(conf, f)

    logpath = os.path.join(out, f"{name}.log")
    walls, builds = [], []
    with open(logpath, "w") as logf:
        for rep in range(max(1, repeat)):  # fresh Plan each time; the last one is reported
            tb = time.perf_counter()
            diconf, dirname, _ = load_toml(toml_path)
            plan = config_to_plan(diconf, dirname, verbose=True, logstreams=[logf], loadHFP=True)
            assert int(plan.year_n[0]) == hh["start_year"], f"Owl plan starts in {plan.year_n[0]} (date.today())"
            opts = parse_solver_options(dict(plan.solverOptions))
            r0 = resource.getrusage(resource.RUSAGE_SELF)
            t0 = time.perf_counter()
            plan.solve(plan.objective, opts)
            wall = time.perf_counter() - t0
            r1 = resource.getrusage(resource.RUSAGE_SELF)
            walls.append(wall)
            builds.append(t0 - tb)
    res = {
        "variant": v,
        "owl_version": owlplanner.__version__,
        "owl_commit": owl_commit(),
        "python": sys.version.split()[0],
        "today": date.today().isoformat(),
        "case_toml": os.path.basename(toml_path),
        "hfp": hfp_name,
        "objective": plan.objective,
        "solver_options": jsonable(opts),
        "solve": {
            "wall_s": wall,
            "wall_s_all_repeats": walls,
            "build_s_all_repeats": builds,
            "cpu_s": (r1.ru_utime + r1.ru_stime) - (r0.ru_utime + r0.ru_stime),
            "caseStatus": plan.caseStatus,
            "solverMessage": plan.solverMessage,
            "convergenceType": plan.convergenceType,
            "breakpointMethodUsed": plan.breakpointMethodUsed,
            "solverGap": float(plan.solverGap),
            "solverNodesTotal": int(plan.solverNodesTotal),
            "oscillationAbs": float(plan.oscillationAbs),
            "fixedPointResidual": jsonable(plan.fixedPointResidual or {}),
            "lastSolveWallTime": plan.lastSolveWallTime,
        },
    }
    if plan.caseStatus == "solved":
        res["bequest_todays_usd"] = float(plan.bequest)
        res["fixed_assets_bequest_value"] = float(plan.fixed_assets_bequest_value)
        res["remaining_debt_balance"] = float(plan.remaining_debt_balance)
        res.update(extract(plan))
    with open(os.path.join(out, f"{name}.json"), "w") as f:
        json.dump(res, f, indent=1)
    return res


def sweep(hh: dict, asm: dict, out: str) -> dict:
    """free_1_move the way an Owl user would do it: Owl cannot choose a state, so solve every one-move option
    (start in any of the 51 jurisdictions on Jan 1 2026, or move CA -> X on Jan 1 of 2027..2031) and keep the
    best by Owl's own objective. Move cost = assumptions.move_cost_2026 x (1 + inflation)^t, as a big-ticket
    expense in the move year (our spending-floor rule, RULES §6). Same options as ca6."""
    from owlplanner import tax_state as ts
    home, y0 = hh["home_state"], hh["start_year"]
    mc, infl = float(asm["move_cost_2026"]), float(asm["inflation"])
    sdir = os.path.join(out, "sweep")
    os.makedirs(sdir, exist_ok=True)
    cands = [(st, None) for st in sorted(ts.valid_states())]
    cands += [(home, (y, st)) for y in range(y0 + 1, y0 + hh["years"]) for st in sorted(ts.valid_states())
              if st != home]
    rows = []
    t0 = time.perf_counter()
    for st, mv in cands:
        v = {"state": st, "life_expectancy": [68, 65], "move_cost_2026": 0}
        if mv is None and st != home:
            v["move_cost_2026"] = mc
        if mv is not None:
            v["moves"] = [{"year": mv[0], "state": mv[1]}]
            v["move_cost_2026"] = {mv[0]: round(mc * (1 + infl) ** (mv[0] - y0), 2)}
        name = f"sw_{st}" if mv is None else f"sw_{st}_{mv[1]}{mv[0]}"
        r = run_variant(name, hh, asm, sdir, 1, v)
        rows.append({"name": name, "start": st, "move": mv, "status": r["solve"]["caseStatus"],
                     "bequest_todays_usd": r.get("bequest_todays_usd"), "wall_s": r["solve"]["wall_s"],
                     "path": [y["state"] for y in r.get("years", [])]})
    total = time.perf_counter() - t0
    ok = [r for r in rows if r["status"] == "solved"]
    best = max(r["bequest_todays_usd"] for r in ok)
    ties = [r["name"] for r in ok if r["bequest_todays_usd"] >= best - 0.005]
    res = {"candidates": len(rows), "solved": len(ok), "sweep_wall_s": total,
           "solve_wall_s_sum": sum(r["wall_s"] for r in rows), "best_bequest_todays_usd": best,
           "best_ties": ties, "rows": sorted(rows, key=lambda r: -(r["bequest_todays_usd"] or -1e18))}
    with open(os.path.join(out, "sweep.json"), "w") as f:
        json.dump(jsonable(res), f, indent=1)
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", required=True, help="directory with household.json and assumptions.json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--variants", default="ca6,fl6")
    ap.add_argument("--repeat", type=int, default=1, help="solve each variant this many times (timing)")
    ap.add_argument("--sweep", action="store_true", help="solve every one-move location option (see sweep())")
    a = ap.parse_args(argv)
    with open(os.path.join(a.inputs, "household.json")) as f:
        hh = json.load(f)
    with open(os.path.join(a.inputs, "assumptions.json")) as f:
        asm = json.load(f)
    os.makedirs(a.out, exist_ok=True)
    if a.sweep:
        r = sweep(hh, asm, a.out)
        print(f"sweep: {r['solved']}/{r['candidates']} solved in {r['sweep_wall_s']:.1f}s "
              f"(solves {r['solve_wall_s_sum']:.1f}s); best {r['best_bequest_todays_usd']:.2f} ties {r['best_ties']}")
        return
    for name in a.variants.split(","):
        r = run_variant(name, hh, asm, a.out, a.repeat)
        s = r["solve"]
        print(f"{name}: {s['caseStatus']} wall {s['wall_s']:.2f}s cpu {s['cpu_s']:.2f}s "
              f"bequest(today $) {r.get('bequest_todays_usd')}", flush=True)


if __name__ == "__main__":
    main()
