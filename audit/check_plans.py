"""Plan-year audit: every household-year of the winning plans against Tax-Calculator and PolicyEngine-US.

    python3 -I audit/check_plans.py --build-only            # write evidence/plans/cases.jsonl (+ ours.jsonl)
    python3 -I audit/check_plans.py --recorded              # compare the stored oracle outputs, no oracle run
    python3 -I audit/check_plans.py                         # build, run both oracles (TC_PY, PE_PY), compare
    bash audit/plans.sh                                     # the same, the one command to rerun

Standard library only.  Nothing of Tax-Calculator or PolicyEngine is imported: their JSON outputs are only read.

What it does
------------
1. For each `scenarios/<name>/` it evaluates `plan.json` on `case.json` with `lean-tax eval` (the Lean functions the
   optimality theorem is about; `--write-plan` gives the completed plan), re-evaluates the same plan exactly with the
   Python mirror `py/leantax/dsl.py` on `lean-tax export`, and requires the two to agree (labelled values to the
   cent, the completed plan exactly).  The exact labelled values (dividends, long-term gains, MAGI) are the incomes.
2. Each of the six years becomes one tax-unit-year case (oracles/INTERFACE.md): the couple's incomes in the state the
   plan lives in that year, plus `pins`: the model's own numbers for that year (federal brackets, standard deduction,
   65+ add-on, capital-gains breakpoints, Social Security wage base; the state's numbers when the model indexes
   them).  `lean-tax year` (LeanTax.Fidelity) then evaluates the model on exactly those cases, with the law taken
   from `case.json`; it must reproduce the plan's own labelled values exactly (agi, taxable Social Security, taxable
   income, federal tax, NIIT, state tax, Medicare), which ties the per-year breakdown to the plan.
3. The oracles run twice: PINNED (their indexed parameters overridden by the model's numbers for that year, read back
   and asserted; the real test) and UNPINNED (their own projections, information only).
4. Our exact rationals are compared with the oracles' numbers.  Every pinned |difference| > $1 must be explained by an
   effect of `audit/fidelity/effects` (documented model simplification, oracle quirk, parameter estimate, or a known
   model issue); otherwise exit code 1.  The Medicare premium is checked against an independent recomputation in
   this file; that is NOT an external check (no oracle computes IRMAA).

`--perturb bracket|std` is the negative test: it changes one model number (the 12% bracket start, or the standard
deduction, by $1000) on OUR side only, after the consistency checks, so the comparison with the stored oracle outputs
must fail.  `LEAN_TAX=<binary>` selects the model binary (default lean/.lake/build/bin/lean-tax).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import subprocess
import sys
import tempfile
from collections import defaultdict
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PEOPLE = ["jack", "jill"]
TOL = F(1)
VAR_ORDER = ["conv", "wiraJack", "wiraJill", "wrothJack", "wrothJill", "whsaJack", "whsaJill", "spending",
             "stateTaxPaid"]
FED_Q = ["agi", "taxable_social_security", "taxable_income", "federal_income_tax", "niit",
         "payroll_tax_employee", "additional_medicare_tax"]
INFO_Q = {"taxable_income"}          # compared and explained when possible, but not part of the pass/fail
PERTURBATIONS = ("bracket", "std")


class Fail(Exception):
    pass


# ---------------------------------------------------------------- small helpers

def rat(s) -> F:
    return F(s) if not isinstance(s, F) else s


def rs(x: F) -> str:
    x = F(x)
    return str(x.numerator) if x.denominator == 1 else f"{x.numerator}/{x.denominator}"


def dec2(x: F) -> F:
    """Cents, rounded half up as `ratDec` in lean/Main.lean."""
    v = F(x) * 100
    c = math.floor(v)
    if v - c >= F(1, 2):
        c += 1
    return F(c, 100)


def fnum(x: F) -> float:
    return float(x)


def money(x) -> str:
    return "" if x is None else f"{float(x):.2f}"


def jload(p):
    with open(p) as fh:
        return json.load(fh)


def read_jsonl(p: Path) -> list:
    with open(p) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def write_jsonl(p: Path, rows: list):
    with open(p, "w") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


def run(cmd: list, **kw) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        raise Fail(f"{Path(cmd[0]).name} {cmd[1] if len(cmd) > 1 else ''} failed: {r.stderr.strip()[-600:]}")
    return r


# ---------------------------------------------------------------- the model side

def lean_tax_bin(root: Path) -> str:
    p = os.environ.get("LEAN_TAX") or str(root / "lean/.lake/build/bin/lean-tax")
    if not os.path.exists(p):
        raise Fail("lean-tax binary not found (build it with `make model`, or set LEAN_TAX=<path>)")
    return p


def scenario_dirs(root: Path) -> list:
    d = sorted(p for p in (root / "scenarios").iterdir() if (p / "case.json").exists() and (p / "plan.json").exists())
    if not d:
        raise Fail("no scenarios with case.json and plan.json")
    return d


class Household:
    """The editable household inputs the cases need (birth years)."""

    def __init__(self, root: Path):
        hh = jload(root / "inputs/household.json")
        self.birth = {p: int(hh["people"][p]["birth_year"]) for p in PEOPLE}
        self.start_year = int(hh["start_year"])


def tier_of(thresholds, magi: F) -> int:
    """IRMAA tier: thresholds are [amount, inclusive]; `greater than`, except inclusive ones (`at least`)."""
    return sum(1 for amt, inc in thresholds if (magi >= rat(amt) if inc else magi > rat(amt)))


def annual_premium(med: dict, magi: F) -> F:
    k = tier_of(med["thresholds"], magi)
    return 12 * (rat(med["partB"][k]) + rat(med["partD"][k]))


def evaluate_scenario(sc: Path, lean: str, work: Path, root: Path):
    """Lean eval + exact Python mirror of one scenario.  Returns (case, plan, labels (exact), checks)."""
    sys.path.insert(0, str(root / "py"))
    from leantax.dsl import Case, VAR_ORDER as DSL_VARS  # noqa: PLC0415
    case_path, plan_path = sc / "case.json", sc / "plan.json"
    cplan_path = work / f"{sc.name}.completed.json"
    ev = json.loads(run([lean, "eval", str(case_path), str(plan_path), "--write-plan", str(cplan_path)]).stdout)
    if not ev.get("legal"):
        raise Fail(f"{sc.name}: plan.json is not legal for case.json ({ev.get('failed_requirements')})")
    exp = json.loads(run([lean, "export", str(case_path)]).stdout)
    dsl = Case(exp)
    plan_in = jload(plan_path)
    dplan = dsl.complete(plan_in)
    lplan = jload(cplan_path)
    checks = []
    for t, (dy, ly) in enumerate(zip(dplan["years"], lplan["years"])):
        for k in DSL_VARS + ["sell"]:
            a, b = dy[k], ly[k]
            same = [rat(x) for x in a] == [rat(x) for x in b] if k == "sell" else rat(a) == rat(b)
            if not same:
                raise Fail(f"{sc.name}: completed plan differs between lean-tax eval and the Python mirror "
                           f"(year {t}, {k})")
        if dy["state"] != ly["state"]:
            raise Fail(f"{sc.name}: state differs in year {t}")
    res = dsl.evaluate(dplan)
    if not res["legal"] or res["terminal_wealth"] != rat(ev["terminal_wealth"]):
        raise Fail(f"{sc.name}: Python mirror and lean-tax eval disagree on legality or terminal wealth")
    labels = {n: res["values"][k] for n, k in res["labels"]}
    for n, k, v in ev["labels"]:
        if dec2(labels[n]) != rat(v):
            raise Fail(f"{sc.name}: label {n}: lean-tax eval {v} vs exact mirror {float(labels[n]):.4f}")
    for t, yr in enumerate(ev["years"]):
        prog, hs = dsl.households[dsl.working([y["state"] for y in dplan["years"]])]
        h = hs[t]
        owed = dsl.liability(t, dplan["years"][t]["state"], [res["values"][k] for k in h["inputs"]])
        if dec2(owed) != rat(yr["state_tax_owed"]):
            raise Fail(f"{sc.name}: year {yr['year']} state tax owed differs between lean-tax eval and the mirror")
        labels[f"{yr['year']}.state_tax_owed"] = owed
    return jload(case_path), dplan, labels, ev


def household_year(case: dict, plan: dict, labels: dict, t: int, hh: Household) -> dict:
    """Exact incomes of year t of a plan (docs/RULES.md sections 3, 4 and 10), from case.json and the plan."""
    y = case["years"][t]
    yp = plan["years"][t]
    year = int(y["year"])
    state = yp["state"]
    working = not (y["wagesTied"] and state != case["home"])
    z = lambda k: rat(y[k]) if working else F(0)
    per = lambda a, b: {"jack": a, "jill": b}
    return {
        "year": year, "state": state, "t": t,
        "ages": {p: year - hh.birth[p] for p in PEOPLE},
        "wages": per(z("wagesJack"), z("wagesJill")),
        "k401": per(z("k401Jack"), z("k401Jill")),
        "hsa": per(rat(y["hsaCJack"]), rat(y["hsaCJill"])),
        "pension": per(rat(y["pensionJack"]), rat(y["pensionJill"])),
        "ss": (ss := rat(y["ss"]) if working else rat(y["ssNoWages"])), "ssShareJack": rat(y["ssShareJack"]),
        "ssBy": per(ss * rat(y["ssShareJack"]), ss * (1 - rat(y["ssShareJack"]))),
        "wira": per(rat(yp["wiraJack"]), rat(yp["wiraJill"])),
        "conv": rat(yp["conv"]),
        "div": labels[f"{year}.dividends"], "ltcg": labels[f"{year}.ltcg"],
        "n65": int(y["n65"]), "medicareJack": bool(y["medicareJack"]), "medicareJill": bool(y["medicareJill"]),
    }


def irmaa_magi(case: dict, labels: dict, t: int) -> F:
    year = int(case["years"][t]["year"])
    if t == 0:
        return rat(case["magiPrior2"])
    if t == 1:
        return rat(case["magiPrior1"])
    return labels[f"{year - 2}.agi"]


def state_entry(case: dict, t: int, code: str) -> dict:
    for s in case["years"][t]["states"]:
        if s["code"] == code:
            return s
    raise Fail(f"no state {code} in case years[{t}]")


def pins_for(case: dict, hy: dict, root: Path) -> dict:
    """The model's own numbers for this year: what the oracles' indexed parameters are overridden with."""
    y = case["years"][hy["t"]]
    f = y["fed"]
    pins = {"fed": {"brackets": f["brackets"], "std": f["std"], "add65": f["add65"], "cg": f["cg"],
                    "ssWageBase": f["ssWageBase"]}}
    sy = state_entry(case, hy["t"], hy["state"])
    if sy["hasIncomeTax"]:
        raw = jload(root / f"inputs/law/2026/states/{hy['state']}.json")
        ix = {k: bool(v) for k, v in (raw.get("indexing") or {}).items()}
        cr = raw.get("credits") or {}
        pc = None
        if (cr.get("personal_credit_per_person") and cr.get("personal_credit_per_person") == cr.get(
                "senior_credit_per_person")):
            n_sen = sum(1 for p in PEOPLE if hy["ages"][p] >= rat(str(cr.get("senior_age", 65))))
            pc = rs(rat(sy["credits"]) / (2 + n_sen))
        pins["state"] = {"code": hy["state"], "indexing": ix, "stateYear": sy, "personalCredit": pc}
    return pins


def interface_case(sc: str, hy: dict, pins: dict) -> dict:
    fl = lambda d: {p: fnum(v) for p, v in d.items()}
    jc = {"jack": fnum(hy["conv"]), "jill": 0.0}
    return {
        "id": f"{sc}-{hy['year']}", "scenario": sc, "year": hy["year"], "state": hy["state"],
        "ages": dict(hy["ages"]),
        "wages": fl(hy["wages"]), "k401": fl(hy["k401"]), "hsa_contrib": fl(hy["hsa"]),
        "pension": fl(hy["pension"]), "social_security": fl(hy["ssBy"]),
        "ira_distributions": fl(hy["wira"]), "roth_conversion": jc,
        "qualified_dividends": fnum(hy["div"]), "long_term_gains": fnum(hy["ltcg"]),
        "exact": {"wages": {p: rs(v) for p, v in hy["wages"].items()}, "k401": {p: rs(v) for p, v in hy["k401"].items()},
                  "hsa_contrib": {p: rs(v) for p, v in hy["hsa"].items()},
                  "pension": {p: rs(v) for p, v in hy["pension"].items()}, "social_security": rs(hy["ss"]),
                  "ira_distributions": {p: rs(v) for p, v in hy["wira"].items()},
                  "roth_conversion_jack": rs(hy["conv"]), "qualified_dividends": rs(hy["div"]),
                  "long_term_gains": rs(hy["ltcg"])},
        "pins": pins,
    }


def year_case(case: dict, hy: dict, labels: dict, ident: str, perturb: str | None = None) -> dict:
    t = hy["t"]
    y = case["years"][t]
    fed = json.loads(json.dumps(y["fed"]))
    sy = json.loads(json.dumps(state_entry(case, t, hy["state"])))
    if perturb == "bracket":      # negative test: the 12% bracket starts $1000 later
        fed["brackets"][1][0] = rs(rat(fed["brackets"][1][0]) + 1000)
    elif perturb == "std":
        fed["std"] = rs(rat(fed["std"]) + 1000)
    return {
        "id": ident, "state": hy["state"], "year": hy["year"], "fed": fed, "med": y["med"], "stateYear": sy,
        "wagesJack": rs(hy["wages"]["jack"]), "wagesJill": rs(hy["wages"]["jill"]),
        "k401Jack": rs(hy["k401"]["jack"]), "k401Jill": rs(hy["k401"]["jill"]),
        "hsaCJack": rs(hy["hsa"]["jack"]), "hsaCJill": rs(hy["hsa"]["jill"]),
        "pensionJack": rs(hy["pension"]["jack"]), "pensionJill": rs(hy["pension"]["jill"]),
        "ss": rs(hy["ss"]), "ssShareJack": rs(hy["ssShareJack"]), "wiraJack": rs(hy["wira"]["jack"]), "wiraJill": rs(hy["wira"]["jill"]),
        "conv": rs(hy["conv"]), "qualifiedDividends": rs(hy["div"]), "longTermGains": rs(hy["ltcg"]),
        "n65": hy["n65"], "medicareJack": hy["medicareJack"], "medicareJill": hy["medicareJill"],
        "irmaaMagi": rs(irmaa_magi(case, labels, t)),
    }


def lean_year(lean: str, rows: list, work: Path, tag: str) -> dict:
    p = work / f"year_{tag}.jsonl"
    write_jsonl(p, rows)
    r = subprocess.run([lean, "year", str(p)], capture_output=True, text=True)
    out = {}
    for line in r.stdout.splitlines():
        if line.strip():
            d = json.loads(line)
            if "error" in d:
                raise Fail(f"lean-tax year: {d['error']}")
            out[d["id"]] = d
    if r.returncode != 0 or len(out) != len(rows):
        raise Fail(f"lean-tax year failed: {r.stderr.strip()[-400:]}")
    return out


class Built:
    """Everything the model side produces for all scenarios."""

    def __init__(self, root: Path, lean: str, perturb: str | None):
        self.root, self.lean = root, lean
        hh = Household(root)
        self.cases, self.ours, self.yc, self.hys, self.medicare = [], {}, {}, {}, []
        self.scenario_names = []
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            plain, pert = [], []
            for sc in scenario_dirs(root):
                case, plan, labels, ev = evaluate_scenario(sc, lean, work, root)
                self.scenario_names.append(sc.name)
                for t in range(len(case["years"])):
                    hy = household_year(case, plan, labels, t, hh)
                    if hy["n65"] != sum(1 for p in PEOPLE if hy["ages"][p] >= 65):
                        raise Fail(f"{sc.name} {hy['year']}: n65 in case.json disagrees with the birth years")
                    ident = f"{sc.name}-{hy['year']}"
                    pins = pins_for(case, hy, root)
                    self.cases.append(interface_case(sc.name, hy, pins))
                    plain.append(year_case(case, hy, labels, ident))
                    if perturb:
                        pert.append(year_case(case, hy, labels, ident, perturb))
                    self.hys[ident] = (case, hy, labels, t)
            out = lean_year(lean, plain, work, "plain")
            self.consistency(out)
            self.ours = lean_year(lean, pert, work, "perturbed") if perturb else out
            self.yc = {r["id"]: r for r in plain}
        self.medicare = self.medicare_rows(out, root)

    def consistency(self, out: dict):
        """`lean-tax year` on the per-year cases must reproduce the plan's own labelled values exactly."""
        for ident, (case, hy, labels, t) in self.hys.items():
            o, yr = out[ident], hy["year"]
            pairs = [("agi", "agi"), ("taxable_social_security", "taxable_ss"),
                     ("taxable_income", "fed_taxable_income"), ("federal_income_tax", "fed_income_tax"),
                     ("niit", "niit")]
            for ok, lk in pairs:
                if rat(o[ok]) != labels[f"{yr}.{lk}"]:
                    raise Fail(f"{ident}: lean-tax year {ok} = {o[ok]} differs from the plan's own "
                               f"{yr}.{lk} = {float(labels[f'{yr}.{lk}']):.4f}")
            if rat(o["state_tax_model_total"]) != labels[f"{yr}.state_tax_owed"]:
                raise Fail(f"{ident}: lean-tax year state tax differs from the plan's own state tax owed")
            if rat(o["medicare_premiums_household"]) != labels[f"{yr}.medicare"]:
                raise Fail(f"{ident}: lean-tax year Medicare differs from the plan's own {yr}.medicare")

    def medicare_rows(self, out: dict, root: Path) -> list:
        """Independent recomputation of the Medicare premiums (NOT an external check: no oracle computes IRMAA)."""
        raw = jload(root / "inputs/law/2026/medicare.json")
        raw_med = {"thresholds": [[a, bool(i)] for a, i in zip(raw["irmaa_thresholds_mfj"], raw["threshold_inclusive"])],
                   "partB": raw["part_b_monthly_by_tier"], "partD": raw["part_d_irmaa_monthly_by_tier"]}
        rows = []
        for ident, (case, hy, labels, t) in self.hys.items():
            med = case["years"][t]["med"]
            magi = irmaa_magi(case, labels, t)
            enrolled = int(hy["medicareJack"]) + int(hy["medicareJill"])
            mine = enrolled * annual_premium(med, magi)
            rows.append({"id": ident, "scenario": ident.rsplit("-", 1)[0], "year": hy["year"], "kind": "household, year's law",
                         "magi": magi, "ours": rat(out[ident]["medicare_premiums_household"]), "recomputed": mine})
            if hy["year"] == 2026:
                per = annual_premium(raw_med, magi)
                rows.append({"id": ident, "scenario": ident.rsplit("-", 1)[0], "year": 2026,
                             "kind": "per person, inputs/law/2026/medicare.json", "magi": magi,
                             "ours": rat(out[ident]["medicare_premium_per_person"]), "recomputed": per})
        return rows


