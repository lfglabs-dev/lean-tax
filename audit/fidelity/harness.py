"""Statutory-fidelity audit: one tax year of OUR model vs the external oracles (standard library only).

    python3 -I audit/fidelity/harness.py cases  <grid.jsonl> [--root DIR]          > year_cases.jsonl
    lean/.lake/build/bin/lean-tax year year_cases.jsonl                          > ours.jsonl
    python3 -I audit/fidelity/harness.py report <grid.jsonl> <ours.jsonl> <taxcalc.jsonl> <pe.jsonl> --out DIR [--root DIR]
    python3 -I audit/fidelity/harness.py compare <base summary.json> <mutant summary.json>

`cases` maps each oracle grid case (oracles/INTERFACE.md) to the input of `lean-tax year` (LeanTax.Fidelity):
the law is compiled from `<root>/inputs` by the same functions that build the model's case files
(`compile_case.fed_year`, `med_year`, `state_year`), for the case's year and ages. Nothing of Tax-Calculator,
PolicyEngine or Owl is imported: their JSON outputs are only read.

`report` writes, in DIR:
  fed_<quantity>.csv     our model vs Tax-Calculator and PolicyEngine, one row per case
  state_income_tax.csv   our model vs PolicyEngine, one row per case (all 50 states + DC)
  cliffs.csv             cliff probes (IRMAA, NIIT, Additional Medicare, WA capital-gains deduction, every
                         grid probe), our numbers and the oracles' where they compute them
  mismatches.csv         every |diff| > $1 with its classification and explanation
  summary.csv, summary.json, summary.md
Every |diff| > $1 is classified by `explain()`: a documented model simplification (docs/RULES.md or the state
file's `unmodeled` list), an oracle quirk, or UNEXPLAINED (a candidate model bug).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from fractions import Fraction as F
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "py"), str(Path(__file__).resolve().parents[1])]
from leantax.compile_case import JURIS, PEOPLE, fed_year, load, med_year, q, s, state_year  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
TOL = F(1)  # a mismatch is |diff| > $1
CENT = F(1, 100)  # cliff probes: oracles report cents

FED_QUANTITIES = ["agi", "taxable_social_security", "taxable_income", "federal_income_tax", "niit",
                  "payroll_tax_employee", "additional_medicare_tax"]
DETAILED = ["CA", "TX", "FL", "WA", "PA", "IL", "NY"]


# ---------------------------------------------------------------- grid case -> lean-tax year input

def per_person(c: dict, key: str) -> dict:
    """{person: Fraction}; a bare number is split by `by_person`, else it belongs to the first person."""
    v = c.get(key, 0) or 0
    if isinstance(v, dict):
        return {p: q(v.get(p, 0) or 0) for p in PEOPLE}
    split = (c.get("by_person") or {}).get(key)
    if split is None:
        return {PEOPLE[0]: q(v), PEOPLE[1]: F(0)}
    out = {p: q(split.get(p, 0) or 0) for p in PEOPLE}
    if sum(out.values()) != q(v):
        raise ValueError(f"{c['id']}: by_person.{key} does not add up")
    return out


def _ss_share_jack(c: dict) -> F:
    """Jack's share of the household's Social Security benefits (0 when there are none)."""
    pp = per_person(c, "social_security")
    tot = sum(pp.values(), F(0))
    return pp["jack"] / tot if tot else F(0)


class Law:
    """The editable law inputs, read the way `compile_case.compile_case` reads them."""

    def __init__(self, root: Path):
        self.root = root
        hh = load(root / "inputs/household.json")
        asm = load(root / "inputs/assumptions.json")
        law = root / "inputs/law/2026"
        self.start_year = hh["start_year"]
        self.fed = load(law / "federal.json")
        self.med = load(law / "medicare.json")
        self.states = {c: load(law / "states" / f"{c}.json") for c in JURIS}
        self.infl = q(asm["inflation"])
        self.mgrowth = q(asm["medicare_growth"])
        self.index = bool(asm.get("index_law_after_2026", True))

    def year_case(self, c: dict, irmaa_magi=None) -> dict:
        year = int(c["year"])
        t = year - self.start_year
        if t < 0:
            raise ValueError(f"{c['id']}: year {year} before the model's first year")
        if set(c["ages"]) != set(PEOPLE):
            raise ValueError(f"{c['id']}: people must be {PEOPLE}")
        ages = {p: F(int(c["ages"][p])) for p in PEOPLE}
        fedy = fed_year(self.fed, t, year, self.infl, self.index)
        medy = med_year(self.med, t, self.infl, self.mgrowth, self.index)
        sty = state_year(c["state"], self.states[c["state"]], t, year, ages, fedy, self.infl, F(1), self.index)
        wages, k401, ira = per_person(c, "wages"), per_person(c, "k401"), per_person(c, "ira_distributions")
        hsa, pen, conv = per_person(c, "hsa_contrib"), per_person(c, "pension"), per_person(c, "roth_conversion")
        if conv["jill"] != 0:
            raise ValueError(f"{c['id']}: the model only has Jack's Roth conversion")
        on65 = {p: ages[p] >= 65 for p in PEOPLE}          # as compile_case.compile_case
        return {
            "id": c["id"], "state": c["state"], "year": year, "fed": fedy, "med": medy, "stateYear": sty,
            "wagesJack": s(wages["jack"]), "wagesJill": s(wages["jill"]),
            "k401Jack": s(k401["jack"]), "k401Jill": s(k401["jill"]),
            "hsaCJack": s(hsa["jack"]), "hsaCJill": s(hsa["jill"]),
            "pensionJack": s(pen["jack"]), "pensionJill": s(pen["jill"]),
            "ss": s(q(c.get("social_security", 0) or 0) if not isinstance(c.get("social_security"), dict)
                    else sum(per_person(c, "social_security").values())),
            "ssShareJack": s(_ss_share_jack(c)),
            "wiraJack": s(ira["jack"]), "wiraJill": s(ira["jill"]), "conv": s(conv["jack"]),
            "qualifiedDividends": s(q(c.get("qualified_dividends", 0) or 0)),
            "longTermGains": s(q(c.get("long_term_gains", 0) or 0)),
            "n65": sum(1 for p in PEOPLE if on65[p]),
            "medicareJack": on65["jack"], "medicareJill": on65["jill"],
            "irmaaMagi": None if irmaa_magi is None else s(q(irmaa_magi)),
        }


def cmd_cases(a):
    law = Law(Path(a.root))
    for line in open(a.grid):
        if line.strip():
            sys.stdout.write(json.dumps(law.year_case(json.loads(line))) + "\n")


# ---------------------------------------------------------------- reading results

def read_jsonl(path) -> dict:
    out = {}
    for line in open(path):
        if line.strip():
            r = json.loads(line)
            if "error" in r:
                raise SystemExit(f"{path}: {r['error']}")
            out[r["id"]] = r
    return out


def fr(v):
    """Oracle floats (rounded to cents) and our rational strings, as Fractions; None stays None."""
    if v is None or v == "":
        return None
    if isinstance(v, str):
        return F(v)
    return F(repr(v)) if isinstance(v, float) else F(v)


def money(x) -> str:
    return "" if x is None else f"{float(x):.2f}"



def sched(brs, x) -> F:
    """Piecewise-linear schedule `[(lower bound, rate)]` from 0 (as `B.schedule`); explanation-side only."""
    x = F(x)
    if not brs:
        return F(0)
    acc, prev = F(brs[0][1]) * x, F(brs[0][1])
    for lo, r in brs[1:]:
        acc += (F(r) - prev) * max(F(0), x - F(lo))
        prev = F(r)
    return acc


def frac_tree(v):
    """Compiled-law JSON (rationals as strings) -> same structure with Fractions for numeric strings."""
    if isinstance(v, dict):
        return {k: frac_tree(w) for k, w in v.items()}
    if isinstance(v, list):
        return [frac_tree(w) for w in v]
    if isinstance(v, str):
        try:
            return F(v)
        except ValueError:
            return v
    return v


class Ctx:
    """Everything an explanation (`fidelity.effects`) may look at for one case.

    case: the grid case; o: our numbers (Fractions); tc, pe: oracle results (Fractions where numeric);
    st: the compiled StateYear for this case (Fractions); law: the raw state law file; fed: compiled FedYear.
    Per-person inputs: wages, k401, hsa, pension, ss_pp, ira (dicts jack/jill), conv, qd, lt, ss (household)."""

    def __init__(self, case, ours, tc, pe, yc, law_raw):
        self.id, self.state, self.case = case["id"], case["state"], case
        self.block = case.get("block", "")
        self.probe = case.get("probe") or {}
        self.ages = {p: int(case["ages"][p]) for p in PEOPLE}
        self.wages, self.k401 = per_person(case, "wages"), per_person(case, "k401")
        self.hsa, self.pension = per_person(case, "hsa_contrib"), per_person(case, "pension")
        self.ss_pp, self.ira = per_person(case, "social_security"), per_person(case, "ira_distributions")
        self.conv = per_person(case, "roth_conversion")["jack"]
        self.ss = sum(self.ss_pp.values())
        self.qd, self.lt = q(case.get("qualified_dividends", 0) or 0), q(case.get("long_term_gains", 0) or 0)
        self.o = {k: (F(v) if isinstance(v, str) and k not in ("id", "state") else v) for k, v in ours.items()}
        self.tc = {k: (fr(v) if isinstance(v, (int, float)) else v) for k, v in (tc or {}).items()}
        self.pe = {k: (fr(v) if isinstance(v, (int, float)) else v) for k, v in (pe or {}).items()}
        self.tcx = {k: (fr(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
                    for k, v in ((tc or {}).get("extra") or {}).items()}
        self.pex = {k: (fr(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
                    for k, v in ((pe or {}).get("extra") or {}).items()}
        self.st = frac_tree(yc["stateYear"])
        self.fed = frac_tree(yc["fed"])
        self.law = law_raw
        st, o = self.st, self.o
        cr = st["credits"]
        if st["creditPhaseThr"] is not None:
            cr -= min(st["creditPhaseRate"] * max(F(0), o["agi"] - st["creditPhaseThr"]), cr)
        self.credits = cr if st["hasIncomeTax"] else F(0)
        sur = st["ltcgSurtax"]
        self.surtax = (sur[1] * self.lt if sur and o["agi"] > sur[0] else F(0)) if st["hasIncomeTax"] else F(0)
        self.sep = o["state_sep_ltcg_tax"]
        self.ti = o["state_taxable_income"]
        self.recap = o["state_recapture"]

    def n_age(self, age) -> int:
        return sum(1 for p in PEOPLE if self.ages[p] >= age)

    def sched(self, brs, x) -> F:
        return sched(brs, x)

    def spouse_income(self, by_case: bool = False) -> dict:
        """Each spouse's state income as `LeanTax.stateTax` defines it for `splitBrackets` states (DC, MS): wages less
        401(k) and HSA contributions (add-backs honoured), pension, IRA and conversion income not excluded, half of the
        dividends and gains (the model's 50/50 convention; `by_case`: as the grid case owns them, all to Jack), the
        Social Security the state taxes; never negative."""
        st = self.st
        if st["ssMode"] != 0:
            raise NotImplementedError("split brackets with taxable Social Security")
        tss, agi = self.o["taxable_social_security"], self.o["agi"]
        share = {"jack": F(0) if not self.ss else self.ss_pp["jack"] / self.ss}
        share["jill"] = (1 - share["jack"]) if self.ss else F(0)
        total_invest = self.qd + self.lt - st["ltcgExcl"] * self.lt
        invest = {"jack": total_invest if by_case else total_invest / 2, "jill": F(0) if by_case else total_invest / 2}
        out = {}
        for p in PEOPLE:
            used = F(0)
            for e in st["excls"]:
                if e["jointCap"] or e["capLessSS"] or e["tiers"] or e["capRedThr"] is not None:
                    raise NotImplementedError("split brackets with this exclusion")
                if not (e["eligJack"] if p == "jack" else e["eligJill"]):
                    continue
                inc = (self.pension[p] if e["pension"] else F(0)) + (self.ira[p] if e["ira"] else F(0)) \
                    + (self.conv if e["conv"] and p == "jack" else F(0)) + ((self.qd + self.lt) / 2 if e["invest"] else F(0))
                avail = max(F(0), inc - used)
                used += avail if e["cap"] is None else min(avail, e["cap"])
            earn = self.wages[p] - (F(0) if st["addback401k"] else self.k401[p]) \
                - (F(0) if st["addbackHsa"] else self.hsa[p])
            ret = self.pension[p] + self.ira[p] + (self.conv if p == "jack" else F(0))
            out[p] = max(F(0), earn + ret - used + invest[p])
        return out

    def bracket_tax(self, ti: F, by_case: bool = False) -> F:
        """The schedule applied to taxable income `ti`: once, or on each spouse's part for `splitBrackets`."""
        brs = self.st["brackets"]
        ti = max(F(0), F(ti))
        if not self.st["splitBrackets"]:
            return sched(brs, ti)
        inc = self.spouse_income(by_case)
        lo, hi = max(F(0), ti - inc["jill"]), min(inc["jack"], ti)
        a = min(max(ti / 2, lo), hi)
        return sched(brs, a) + sched(brs, ti - a)

    def state_tax_at(self, ti=None, d_recap=F(0), d_credit=F(0)) -> F:
        """The model's state income tax (without the wage payroll tax) recomputed from a taxable income."""
        ti = self.ti if ti is None else F(ti)
        if not self.st["hasIncomeTax"]:
            return self.sep
        net = max(F(0), self.bracket_tax(ti) + self.recap + F(d_recap) - self.credits - F(d_credit))
        return net + self.sep + self.surtax


# ---------------------------------------------------------------- explaining mismatches

# Missouri has five independent, documented differences (the ratio, the federal tax deduction and its NIIT quirk, the
# premium share and PolicyEngine's premiums), so a case can need all five; every other state needs at most 3.
MAX_EFFECTS_BY_STATE = {"MO": 5}

STATUS_ORDER = ["model_bug", "unexplained", "oracle_quirk", "param_estimate", "simplification"]


def predict(x: Ctx, quantity: str, ours: F, deltas: list) -> F:
    if quantity != "state_income_tax":
        return ours + sum((F(d.get("tax", 0)) for d in deltas), F(0))
    dti = sum((F(d.get("ti", 0)) for d in deltas), F(0))
    drec = sum((F(d.get("recap", 0)) for d in deltas), F(0))
    dcr = sum((F(d.get("credit", 0)) for d in deltas), F(0))
    dtax = sum((F(d.get("tax", 0)) for d in deltas), F(0))
    if dti == 0 and drec == 0 and dcr == 0:
        return ours + dtax
    return x.state_tax_at(x.ti + dti, drec, dcr) + dtax


def candidates(x: Ctx, quantity: str, oracle: str):
    from fidelity.effects import EFFECTS
    out = []
    for e in EFFECTS:
        if not e.matches(x.state, quantity, oracle):
            continue
        d = e.fn(x)
        if d:
            d = {k: F(v) for k, v in d.items()}
            if any(v != 0 for v in d.values()) or e.tol > 0:   # a rounding band may apply without a delta
                out.append((e, d))
    return out


def explain(x: Ctx, quantity: str, oracle: str, ours: F, theirs: F, max_k: int = 3):
    """Smallest set of known effects that takes our number to the oracle's within $1 (+ the effects' own
    rounding tolerance). Returns (status, [effects], residual); when nothing explains the difference, the
    effects and residual are those of the closest attempt (no effect at all if none gets closer)."""
    from itertools import combinations
    cands = candidates(x, quantity, oracle)
    if x.state in MAX_EFFECTS_BY_STATE and quantity == "state_income_tax":
        max_k = MAX_EFFECTS_BY_STATE[x.state]
    best = (ours - theirs, [])
    for k in range(1, min(max_k, len(cands)) + 1):
        for combo in combinations(cands, k):
            pred = predict(x, quantity, ours, [d for _, d in combo])
            tol = TOL + sum((F(e.tol) for e, _ in combo), F(0))
            effs = [e for e, _ in combo]
            if abs(pred - theirs) <= tol:
                status = min((e.kind for e in effs), key=STATUS_ORDER.index)
                return status, effs, pred - theirs
            if abs(pred - theirs) < abs(best[0]):
                best = (pred - theirs, effs)
    return "unexplained", best[1], best[0]


def oracle_value(r: dict, quantity: str):
    return None if r is None else fr(r.get(quantity))


# ---------------------------------------------------------------- loading everything

class Data:
    def __init__(self, grid, ours, tcp, pep, root):
        self.grid = [json.loads(l) for l in open(grid) if l.strip()]
        self.ours, self.tc, self.pe = read_jsonl(ours), read_jsonl(tcp), read_jsonl(pep)
        self.law = Law(Path(root))
        missing = [c["id"] for c in self.grid if c["id"] not in self.ours]
        if missing:
            raise SystemExit(f"our results missing for {len(missing)} cases, e.g. {missing[:3]}")
        self.ctx = {}
        for c in self.grid:
            yc = self.law.year_case(c)
            x = Ctx(c, self.ours[c["id"]], self.tc.get(c["id"]), self.pe.get(c["id"]), yc,
                    self.law.states[c["state"]])
            # the explanation-side recomputation of the state tax must reproduce the model's number exactly
            if x.state_tax_at() != x.o["state_income_tax"]:
                raise SystemExit(f"{c['id']}: state_tax_at {x.state_tax_at()} != model {x.o['state_income_tax']}")
            self.ctx[c["id"]] = x


def comparisons(d: Data):
    """(quantity, oracle, ctx, ours, theirs) for every comparable number."""
    for c in d.grid:
        x = d.ctx[c["id"]]
        for qn in FED_QUANTITIES:
            for name, res in (("tc", d.tc), ("pe", d.pe)):
                v = oracle_value(res.get(c["id"]), qn)
                if v is not None:
                    yield qn, name, x, x.o[qn], v
        v = oracle_value(d.pe.get(c["id"]), "state_income_tax")
        if v is not None:
            yield "state_income_tax", "pe", x, x.o["state_income_tax"], v


def run_explanations(d: Data):
    rows = []
    for qn, orc, x, ours, theirs in comparisons(d):
        diff = ours - theirs
        if abs(diff) <= TOL:
            rows.append((qn, orc, x, ours, theirs, diff, "match", [], diff, []))
        else:
            status, effs, resid = explain(x, qn, orc, ours, theirs)
            rows.append((qn, orc, x, ours, theirs, diff, status, effs if status != "unexplained" else [], resid,
                         effs if status == "unexplained" else []))
    return rows


# ---------------------------------------------------------------- report

def _w(path: Path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        for r in rows:
            w.writerow(r)


def cmd_report(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    from fidelity.effects import EFFECTS, LOAD_ERRORS
    if LOAD_ERRORS:
        raise SystemExit("effect modules failed to load: " + "; ".join(LOAD_ERRORS))
    d = Data(a.grid, a.ours, a.taxcalc, a.pe, a.root)
    rows = run_explanations(d)
    by = defaultdict(dict)                       # (quantity, id) -> {oracle: row}
    for r in rows:
        by[(r[0], r[2].id)][r[1]] = r

    def ex(r):
        return "" if r is None or r[6] == "match" else (r[6], ";".join(e.id for e in r[7]))

    # per-quantity CSVs
    for qn in FED_QUANTITIES:
        recs = []
        for c in d.grid:
            x = d.ctx[c["id"]]
            t, p = by[(qn, c["id"])].get("tc"), by[(qn, c["id"])].get("pe")
            et, ep = ex(t) or ("match", ""), ex(p) or ("match", "")
            recs.append([c["id"], c["state"], x.block, x.probe.get("kind", ""), money(x.o[qn]),
                         money(t[4] if t else None), money(p[4] if p else None),
                         money(t[5] if t else None), money(p[5] if p else None), et[0], et[1], ep[0], ep[1]])
        _w(out / f"fed_{qn}.csv", ["id", "state", "block", "probe_kind", "ours", "taxcalc", "policyengine",
                                   "ours_minus_tc", "ours_minus_pe", "status_vs_tc", "effects_vs_tc",
                                   "status_vs_pe", "effects_vs_pe"], recs)
    recs = []
    for c in d.grid:
        x = d.ctx[c["id"]]
        p = by[("state_income_tax", c["id"])].get("pe")
        ep = ex(p) or ("match", "")
        recs.append([c["id"], c["state"], x.block, x.probe.get("kind", ""), money(x.o["state_income_tax"]),
                     money(p[4] if p else None), money(p[5] if p else None), ep[0], ep[1],
                     money(x.o["state_wage_tax"]), money(x.pex.get("state_income_tax_before_refundable_credits")),
                     money(x.o["agi"]), money(x.o["state_base_floored"]), money(x.ti)])
    _w(out / "state_income_tax.csv", ["id", "state", "block", "probe_kind", "ours", "policyengine",
                                      "ours_minus_pe", "status", "effects", "ours_state_wage_payroll_tax_not_compared",
                                      "pe_before_refundable_credits", "ours_agi", "ours_state_base",
                                      "ours_state_taxable_income"], recs)

    # every mismatch with its explanation
    mm = [r for r in rows if r[6] != "match"]
    _w(out / "mismatches.csv", ["quantity", "oracle", "id", "state", "block", "ours", "oracle_value",
                                "ours_minus_oracle", "status", "effects", "residual_after_effects",
                                "unexplained_closest_attempt"],
       [[r[0], r[1], r[2].id, r[2].state, r[2].block, money(r[3]), money(r[4]), money(r[5]), r[6],
         ";".join(e.id for e in r[7]), money(r[8]), ";".join(e.id for e in r[9])] for r in mm])

    # effects: use counts, and contradictions (effect alone predicts a change where ours already matches)
    used = Counter(e.id for r in mm for e in r[7])
    maxd = defaultdict(F)
    for r in mm:
        if r[7]:
            maxd[";".join(e.id for e in r[7])] = max(maxd[";".join(e.id for e in r[7])], abs(r[5]))
    contra = Counter()
    for r in rows:
        if r[6] == "match":
            for e, dd in candidates(r[2], r[0], r[1]):
                if abs(predict(r[2], r[0], r[3], [dd]) - r[4]) > TOL + e.tol:
                    contra[e.id] += 1
    _w(out / "effects.csv", ["effect", "scope", "quantity", "oracle", "kind", "mismatches_explained",
                             "matching_cases_it_would_break", "explanation"],
       [[e.id, e.scope, e.quantity, e.oracle, e.kind, used[e.id], contra[e.id], e.text] for e in EFFECTS])

    # summaries
    summ, summ_rows = {}, []
    for qn in FED_QUANTITIES + ["state_income_tax"]:
        for orc in ("tc", "pe"):
            rs = [r for r in rows if r[0] == qn and r[1] == orc]
            if not rs:
                continue
            big = [r for r in rs if r[6] != "match"]
            worst = max(rs, key=lambda r: abs(r[5]))
            st = Counter(r[6] for r in big)
            rec = {"quantity": qn, "oracle": orc, "compared": len(rs), "mismatch_gt_1": len(big),
                   "max_abs_diff": round(float(abs(worst[5])), 2), "worst_case": worst[2].id if big else "",
                   **{k: st.get(k, 0) for k in STATUS_ORDER}}
            summ[f"{qn}|{orc}"] = rec
            summ_rows.append(rec)
    states = []
    for stc in JURIS:
        rs = [r for r in rows if r[0] == "state_income_tax" and r[2].state == stc]
        if not rs:
            continue
        big = [r for r in rs if r[6] != "match"]
        worst = max(rs, key=lambda r: abs(r[5]))
        st = Counter(r[6] for r in big)
        eff = Counter(e.id for r in big for e in r[7])
        states.append({"state": stc, "compared": len(rs), "mismatch_gt_1": len(big),
                       "max_abs_diff": round(float(abs(worst[5])), 2), "worst_case": worst[2].id if big else "",
                       **{k: st.get(k, 0) for k in STATUS_ORDER},
                       "effects": "; ".join(f"{k} ({v})" for k, v in eff.most_common())})
    cols = ["quantity", "oracle", "compared", "mismatch_gt_1", "max_abs_diff", "worst_case"] + STATUS_ORDER
    _w(out / "summary.csv", cols, [[r[k] for k in cols] for r in summ_rows])
    scol = ["state", "compared", "mismatch_gt_1", "max_abs_diff", "worst_case"] + STATUS_ORDER + ["effects"]
    _w(out / "summary_states.csv", scol, [[r[k] for k in scol] for r in states])
    unexplained = [[r[0], r[1], r[2].id, money(r[3]), money(r[4]), money(r[5]), money(r[8]),
                    ";".join(e.id for e in r[9])] for r in mm if r[6] == "unexplained"]
    with open(out / "summary.json", "w") as f:
        json.dump({"quantities": summ, "states": {s["state"]: s for s in states},
                   "unexplained": unexplained, "effects_used": dict(used), "contradictions": dict(contra)},
                  f, indent=1)
    cliffs(d, out, a.irmaa)
    write_markdown(out, summ_rows, states, EFFECTS, used, contra, unexplained)
    shown = out.relative_to(ROOT) if out.is_absolute() and out.is_relative_to(ROOT) else out.name
    print(f"wrote {shown}: {len(mm)} mismatches > $1, {len(unexplained)} unexplained")
    return 0


# ---------------------------------------------------------------- cliff probes

PROBE_QUANTITIES = {
    "irmaa": ["agi"], "niit": ["niit", "agi"], "addl_medicare": ["additional_medicare_tax"],
    "senior_ded": ["senior_deduction", "taxable_income", "federal_income_tax"],
    "ss_provisional": ["taxable_social_security"], "cg0_top": ["taxable_income", "federal_income_tax"],
    "age65": ["taxable_income", "federal_income_tax"],
    "wa_cg_std_ded": ["state_income_tax"], "wa_cg_surcharge": ["state_income_tax"],
}
IRMAA_STEP = [-1, 0, 1]


def irmaa_cases(root: Path):
    """Our-model-only IRMAA table: a 66/66 retired couple, Medicare premiums at MAGI = each 2026 MFJ tier edge
    -1, 0, +1 (the edges are read from inputs/law/2026/medicare.json)."""
    law = Law(root)
    for th in law.med["irmaa_thresholds_mfj"]:
        for dlt in IRMAA_STEP:
            magi = th + dlt
            c = {"id": f"IRMAA-{magi}", "year": law.start_year, "state": "CA", "ages": {"jack": 66, "jill": 66},
                 "wages": {"jack": 0, "jill": 0}, "k401": {"jack": 0, "jill": 0}, "hsa_contrib": 0, "pension": 0,
                 "social_security": 0, "ira_distributions": {"jack": magi, "jill": 0}, "roth_conversion": 0,
                 "qualified_dividends": 0, "long_term_gains": 0}
            yield law.year_case(c, irmaa_magi=magi)


def cmd_irmaa_cases(a):
    for yc in irmaa_cases(Path(a.root)):
        sys.stdout.write(json.dumps(yc) + "\n")


def cliffs(d: Data, out: Path, irmaa_path=None):
    rows = []
    fed_seen = {}
    for c in d.grid:
        pr = c.get("probe")
        if not pr:
            continue
        x = d.ctx[c["id"]]
        for qn in PROBE_QUANTITIES.get(pr["kind"], []):
            ours = x.o[qn]
            if qn == "senior_deduction":
                t, p = x.tcx.get("senior_deduction"), x.pex.get("senior_deduction")
            elif qn == "state_income_tax":
                t, p = None, x.pe.get(qn)
            else:
                t, p = x.tc.get(qn), x.pe.get(qn)
            if qn != "state_income_tax":
                # federal numbers do not depend on the state: keep one row per probe, check the others agree
                key = (pr["kind"], pr["variant"], pr["target"], qn)
                if key in fed_seen:
                    if fed_seen[key] != (ours, t, p):
                        rows.append([pr["kind"], pr["variant"], pr["target"], c["id"], qn, money(ours), money(t),
                                     money(p), "", "DIFFERS FROM " + key[0]])
                    continue
                fed_seen[key] = (ours, t, p)
            note = ""
            if pr["kind"].startswith("wa_cg"):
                sep = d.law.states["WA"]["separate_ltcg_tax"]
                note = (f"model: 7% of LTCG over the WA.json exemption {sep['exemption']:,} (grid probe assumed "
                        f"{pr.get('wa_std_ded_2026', ''):,}), 9.9% on the part over a further $1,000,000")
            if pr["kind"] == "irmaa":
                note = (f"our Medicare Part B+D if this MAGI is the look-back (t-2) MAGI: "
                        f"{money(x.o['medicare_premium_per_person'])}/yr per person, "
                        f"{money(x.o['medicare_premiums_household'])}/yr for the {x.o['medicare_enrolled']} "
                        f"spouse(s) 65+. The oracles compute no IRMAA; they confirm the MAGI (= AGI)")
            ok = all(v is None or abs(ours - v) <= CENT for v in (t, p))
            rows.append([pr["kind"], pr["variant"], pr["target"], c["id"] if qn == "state_income_tax"
                         else c["id"] + " (all 7 detailed states)", qn, money(ours), money(t), money(p),
                         "yes" if ok else "NO", note])
    irmaa = []
    if irmaa_path and Path(irmaa_path).exists():
        res = read_jsonl(irmaa_path)
        med = d.law.med
        table = [12 * (q(b) + q(dd)) for b, dd in zip(med["part_b_monthly_by_tier"], med["part_d_irmaa_monthly_by_tier"])]
        prev = None
        for th_i, th in enumerate(med["irmaa_thresholds_mfj"]):
            incl = med["threshold_inclusive"][th_i]
            for dlt in IRMAA_STEP:
                magi = th + dlt
                r = res[f"IRMAA-{magi}"]
                prem = F(r["medicare_premium_per_person"])
                above = magi >= th if incl else magi > th
                expect = table[th_i + 1] if above else table[th_i]
                jump = "" if prev is None or prev[0] != th else money(prem - prev[1])
                irmaa.append(["irmaa_table", "magi", magi, f"IRMAA-{magi}", "medicare_premium_per_person",
                              money(prem), "", "", "yes" if prem == expect else "NO",
                              f"tier starts at MAGI {'>=' if incl else '>'} {th:,}; CMS 2026 table gives "
                              f"{money(expect)}/yr per person" + (f"; jump from MAGI {magi - 1:,}: +{jump}" if jump else "")])
                prev = (th, prem)
    _w(out / "cliffs.csv", ["probe", "variant", "target", "case", "quantity", "ours", "taxcalc", "policyengine",
                            "agrees_to_the_cent", "note"], irmaa + rows)


def write_markdown(out: Path, summ_rows, states, effects, used, contra, unexplained):
    L = ["| quantity | oracle | compared | \\|diff\\| > $1 | max \\|diff\\| | worst case | simplification | "
         "param_estimate | oracle_quirk | model_bug | unexplained |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in summ_rows:
        L.append(f"| {r['quantity']} | {r['oracle']} | {r['compared']} | {r['mismatch_gt_1']} | {r['max_abs_diff']:,.2f} | "
                 f"{r['worst_case']} | {r['simplification']} | {r['param_estimate']} | {r['oracle_quirk']} | "
                 f"{r['model_bug']} | {r['unexplained']} |")
    L += ["", "| state | compared | \\|diff\\| > $1 | max \\|diff\\| | worst case | simpl. | param | oracle | bug | "
          "unexpl. | effects (mismatches explained) |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in states:
        L.append(f"| {r['state']} | {r['compared']} | {r['mismatch_gt_1']} | {r['max_abs_diff']:,.2f} | {r['worst_case']} | "
                 f"{r['simplification']} | {r['param_estimate']} | {r['oracle_quirk']} | {r['model_bug']} | "
                 f"{r['unexplained']} | {r['effects']} |")
    L += ["", "| effect | kind | mismatches explained | matching cases it would break | explanation |",
          "|---|---|---|---|---|"]
    for e in effects:
        L.append(f"| {e.id} | {e.kind} | {used[e.id]} | {contra[e.id]} | {e.text} |")
    if unexplained:
        L += ["", f"Unexplained mismatches ({len(unexplained)}; first 50):", "",
              "| quantity | oracle | case | ours | oracle | diff | residual of closest attempt | closest attempt |",
              "|---|---|---|---|---|---|---|---|"]
        L += [f"| {' | '.join(map(str, u))} |" for u in unexplained[:50]]
    (out / "summary.md").write_text("\n".join(L) + "\n")


# ---------------------------------------------------------------- tools

def cmd_explain_state(a):
    """Development aid: every comparison of one state (or 'federal'), with the effects that explain it."""
    d = Data(a.grid, a.ours, a.taxcalc, a.pe, a.root)
    rows = [r for r in run_explanations(d)
            if (a.scope == "federal" and r[0] != "state_income_tax")
            or (r[0] == "state_income_tax" and r[2].state == a.scope)]
    contra = Counter()
    for r in rows:
        if r[6] == "match":
            for e, dd in candidates(r[2], r[0], r[1]):
                if abs(predict(r[2], r[0], r[3], [dd]) - r[4]) > TOL + e.tol:
                    contra[e.id] += 1
                    if a.verbose:
                        print(f"  CONTRADICTION {e.id} on matching case {r[2].id}: alone predicts "
                              f"{float(predict(r[2], r[0], r[3], [dd])):.2f} vs oracle {float(r[4]):.2f}")
    st = Counter(r[6] for r in rows)
    for r in rows:
        if r[6] != "match" or a.all:
            print(f"{r[2].id:26s} {r[0][:18]:18s} {r[1]} ours {float(r[3]):10.2f} oracle {float(r[4]):10.2f} "
                  f"diff {float(r[5]):9.2f} {r[6]:14s} {';'.join(e.id for e in r[7])}"
                  + (f" closest {float(r[8]):.2f} with {';'.join(e.id for e in r[9]) or 'no effect'}"
                     if r[6] == "unexplained" else ""))
    print("status:", dict(st), "| contradictions:", dict(contra))


def cmd_compare(a):
    """Mutant vs baseline: the harness must flag the mutant (more mismatches, unexplained ones)."""
    b, m = json.load(open(a.base)), json.load(open(a.mutant))
    flagged = False
    print(f"{'quantity|oracle':34s} {'base >$1':>9s} {'mutant >$1':>11s} {'base unexpl':>12s} {'mutant unexpl':>14s}")
    for k in sorted(set(b["quantities"]) | set(m["quantities"])):
        x, y = b["quantities"].get(k, {}), m["quantities"].get(k, {})
        line = (f"{k:34s} {x.get('mismatch_gt_1', 0):9d} {y.get('mismatch_gt_1', 0):11d} "
                f"{x.get('unexplained', 0):12d} {y.get('unexplained', 0):14d}")
        if y.get("unexplained", 0) > x.get("unexplained", 0) or y.get("model_bug", 0) > x.get("model_bug", 0):
            line += "   <-- FLAGGED"
            flagged = True
        print(line)
    seen = {tuple(u[:3]) for u in b["unexplained"]}  # (quantity, oracle, case)
    new = [u for u in m["unexplained"] if tuple(u[:3]) not in seen]
    print(f"new unexplained mismatches: {len(new)}")
    for u in new[:a.show]:
        print("  ", u)
    print("MUTANT DETECTED" if flagged else "MUTANT NOT DETECTED")
    return 0 if flagged else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("cases")
    p.add_argument("grid")
    p.add_argument("--root", default=str(ROOT))
    p = sub.add_parser("irmaa-cases")
    p.add_argument("--root", default=str(ROOT))
    for name in ("report", "explain"):
        p = sub.add_parser(name)
        if name == "explain":
            p.add_argument("scope", help="state code or 'federal'")
            p.add_argument("--all", action="store_true")
            p.add_argument("-v", "--verbose", action="store_true")
        p.add_argument("grid")
        p.add_argument("ours")
        p.add_argument("taxcalc")
        p.add_argument("pe")
        p.add_argument("--root", default=str(ROOT))
        if name == "report":
            p.add_argument("--out", required=True)
            p.add_argument("--irmaa", help="lean-tax year output for irmaa-cases")
    p = sub.add_parser("compare")
    p.add_argument("base")
    p.add_argument("mutant")
    p.add_argument("--show", type=int, default=15)
    a = ap.parse_args(argv)
    fn = {"cases": cmd_cases, "irmaa-cases": cmd_irmaa_cases, "report": cmd_report,
          "explain": cmd_explain_state, "compare": cmd_compare}[a.cmd]
    return fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
