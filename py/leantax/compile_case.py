"""Compile the editable inputs into one exact, per-year case file for the Lean model.

    python3 -I py/leantax/compile_case.py scenarios/free_1_move/scenario.json -o case.json

Reads inputs/household.json, inputs/assumptions.json, inputs/law/<2026>/{federal,medicare}.json,
inputs/law/<2026>/states/*.json and inputs/law/col_rpp.json. Every number is a Fraction; the output writes
rationals as "n" or "n/d" strings. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JURIS = ["AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS",
         "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC",
         "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY"]
PEOPLE = ["jack", "jill"]


def q(x) -> F:
    """Exact rational from an int, a decimal/fraction string, or a JSON decimal literal (read back from its
    shortest round-trip text, i.e. the digits written in the file)."""
    if isinstance(x, bool):
        raise TypeError("bool is not a number")
    if isinstance(x, F):
        return x
    if isinstance(x, int):
        return F(x)
    if isinstance(x, str):
        return F(x)
    if isinstance(x, float):
        return F(repr(x))
    raise TypeError(f"not a number: {x!r}")


def s(x: F) -> str:
    x = F(x)
    return str(x.numerator) if x.denominator == 1 else f"{x.numerator}/{x.denominator}"


def cents(x: F) -> F:
    return F(round(x * 100), 100)


def floor_to(x: F, step: int) -> F:
    return F(math.floor(x / step) * step)


def load(p: Path):
    with open(p) as fh:
        return json.load(fh)


# ---------------------------------------------------------------- federal / Medicare per year

def fed_year(fed: dict, t: int, year: int, infl: F, index: bool) -> dict:
    k = (1 + infl) ** t if index else F(1)
    idx = lambda v: floor_to(q(v) * k, 50) if t > 0 else q(v)   # IRS rounds indexed amounts down to $50
    sen = fed["senior_deduction"]
    pay = fed["payroll"]
    return {
        "brackets": [[s(idx(lo)), s(q(r))] for lo, r in fed["brackets_mfj"]],
        "std": s(idx(fed["standard_deduction_mfj"])),
        "add65": s(idx(fed["additional_65_per_person_married"])),
        "seniorAmt": s(q(sen["amount_per_person"]) if year <= sen["last_year"] else F(0)),
        "seniorStart": s(q(sen["phaseout_start_mfj"])),
        "seniorRate": s(q(sen["phaseout_rate"])),
        "cg": [[s(idx(lo)), s(q(r))] for lo, r in fed["capital_gains_mfj"]],
        "niitRate": s(q(fed["niit"]["rate"])),
        "niitThr": s(q(fed["niit"]["threshold_mfj"])),
        "ssBase1": s(q(fed["social_security_taxability_mfj"]["base1"])),
        "ssBase2": s(q(fed["social_security_taxability_mfj"]["base2"])),
        "ssRate": s(q(pay["ss_rate"])),
        "ssWageBase": s(floor_to(q(pay["ss_wage_base"]) * k, 300) if t > 0 else q(pay["ss_wage_base"])),
        "medRate": s(q(pay["medicare_rate"])),
        "addlMedRate": s(q(pay["addl_medicare_rate"])),
        "addlMedThr": s(q(pay["addl_medicare_threshold_mfj"])),
    }


def med_year(med: dict, t: int, infl: F, growth: F, index: bool) -> dict:
    def joint_threshold(th, top):
        # 42 USC 1395r(i)(3)(C)(ii), (5). The top tier uses August 2026 as its base.
        if not index or t == 0:
            return q(th)
        multiple = F(3, 2) if top else F(2)
        periods = t - 1 if top else t
        single = q(th) / multiple * (1 + infl) ** periods
        return multiple * floor_to(single + 500, 1000)

    kp = (1 + growth) ** t if index else F(1)
    return {
        "thresholds": [[s(joint_threshold(th, i == 4)), bool(inc)]
                       for i, (th, inc) in enumerate(zip(med["irmaa_thresholds_mfj"], med["threshold_inclusive"]))],
        "partB": [s(cents(q(v) * kp)) for v in med["part_b_monthly_by_tier"]],
        "partD": [s(cents(q(v) * kp)) for v in med["part_d_irmaa_monthly_by_tier"]],
    }


# ---------------------------------------------------------------- states per year

def ss_mode(v) -> tuple[int, F]:
    if v == "exempt":
        return 0, F(0)
    if v == "taxable_as_federal":
        return 1, F(0)
    if isinstance(v, dict) and "exempt_if_agi_at_most" in v:
        return 2, q(v["exempt_if_agi_at_most"])
    raise ValueError(f"unknown social_security mode {v!r}")


def effective_state(st: dict, year: int) -> tuple[dict, dict]:
    """Apply `by_year` overrides (each applies from its year on, later ones on top). Returns the effective law
    and, per top-level key, the year its values were set (indexing restarts from that year)."""
    eff = {k: v for k, v in st.items() if k != "by_year"}
    set_year = {k: 2026 for k in eff}
    for y0 in sorted(st.get("by_year", {}), key=int):
        if int(y0) > year:
            break
        for k, v in st["by_year"][y0].items():
            if isinstance(v, dict) and isinstance(eff.get(k), dict):
                eff[k] = {**eff[k], **v}
            else:
                eff[k] = v
            set_year[k] = int(y0)
    return eff, set_year


def state_year(code: str, st: dict | None, t: int, year: int, ages: dict, fedy: dict, infl: F, col: F,
               index_law: bool) -> dict:
    if st is None:  # missing file: placeholder with no income tax (reported in the case header)
        st = {"has_income_tax": False, "separate_ltcg_tax": None}
    st, set_year = effective_state(st, year)
    ix = st.get("indexing", {})

    def factor(key, flag):
        n = year - set_year.get(key, 2026)
        return (1 + infl) ** n if (index_law and n > 0 and ix.get(flag)) else F(1)

    kb = factor("brackets_mfj", "brackets")
    kd = factor("deductions", "deductions")
    ki = factor("income_base", "deductions")
    kc = factor("credits", "credits")
    r = lambda v, kk: q(v) if kk == 1 else F(round(q(v) * kk))  # indexed amounts: whole dollars
    n65_at = lambda age_min: sum(1 for p in PEOPLE if ages[p] >= q(str(age_min)))
    sep = st.get("separate_ltcg_tax")
    ksep = factor("separate_ltcg_tax", "brackets")
    wt = st.get("wage_payroll_tax")
    out = {
        "code": code, "hasIncomeTax": bool(st.get("has_income_tax")),
        "addback401k": False, "addbackHsa": False, "ssMode": 0, "ssLimit": "0", "ssRate": "0", "excls": [],
        "ltcgExcl": "0", "fedDedRate": "0", "fedDedCap": None, "deduction": "0", "stdAmt": "0",
        "stdPhaseThr": None, "stdPhaseRate": "0", "brackets": [], "recaptures": [],
        "credits": "0", "creditPhaseThr": None, "creditPhaseRate": "0", "ltcgSurtax": None,
        "itemizeFica": False, "splitBrackets": False, "premDed": "0", "premFloorRate": None,
        "recapOnStateAgi": False, "recapTiTest": False, "stdPhaseOnStateIncome": False,
        "sepLtcgExempt": s(r(sep["exemption"], ksep)) if sep else None,
        "sepLtcgBrackets": [[s(r(lo, ksep) if lo else F(0)), s(q(rt))] for lo, rt in sep["brackets"]] if sep else [],
        "wageTaxRate": s(q(wt["rate"])) if wt else "0",
        "wageTaxCap": None if not wt or wt.get("wage_cap_per_person") is None
        else s(r(wt["wage_cap_per_person"], factor("wage_payroll_tax", "brackets"))),
        "col": s(col),
    }
    if not st.get("has_income_tax"):
        return out
    base = st["income_base"]
    ssv = base["social_security"]
    if isinstance(ssv, dict) and "exempt_phaseout" in ssv:
        ph = ssv["exempt_phaseout"]
        mode, lim, ssrate = 3, r(ph["agi_threshold"], ki), q(ph["reduction_per_dollar"])
    else:
        mode, lim = ss_mode(ssv)
        lim = r(lim, ki) if mode == 2 else F(0)
        ssrate = F(0)
    excls = []
    for e in base.get("retirement_exclusions", []):
        kinds = set(e["applies_to"])
        unknown = kinds - {"pension", "ira_distributions", "roth_conversions", "investment_income"}
        if unknown:
            raise ValueError(f"{code}: unknown applies_to {unknown}")
        tiers = [[s(r(a, ki)), s(q(sh))] for a, sh in e.get("agi_tiers", [])]
        if e.get("agi_limit") is not None:
            tiers = [[s(r(e["agi_limit"], ki)), "1"]] + tiers
        cp = e.get("cap_phaseout")
        excls.append({
            "pension": "pension" in kinds, "ira": "ira_distributions" in kinds, "conv": "roth_conversions" in kinds,
            "invest": "investment_income" in kinds,
            "eligJack": ages["jack"] >= q(str(e.get("min_age", 0))),
            "eligJill": ages["jill"] >= q(str(e.get("min_age", 0))),
            "cap": None if e.get("cap_per_person") is None else s(r(e["cap_per_person"], ki)),
            "jointCap": bool(e.get("joint_cap", False)),
            "capRedThr": None if not cp else s(r(cp["agi_threshold"], ki)),
            "capRedRate": "0" if not cp else s(q(cp["reduction_per_dollar"])),
            "tiers": tiers,
            "capLessSS": bool(e.get("cap_less_social_security", False)),
            "tiersOnTotal": bool(e.get("agi_tiers_on_total_income", False)),
        })
        if excls[-1]["capLessSS"] and (cp or e.get("cap_per_person") is None):
            raise ValueError(f"{code}: cap_less_social_security needs a constant cap_per_person")
        if excls[-1]["tiersOnTotal"] and not excls[-1]["jointCap"]:
            raise ValueError(f"{code}: agi_tiers_on_total_income needs joint_cap")
    ded = st["deductions"]
    std = ded["standard_deduction_mfj"]
    n65 = n65_at(ded.get("senior_age", 65))
    std_amt = (q(fedy["std"]) + q(fedy["add65"]) * sum(1 for p in PEOPLE if ages[p] >= 65)) if std == "federal" \
        else r(std, kd)
    deduction = std_amt + 2 * r(ded.get("personal_exemption_per_person", 0), kd) \
        + n65 * r(ded.get("senior_exemption_per_person", 0), kd)
    sp = ded.get("standard_deduction_phaseout")
    cr = st.get("credits") or {}
    credits = 2 * r(cr.get("personal_credit_per_person", 0), kc) \
        + n65_at(cr.get("senior_age", 65)) * r(cr.get("senior_credit_per_person", 0), kc)
    ph = cr.get("phaseout")
    fdd = base.get("federal_income_tax_deduction")
    split = bool(st.get("spouses_taxed_separately", False))
    if split and any(x["jointCap"] for x in excls):
        raise ValueError(f"{code}: spouses_taxed_separately cannot be combined with a joint cap")
    brs = [[s(r(lo, kb) if lo else F(0)), s(q(rt))] for lo, rt in st["brackets_mfj"]]
    if st.get("brackets_doubled_for_combined_return"):
        # RSMo 143.031: 2 x schedule(TI / 2) = every bracket bound doubled
        brs = [[s(2 * F(lo)), rt] for lo, rt in brs]
    krec = factor("recapture", "brackets")
    sur = st.get("ltcg_surtax")
    out.update({
        "addback401k": bool(base.get("addback_401k_deferrals")),
        "addbackHsa": bool(base.get("addback_hsa_contributions")),
        "ssMode": mode, "ssLimit": s(lim), "ssRate": s(ssrate),
        "excls": excls,
        "ltcgExcl": s(q(base.get("ltcg_exclusion_rate", "0"))),
        "fedDedRate": s(q(fdd["rate"])) if fdd else "0",
        "fedDedCap": None if not fdd or fdd.get("cap") is None else s(r(fdd["cap"], ki)),
        "deduction": s(deduction),
        "stdAmt": s(std_amt),
        "stdPhaseThr": None if not sp else s(r(sp["agi_threshold"], kd)),
        "stdPhaseRate": "0" if not sp else s(q(sp["reduction_per_dollar"])),
        "brackets": brs,
        "itemizeFica": bool(base.get("itemize_fica", False)),
        "splitBrackets": split,
        "premDed": s(q(base.get("medicare_premium_deduction", "0"))),
        "premFloorRate": None if base.get("medical_expense_floor_rate") is None
        else s(q(base["medical_expense_floor_rate"])),
        "recapOnStateAgi": bool(st.get("recapture_on_state_agi", False)),
        "recapTiTest": bool(st.get("recapture_taxable_income_test", False)),
        "stdPhaseOnStateIncome": bool(sp and sp.get("tested_on") == "state_income"),
        "recaptures": [[s(r(x["agi_threshold"], krec)), [s(q(x["rate"])), s(r(x["cap"], krec))]]
                       for x in st.get("recapture", [])],
        "credits": s(credits),
        "creditPhaseThr": None if not ph else s(r(ph["agi_threshold"], kc)),
        "creditPhaseRate": "0" if not ph else s(q(ph["reduction_per_dollar"])),
        "ltcgSurtax": None if not sur else [s(r(sur["agi_threshold"], factor("ltcg_surtax", "brackets"))),
                                            s(q(sur["rate"]))],
    })
    return out


# ---------------------------------------------------------------- household streams

def social_security(hh: dict, year: int, t: int, infl: F, limits: dict, index: bool,
                    working: bool = True) -> F:
    return sum(social_security_by_owner(hh, year, t, infl, limits, index, working).values(), F(0))


def social_security_by_owner(hh: dict, year: int, t: int, infl: F, limits: dict, index: bool,
                             working: bool = True) -> dict:
    """Benefits received in `year`, per owner (the household total is their sum)."""
    total = {o: F(0) for o in PEOPLE}
    for b in hh["social_security"]:
        p = hh["people"][b["owner"]]
        fra_months = 67 * 12  # full retirement age 67 for anyone born 1960 or later
        claim_months = b["claim_age_years"] * 12 + b["claim_age_months"]
        early = max(0, fra_months - claim_months)
        late = max(0, claim_months - fra_months)
        factor = 1 - F(5, 900) * min(early, 36) - F(5, 1200) * max(0, early - 36) + F(2, 300) * min(late, 36)
        start_month_index = p["birth_year"] * 12 + (p["birth_month"] - 1) + claim_months  # first benefit month
        months = 0
        for m in range(12):
            if year * 12 + m >= start_month_index:
                months += 1
        gross = cents(q(b["pia_monthly_2026"]) * factor * (1 + infl) ** t) * months
        # Annual earnings test per worker. Project wage-indexed limits using the
        # case inflation assumption and round monthly exempt amounts to $10.
        fra_year = p["birth_year"] + 67
        if working and months and year <= fra_year:
            at_fra = year == fra_year
            limit = q(limits["fra_year" if at_fra else "under_fra"])
            if index:
                limit = floor_to(limit * (1 + infl) ** t + 60, 120)
            wages = q(hh["by_year"]["wages"][b["owner"]][t])
            if at_fra:
                wages *= F(p["birth_month"] - 1, 12)
            withheld = max(F(0), wages - limit) / (3 if at_fra else 2)
            gross = max(F(0), gross - withheld)
        total[b["owner"]] += gross
    return total


def pension(hh: dict, owner: str, year: int) -> F:
    total = F(0)
    for pe in hh["pension"]:
        if pe["owner"] == owner and year >= hh["people"][owner]["birth_year"] + pe["start_age"]:
            total += q(pe["monthly"]) * 12
    return total


def mortgage_payment(m: dict, year: int) -> F:
    r = q(m["rate"]) / 12
    n = m["term_years"] * 12
    pmt = q(m["principal"]) * r / (1 - 1 / (1 + r) ** n)
    return cents(pmt) * 12 if m["start_year"] <= year < m["start_year"] + m["term_years"] else F(0)


def mortgage_interest(m: dict, year: int) -> F:
    """Interest paid in `year`: monthly amortization from January of `start_year`, interest rounded to cents each
    month, the level payment of `mortgage_payment`."""
    r = q(m["rate"]) / 12
    n = m["term_years"] * 12
    pmt = cents(q(m["principal"]) * r / (1 - 1 / (1 + r) ** n))
    bal, paid = q(m["principal"]), F(0)
    for k in range(n):
        interest = cents(bal * r)
        if m["start_year"] + k // 12 == year:
            paid += interest
        bal -= pmt - interest
    return paid


# Whether the loan in `household.json` gives an itemizable deduction for a state that itemizes (Alabama). The file
# gives no purpose for the $180,000 loan; its principal equals the value of the "vacation condo" in
# `constant_terminal_items`, so it is a loan on a second property whose use (second home or rental) is not stated.
# Interest on it is not shown to be home-acquisition debt on a qualified residence (IRC 163(h)(3)), so it is left out.
MORTGAGE_INTEREST_ITEMIZABLE = False


def ss_share_jack(by_owner: dict) -> F:
    tot = sum(by_owner.values(), F(0))
    return by_owner["jack"] / tot if tot else F(0)


# ---------------------------------------------------------------- main

def compile_case(scenario_path: Path, allow_missing: bool = False, inputs: Path = ROOT / "inputs") -> dict:
    sc = load(scenario_path)
    hh = load(inputs / "household.json")
    asm = load(inputs / "assumptions.json")
    law = inputs / "law/2026"
    fed = load(law / "federal.json")
    med = load(law / "medicare.json")
    states = {}
    missing = []
    for c in JURIS:
        p = law / "states" / f"{c}.json"
        if p.exists():
            states[c] = load(p)
        else:
            missing.append(c)
    if missing and not allow_missing:
        raise SystemExit(f"missing state files: {missing}")
    col_path = inputs / "law/col_rpp.json"
    rpp = {c: q(v) for c, v in load(col_path)["rpp"].items()} if col_path.exists() else {}
    home = hh["home_state"]
    infl = q(asm["inflation"])
    idx = bool(asm.get("index_law_after_2026", True))
    years = []
    for t in range(hh["years"]):
        year = hh["start_year"] + t
        ages = {p: F(year - hh["people"][p]["birth_year"]) for p in PEOPLE}
        fedy = fed_year(fed, t, year, infl, idx)
        if sc["col_enabled"] and not rpp:
            raise SystemExit("col_enabled but inputs/law/col_rpp.json is missing")
        cols = {c: (rpp[c] / rpp[home] if sc["col_enabled"] else F(1)) for c in JURIS}
        shock = sc.get("shock")
        on65 = {p: ages[p] >= 65 for p in PEOPLE}
        by = hh["by_year"]
        tied = year in sc.get("wages_tied_to_home", [])
        ss_work = social_security_by_owner(hh, year, t, infl, fed["retirement_earnings_test"], idx)
        ss_none = social_security_by_owner(hh, year, t, infl, fed["retirement_earnings_test"], idx, False)
        if tied and ss_share_jack(ss_work) != ss_share_jack(ss_none):
            raise SystemExit(f"{year}: wages tied to the home state and Jack's share of benefits differs with and "
                             "without wages; the state program has one constant share per year")
        years.append({
            "year": year,
            "fed": fedy,
            "med": med_year(med, t, infl, q(asm["medicare_growth"]), idx),
            "states": [state_year(c, states.get(c), t, year, ages, fedy, infl, cols[c], idx) for c in JURIS],
            "wagesJack": s(q(by["wages"]["jack"][t])), "wagesJill": s(q(by["wages"]["jill"][t])),
            "k401Jack": s(q(by["k401"]["jack"][t])), "k401Jill": s(q(by["k401"]["jill"][t])),
            "hsaCJack": s(q(by["hsa_contrib"]["jack"][t])), "hsaCJill": s(q(by["hsa_contrib"]["jill"][t])),
            "pensionJack": s(pension(hh, "jack", year)), "pensionJill": s(pension(hh, "jill", year)),
            "ss": s(sum(ss_work.values(), F(0))),
            "ssNoWages": s(sum(ss_none.values(), F(0))),
            "ssShareJack": s(ss_share_jack(ss_work)),
            "mortgage": s(mortgage_payment(hh["mortgage"], year)),
            "mortgageInterest": s(mortgage_interest(hh["mortgage"], year) if MORTGAGE_INTEREST_ITEMIZABLE else F(0)),
            "spending": s(cents(q(asm["spending_floor_2026"]) * (1 + infl) ** t)),
            "moveCost": s(cents(q(asm["move_cost_2026"]) * (1 + infl) ** t)),
            "wagesTied": tied,
            "shockProceeds": s(q(shock["proceeds"]) if shock and shock["year"] == year else F(0)),
            "shockGain": s(q(shock["proceeds"]) - q(shock["basis"]) if shock and shock["year"] == year else F(0)),
            "n65": sum(1 for p in PEOPLE if on65[p]),
            "medicareJack": on65["jack"], "medicareJill": on65["jill"],
            "gJack": s(q(asm["returns"]["jack"])), "gJill": s(q(asm["returns"]["jill"])),
            "gJoint": s(q(asm["returns"]["joint"])),
            "divYield": s(q(asm["dividend_yield"])),
            "convCap": s(q(hh["roth_conversion"]["cap_per_year"])),
        })
    owner_idx = {"jack": 0, "jill": 1, "joint": 2}
    acc = hh["accounts"]
    magi = hh["magi_before_start"]
    y0 = hh["start_year"]
    return {
        "name": sc["name"],
        "years": years,
        "lots0": [{"value": s(q(l["value"])), "basis": s(q(l["basis"])), "owner": owner_idx[l["owner"]]}
                  for l in acc["taxable_lots"]],
        "iraJack": s(q(acc["ira"]["jack"])), "iraJill": s(q(acc["ira"]["jill"])),
        "rothJack": s(q(acc["roth"]["jack"])), "rothJill": s(q(acc["roth"]["jill"])),
        "hsaJack": s(q(acc["hsa"]["jack"])), "hsaJill": s(q(acc["hsa"]["jill"])),
        "heirs": s(q(hh["heirs_rate"])),
        "home": home,
        "maxMoves": sc["max_moves"],
        "magiPrior2": s(q(magi[str(y0 - 2)])),
        "magiPrior1": s(q(magi[str(y0 - 1)])),
        "_missing_states": missing,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--allow-missing", action="store_true", help="dev only: treat missing state files as no-tax")
    ap.add_argument("--inputs", type=Path, default=ROOT / "inputs", help="folder to read instead of inputs/")
    a = ap.parse_args(argv)
    case = compile_case(Path(a.scenario), a.allow_missing, a.inputs)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    with open(a.out, "w") as fh:
        json.dump(case, fh, separators=(",", ":"))
    print(f"wrote {a.out} ({len(case['years'])} years, missing states: {case['_missing_states'] or 'none'})")


if __name__ == "__main__":
    main()