# ---------------------------------------------------------------- the comparison

def load_fidelity(root: Path):
    sys.path.insert(0, str(root / "audit"))
    sys.path.insert(0, str(root / "py"))
    try:
        from fidelity import harness  # noqa: PLC0415
        from fidelity.effects import LOAD_ERRORS  # noqa: PLC0415
        return harness, list(LOAD_ERRORS)
    except Exception as e:  # noqa: BLE001
        return None, [f"{type(e).__name__}: {e}"]


def fr(v):
    if v is None or v == "":
        return None
    return F(repr(v)) if isinstance(v, float) else F(v)


def comparisons(built: Built, results: dict, mode: str, harness, root: Path) -> list:
    """Rows: one per (case, oracle, quantity)."""
    rows = []
    for ident, (case, hy, labels, t) in built.hys.items():
        ours = built.ours[ident]
        icase = next(c for c in built.cases if c["id"] == ident)
        tcr, per = results["tc"].get(ident), results["pe"].get(ident)
        pins_note = None
        if mode == "pinned" and per is not None:
            pins_note = ((per.get("extra") or {}).get("pins") or {}).get("state_unpinned")
        x = None
        if mode == "pinned" and harness is not None:
            law = jload(root / f"inputs/law/2026/states/{hy['state']}.json")
            try:
                x = harness.Ctx(icase, ours, tcr, per, built.yc[ident], law)
            except Exception as e:  # noqa: BLE001
                x = f"context failed: {type(e).__name__}: {e}"
        for oname, res in (("tc", tcr), ("pe", per)):
            if res is None:
                continue
            qs = FED_Q + (["state_income_tax"] if oname == "pe" else [])
            for q in qs:
                theirs = fr(res.get(q))
                if theirs is None:
                    continue
                mine = rat(ours[q])
                rows.append(row(built, ident, hy, mode, oname, q, mine, theirs, x, harness, pins_note))
            # payroll as a whole (employee + Additional Medicare Tax)
            if res.get("payroll_tax_employee") is not None:
                mine = rat(ours["payroll_tax_employee"]) + rat(ours["additional_medicare_tax"])
                theirs = fr(res["payroll_tax_employee"]) + fr(res["additional_medicare_tax"])
                d = mine - theirs
                rows.append({"scenario": ident.rsplit("-", 1)[0], "year": hy["year"], "state": hy["state"], "mode": mode,
                             "oracle": oname, "quantity": "payroll", "ours": mine, "oracle_value": theirs, "diff": d,
                             "status": "match" if abs(d) <= TOL else "see components", "effects": "", "residual": None,
                             "note": "", "kinds": ""})
    return rows


def row(built, ident, hy, mode, oname, q, mine, theirs, x, harness, pins_note):
    d = mine - theirs
    r = {"scenario": ident.rsplit("-", 1)[0], "year": hy["year"], "state": hy["state"], "mode": mode, "oracle": oname,
         "quantity": q, "ours": mine, "oracle_value": theirs, "diff": d, "status": "match", "effects": "",
         "residual": None, "note": "", "kinds": ""}
    if abs(d) <= TOL:
        return r
    if mode != "pinned":
        r["status"] = "info"
        return r
    if harness is None or isinstance(x, str) or x is None:
        r["status"] = "unexplained"
        r["note"] = "explanations unavailable" + (f" ({x})" if isinstance(x, str) else "")
        return r
    try:
        status, effs, resid = harness.explain(x, q, oname, mine, theirs)
    except Exception as e:  # noqa: BLE001  (e.g. effects written for another version of case.json)
        r["status"] = "unexplained"
        r["note"] = f"explanation failed: {type(e).__name__}: {e}"
        return r
    r["residual"] = resid
    r["effects"] = "+".join(e.id for e in effs)
    r["kinds"] = "+".join(sorted({e.kind for e in effs}))
    r["status"] = status if status == "unexplained" else f"explained:{status}"
    if status == "unexplained":
        r["note"] = (f"closest effects: {r['effects']}; residual {money(resid)}" if effs else "no known effect applies")
        if q == "state_income_tax" and pins_note:
            r["note"] += f"; {pins_note}"
    return r


def totals(built: Built, results: dict) -> list:
    """Six-year tax totals per scenario: federal income tax + NIIT + payroll (+ state income tax for PolicyEngine)."""
    out = []
    for sc in built.scenario_names:
        ids = [i for i in built.hys if i.rsplit("-", 1)[0] == sc]
        ours_fed = sum(rat(built.ours[i][k]) for i in ids for k in ("federal_income_tax", "niit", "payroll_tax_employee",
                                                                  "additional_medicare_tax"))
        ours_state = sum(rat(built.ours[i]["state_income_tax"]) for i in ids)
        for oname in ("tc", "pe"):
            res = results[oname]
            if not all(i in res for i in ids):
                continue
            fed = sum(fr(res[i][k]) for i in ids for k in ("federal_income_tax", "niit", "payroll_tax_employee",
                                                           "additional_medicare_tax"))
            st = sum(fr(res[i]["state_income_tax"]) for i in ids) if oname == "pe" else None
            out.append({"scenario": sc, "oracle": oname, "ours_federal": ours_fed, "oracle_federal": fed,
                        "ours_state": ours_state if st is not None else None, "oracle_state": st})
    return out


def medicare_status(rows: list) -> list:
    return [dict(r, diff=r["ours"] - r["recomputed"]) for r in rows]


# ---------------------------------------------------------------- reports

def write_csv(path: Path, header, rows):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def effect_text(harness, ids: str) -> str:
    if harness is None:
        return ""
    from fidelity.effects import by_id  # noqa: PLC0415
    parts = []
    for i in ids.split("+"):
        e = by_id(i)
        if e:
            parts.append(f"{i} ({e.kind}): {e.text}")
    return " ".join(parts)


def summarize(built: Built, rows_p: list, rows_u: list, med: list, harness, load_errors: list, tot_p: list,
              tot_u: list, results: dict, perturb) -> tuple:
    L = []
    fails = []
    oracle_names = {k: next((v[i].get("oracle") for i in v), "") for k, v in results.items() for v in [results[k]]}
    L.append("# Plan-year audit: the winning plans against Tax-Calculator and PolicyEngine-US")
    L.append("")
    if perturb:
        L.append(f"**NEGATIVE TEST: the model's {'12% bracket start' if perturb == 'bracket' else 'standard deduction'} "
                 f"was raised by $1000 on our side (`--perturb {perturb}`). This run is expected to fail.**")
        L.append("")
    L.append(f"Scenarios: {', '.join(built.scenario_names)}. {len(built.cases)} household-years "
             f"({len(built.cases) // max(1, len(built.scenario_names))} per scenario). Oracles: "
             f"{oracle_names.get('tc', '?')}, {oracle_names.get('pe', '?')}. Our numbers are exact rationals "
             f"(`lean-tax`); the oracles' are floats rounded to cents. A difference counts when it is above $1.")
    L.append("")
    L.append("Method: for each year of each plan the oracle runs the real incomes of that year. PINNED (the real test): "
             "the oracle's own indexed parameters are overridden with the model's numbers for that year (brackets, "
             "standard deduction, 65+ add-on, capital-gains breakpoints, Social Security wage base, and California's "
             "indexed amounts); the overrides are read back and asserted; the oracle's rules stay its own. "
             "UNPINNED: the oracle's own projections, for information.")
    L.append("")
    # --- pinned table
    L.append("## Pinned: largest |difference| per scenario (dollars, over the 6 years)")
    L.append("")
    qs = ["agi", "taxable_social_security", "taxable_income", "federal_income_tax", "niit", "payroll", "state_income_tax"]
    L.append("| scenario | oracle | " + " | ".join(qs) + " |")
    L.append("|---|---|" + "---|" * len(qs))
    for sc in built.scenario_names:
        for oname in ("tc", "pe"):
            cells = []
            for q in qs:
                ds = [abs(r["diff"]) for r in rows_p if r["scenario"] == sc and r["oracle"] == oname and r["quantity"] == q]
                cells.append("n/a" if not ds else f"{float(max(ds)):.2f}")
            L.append(f"| {sc} | {'Tax-Calculator' if oname == 'tc' else 'PolicyEngine'} | " + " | ".join(cells) + " |")
    L.append("")
    n_match = sum(1 for r in rows_p if r["status"] == "match")
    n_exp = sum(1 for r in rows_p if r["status"].startswith("explained"))
    unexp = [r for r in rows_p if r["status"] == "unexplained" and r["quantity"] not in INFO_Q]
    info_unexp = [r for r in rows_p if r["status"] == "unexplained" and r["quantity"] in INFO_Q]
    L.append(f"Pinned rows: {len(rows_p)} compared, {n_match} within $1, {n_exp} above $1 and explained, "
             f"{len(unexp)} unexplained (taxable income, informational: {len(info_unexp)} unexplained).")
    L.append("")
    # --- explained
    groups = defaultdict(list)
    for r in rows_p:
        if r["status"].startswith("explained"):
            groups[(r["effects"], r["oracle"], r["quantity"])].append(r)
    L.append("## Pinned differences above $1 and their documented reasons")
    L.append("")
    if not groups:
        L.append("None.")
    else:
        L.append("| effect(s) | kind | oracle | quantity | rows | largest diff | where |")
        L.append("|---|---|---|---|---|---|---|")
        for (eff, oname, q), rs_ in sorted(groups.items()):
            where = ", ".join(sorted({f"{r['scenario']} {r['year']}" for r in rs_}))
            L.append(f"| {eff} | {rs_[0]['kinds']} | {oname} | {q} | {len(rs_)} | "
                     f"{float(max(abs(r['diff']) for r in rs_)):.2f} | {where} |")
        L.append("")
        seen = []
        for (eff, _o, _q) in sorted(groups):
            for i in eff.split("+"):
                if i not in seen:
                    seen.append(i)
        for i in seen:
            L.append(f"- {effect_text(harness, i)}")
    L.append("")
    L.append("## Pinned differences not explained")
    L.append("")
    if not unexp and not info_unexp:
        L.append("None.")
    else:
        L.append("| scenario | year | state | oracle | quantity | ours | oracle | diff | note |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for r in unexp + info_unexp:
            L.append(f"| {r['scenario']} | {r['year']} | {r['state']} | {r['oracle']} | {r['quantity']} | "
                     f"{money(r['ours'])} | {money(r['oracle_value'])} | {money(r['diff'])} | {r['note']} |")
    fails += [f"unexplained pinned difference: {r['scenario']} {r['year']} {r['oracle']} {r['quantity']} "
              f"{money(r['diff'])}" for r in unexp]
    L.append("")
    # --- pin gaps
    L.append("## How far the oracles' own projections are from the model's (pinned parameters)")
    L.append("")
    L.append("Number of overridden parameters whose oracle value differs from the model's by more than 0.5 dollar, and the "
             "standard deduction (joint) in each (oracle own value / model value).")
    L.append("")
    L.append("| year | Tax-Calculator params differing | TC standard deduction | PolicyEngine params differing | PE standard deduction |")
    L.append("|---|---|---|---|---|")
    gaps = pin_gaps(results)
    for yr in sorted(gaps):
        g = gaps[yr]
        L.append(f"| {yr} | {g['tc'][0]} of {g['tc'][1]} | {g['tc'][2]} | {g['pe'][0]} of {g['pe'][1]} | {g['pe'][2]} |")
    L.append("")
    if any(g.get("rates_differ") for g in gaps.values()):
        L.append("Note: federal bracket rates differ between model and oracle in some year (rates are not overridden).")
        L.append("")
    # --- unpinned totals
    L.append("## Unpinned (the oracles' own projections, information only): six-year totals")
    L.append("")
    L.append("Federal = federal income tax + NIIT + employee payroll tax + Additional Medicare Tax. "
             "Tax-Calculator has no state tax.")
    L.append("")
    L.append("| scenario | oracle | our federal | oracle federal | difference | our state | oracle state | difference |")
    L.append("|---|---|---|---|---|---|---|---|")
    pinned_tot = {(t["scenario"], t["oracle"]): t for t in tot_p}
    for t in tot_u:
        sd = "" if t["oracle_state"] is None else money(t["ours_state"] - t["oracle_state"])
        L.append(f"| {t['scenario']} | {'Tax-Calculator' if t['oracle'] == 'tc' else 'PolicyEngine'} | "
                 f"{money(t['ours_federal'])} | {money(t['oracle_federal'])} | {money(t['ours_federal'] - t['oracle_federal'])} | "
                 f"{money(t['ours_state'])} | {money(t['oracle_state'])} | {sd} |")
    L.append("")
    L.append("Largest unpinned |difference| above $1 by quantity (all scenarios and years):")
    L.append("")
    L.append("| oracle | quantity | largest | rows above $1 |")
    L.append("|---|---|---|---|")
    for oname in ("tc", "pe"):
        for q in qs:
            ds = [abs(r["diff"]) for r in rows_u if r["oracle"] == oname and r["quantity"] == q]
            if ds:
                L.append(f"| {oname} | {q} | {float(max(ds)):.2f} | {sum(1 for d in ds if d > TOL)} of {len(ds)} |")
    L.append("")
    L.append("For comparison, the same six-year totals pinned:")
    L.append("")
    L.append("| scenario | oracle | federal difference | state difference |")
    L.append("|---|---|---|---|")
    for t in tot_p:
        sd = "" if t["oracle_state"] is None else money(t["ours_state"] - t["oracle_state"])
        L.append(f"| {t['scenario']} | {t['oracle']} | {money(t['ours_federal'] - t['oracle_federal'])} | {sd} |")
    L.append("")
    # --- medicare
    L.append("## Medicare premiums (IRMAA): independent recomputation, NOT an external check")
    L.append("")
    L.append("Neither oracle computes IRMAA. This script recomputes the premium from the thresholds and premiums of the "
             "model's own case file for the year (all years) and, for 2026, from `inputs/law/2026/medicare.json` "
             "directly, using the plan's MAGI two years earlier. It checks the model's tier lookup and enrolment, "
             "written a second time in Python by the same authors; it says nothing about whether the law is right.")
    L.append("")
    bad = [m for m in med if m["diff"] != 0]
    L.append(f"{len(med)} premiums recomputed, {len(bad)} differ.")
    if bad:
        L.append("")
        L.append("| id | kind | MAGI | model | recomputed |")
        L.append("|---|---|---|---|---|")
        for m in bad:
            L.append(f"| {m['id']} | {m['kind']} | {money(m['magi'])} | {money(m['ours'])} | {money(m['recomputed'])} |")
        fails += [f"Medicare premium differs from the recomputation: {m['id']}" for m in bad]
    L.append("")
    if load_errors:
        L.append("## Warnings")
        L.append("")
        L += [f"- {e}" for e in load_errors]
        L.append("")
    return "\n".join(L) + "\n", fails


def pin_gaps(results: dict) -> dict:
    g = {}
    for oname in ("tc", "pe"):
        for res in results[oname].values():
            pins = ((res.get("extra") or {}).get("pins")) or {}
            yr = (res.get("extra") or {}).get("tax_year")
            if yr is None:
                continue
            e = g.setdefault(yr, {"tc": [0, 0, ""], "pe": [0, 0, ""], "rates_differ": False, "seen": {"tc": set(), "pe": set()}})
            key = json.dumps(pins.get("overrides"), sort_keys=True)
            if key in e["seen"][oname]:
                continue
            e["seen"][oname].add(key)
            own_key = "taxcalc_own" if oname == "tc" else "policyengine_own"
            ov = pins.get("overrides") or []
            e[oname][0] = max(e[oname][0], sum(1 for o in ov if abs(o[own_key] - o["model"]) > 0.5))
            e[oname][1] = max(e[oname][1], len(ov))
            for o in ov:
                if o["param"] in ("STD", "gov.irs.deductions.standard.amount.JOINT"):
                    e[oname][2] = f"{o[own_key]:g} / {o['model']:g}"
            if pins.get("bracket_rates_equal") is False:
                e["rates_differ"] = True
    return g


def write_outputs(out: Path, built: Built, rows_p, rows_u, med, tot_p, tot_u, summary: str):
    header = ["scenario", "year", "state", "mode", "oracle", "quantity", "ours", "oracle_value", "diff", "status",
              "effects", "residual", "note"]
    body = []
    for r in rows_p + rows_u:
        body.append([r["scenario"], r["year"], r["state"], r["mode"], r["oracle"], r["quantity"], money(r["ours"]),
                     money(r["oracle_value"]), money(r["diff"]), r["status"], r["effects"], money(r["residual"]),
                     r["note"]])
    for m in med:
        body.append([m["scenario"], m["year"], "", "recomputed", "independent (not external)",
                     f"medicare_premium ({m['kind']})", money(m["ours"]), money(m["recomputed"]), money(m["diff"]),
                     "match" if m["diff"] == 0 else "unexplained", "", "", ""])
    write_csv(out / "comparison.csv", header, body)
    (out / "summary.md").write_text(summary)
    write_jsonl(out / "ours.jsonl", [{"id": k, **{kk: vv for kk, vv in v.items()}} for k, v in built.ours.items()])


# ---------------------------------------------------------------- main

def run_oracles(root: Path, cases: Path, out: Path):
    r = subprocess.run(["bash", str(root / "oracles/run_plans.sh"), str(cases), str(out)], text=True)
    if r.returncode != 0:
        raise Fail("running the oracles failed")


def load_results(out: Path) -> tuple:
    res, unp = {}, {}
    for key, f in (("tc", "taxcalc"), ("pe", "pe")):
        for d, suffix in ((res, ""), (unp, "_unpinned")):
            p = out / f"{f}{suffix}.jsonl"
            if not p.exists():
                raise Fail(f"{p.name} not found in the evidence folder (run the oracles first)")
            d[key] = {r["id"]: r for r in read_jsonl(p)}
    return res, unp


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=str(ROOT), help="repository to audit (default: this one)")
    ap.add_argument("--out", default=None, help="evidence folder (default: <root>/evidence/plans)")
    ap.add_argument("--build-only", action="store_true", help="write cases.jsonl and ours.jsonl, then stop")
    ap.add_argument("--recorded", action="store_true",
                    help="compare the stored oracle outputs; do not run the oracles; fail if cases.jsonl is stale")
    ap.add_argument("--perturb", choices=PERTURBATIONS, help="negative test: change one model number on our side")
    a = ap.parse_args(argv)
    if a.perturb and not a.recorded:
        ap.error("--perturb needs --recorded (it is compared with stored oracle outputs)")
    root = Path(a.root).resolve()
    out = Path(a.out) if a.out else root / "evidence/plans"
    try:
        lean = lean_tax_bin(root)
        built = Built(root, lean, a.perturb)
        if a.build_only:
            out.mkdir(parents=True, exist_ok=True)
            write_jsonl(out / "cases.jsonl", built.cases)
            write_jsonl(out / "ours.jsonl", [{"id": k, **v} for k, v in built.ours.items()])
            print(f"wrote {len(built.cases)} cases to {out.name}/cases.jsonl")
            return 0
        if a.recorded:
            p = out / "cases.jsonl"
            if not p.exists():
                raise Fail("cases.jsonl not found (run bash audit/plans.sh)")
            stored = read_jsonl(p)
            if stored != json.loads(json.dumps(built.cases)):
                bad = next((c["id"] for c, s in zip(built.cases, stored) if json.loads(json.dumps(c)) != s), None)
                raise Fail("cases.jsonl no longer matches the current scenarios and inputs"
                           + (f" (first difference: {bad})" if bad else f" ({len(stored)} stored cases, "
                                                                        f"{len(built.cases)} now)")
                           + "; rerun bash audit/plans.sh")
        else:
            out.mkdir(parents=True, exist_ok=True)
            write_jsonl(out / "cases.jsonl", built.cases)
            run_oracles(root, out / "cases.jsonl", out)
        pinned, unpinned = load_results(out)
        for key in ("tc", "pe"):
            miss = [c["id"] for c in built.cases if c["id"] not in pinned[key] or c["id"] not in unpinned[key]]
            if miss:
                raise Fail(f"{key}: no oracle result for {miss[:3]}")
        harness, load_errors = load_fidelity(root)
        rows_p = comparisons(built, pinned, "pinned", harness, root)
        rows_u = comparisons(built, unpinned, "unpinned", harness, root)
        med = medicare_status(built.medicare)
        tot_p, tot_u = totals(built, pinned), totals(built, unpinned)
        summary, fails = summarize(built, rows_p, rows_u, med, harness, load_errors, tot_p, tot_u, pinned, a.perturb)
        if a.perturb:
            out = out / f"perturbed_{a.perturb}"
            out.mkdir(parents=True, exist_ok=True)
        write_outputs(out, built, rows_p, rows_u, med, tot_p, tot_u, summary)
    except Fail as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    n_unexp = len(fails)
    print(f"{len(built.cases)} household-years, {len(rows_p)} pinned comparisons: "
          f"{sum(1 for r in rows_p if r['status'] == 'match')} within $1, "
          f"{sum(1 for r in rows_p if r['status'].startswith('explained'))} explained, {n_unexp} unexplained")
    for f in fails[:20]:
        print("  FAIL:", f)
    print(f"wrote {out.name}/summary.md and comparison.csv")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
