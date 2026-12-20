# SPDX-License-Identifier: AGPL-3.0-or-later
# This adapter imports policyengine-us (AGPL-3.0), so it carries that license; see NOTICE.
"""PolicyEngine-US oracle adapter (federal + state income tax).

Usage (see oracles/INTERFACE.md):

    ~/venvs/pe/bin/python -I oracles/pe_run.py [--batch N] < cases.jsonl > results.jsonl

PolicyEngine-US is AGPL: this script is only ever run as a separate process.
Nothing in this repository imports it, and this script imports nothing from
this repository.

All cases are put into one PolicyEngine `Simulation` per tax year (in batches
of --batch households, default 400), one household = one tax unit = one
married couple (two adults, no dependents), full-year residents of the case's
state.  Current law as shipped in policyengine-us; no reforms.

Input field mapping (case -> PolicyEngine-US input variable, entity)
--------------------------------------------------------------------
  ages[p]                   -> age (Person).  PolicyEngine makes the older
        spouse the tax-unit head; the couple shares a marital unit so the
        filing status computes to JOINT (checked, see extra.filing_status).
  state                     -> state_fips (Household), the root of the
        state_fips -> state_name -> state_code chain (checked on output).
  wages[p]                  -> employment_income (Person), gross wages.
        PolicyEngine: irs_employment_income = employment_income -
        pre_tax_contributions; payroll_tax_gross_wages = employment_income -
        fica_pre_tax_contributions (401(k) deferrals are not FICA pre-tax).
  k401[p]                   -> traditional_401k_contributions_desired
        (Person).  PolicyEngine applies the §402(g) limit; a deferral it cuts
        back is reported in `notes`.
  hsa_contrib (total)       -> health_savings_account_ald (TaxUnit), the
        Form 8889 above-the-line deduction (HSA funded outside payroll, so
        FICA wages stay gross).  If given per person, also
        health_savings_account_ald_person.
  ira_distributions[p]      -> taxable_ira_distributions (Person)
  roth_conversion           -> taxable_roth_conversions (Person), the
        PolicyEngine variable for traditional-to-Roth conversions (in federal
        gross income; states may treat it apart from IRA distributions).
        Sensitivity: for cases with a conversion, a second run maps the
        conversion into taxable_ira_distributions instead and reports
        extra.alt_conversion_as_ira_distribution.{agi,state_income_tax}.
  pension[p]                -> taxable_private_pension_income (Person)
  social_security[p]        -> social_security_retirement (Person)
  qualified_dividends[p]    -> qualified_dividend_income (Person); ordinary
        dividends = qualified + non-qualified (0) inside PolicyEngine.
  long_term_gains[p]        -> long_term_capital_gains (Person)
  (no itemizing)            -> tax_unit_itemizes = False (TaxUnit).  Sensitivity:
        a second run lets PolicyEngine choose; when it would itemize (SALT
        etc.), extra.alt_policyengine_chooses_itemizing gives that result.
  (no other income)         -> takes_up_ak_permanent_fund_dividend_if_eligible
        = False (Person): PolicyEngine otherwise adds the Alaska PFD and
        energy relief to Alaska residents' income.

  Per-person amounts may be given as {person: amount}, or as one number split
  by the optional `by_person` object (see run_grid.py), else attributed to the
  first person in `ages`.

Output fields (PolicyEngine variable)
-------------------------------------
  agi                      = adjusted_gross_income
  taxable_social_security  = tax_unit_taxable_social_security
  taxable_income           = taxable_income
  federal_income_tax       = income_tax - net_investment_income_tax
        (income tax incl. AMT and the capital-gains schedule, after credits;
        PolicyEngine's income_tax contains NIIT but not Additional Medicare Tax)
  niit                     = net_investment_income_tax
  payroll_tax_employee     = sum over spouses of employee_social_security_tax
                             + employee_medicare_tax (excl. Additional Medicare Tax)
  additional_medicare_tax  = additional_medicare_tax
  state_income_tax         = state_income_tax (state tax after all state
        credits, so it can be negative when a refundable credit such as
        Idaho's grocery credit exceeds the tax; for WA it is the capital-gains
        excise tax).  Local income tax (e.g. Indiana county tax) and use tax
        are not in it; they are in extra, with
        state_income_tax_before_refundable_credits.
"""

import argparse
import json
import sys

import numpy as np
from policyengine_us import Simulation
from importlib.metadata import version

ORACLE = "policyengine-us-" + version("policyengine-us")

STATE_FIPS = {
    "AL": 1, "AK": 2, "AZ": 4, "AR": 5, "CA": 6, "CO": 8, "CT": 9, "DE": 10, "DC": 11, "FL": 12,
    "GA": 13, "HI": 15, "ID": 16, "IL": 17, "IN": 18, "IA": 19, "KS": 20, "KY": 21, "LA": 22,
    "ME": 23, "MD": 24, "MA": 25, "MI": 26, "MN": 27, "MS": 28, "MO": 29, "MT": 30, "NE": 31,
    "NV": 32, "NH": 33, "NJ": 34, "NM": 35, "NY": 36, "NC": 37, "ND": 38, "OH": 39, "OK": 40,
    "OR": 41, "PA": 42, "RI": 44, "SC": 45, "SD": 46, "TN": 47, "TX": 48, "UT": 49, "VT": 50,
    "VA": 51, "WA": 53, "WV": 54, "WI": 55, "WY": 56,
}

TAX_UNIT_VARS = [
    "adjusted_gross_income", "tax_unit_taxable_social_security", "taxable_income",
    "income_tax", "income_tax_before_credits", "net_investment_income_tax",
    "additional_medicare_tax", "state_income_tax", "state_income_tax_before_refundable_credits",
    "standard_deduction",
    "additional_senior_deduction", "income_tax_refundable_credits",
    "local_income_tax",
]
PERSON_VARS = ["age", "employee_social_security_tax", "employee_medicare_tax",
               "traditional_401k_contributions"]


def _people(case):
    people = list(case["ages"].keys())
    if len(people) != 2:
        raise ValueError(f"{case.get('id')}: MFJ needs exactly two people in 'ages'")
    return people


def _per_person(case, key, people):
    """Return {person: amount}.

    A {person: amount} value is used as is.  A bare number is split as given in
    the optional `by_person[key]` (which must add up to it), else it goes to the
    first person.
    """
    v = case.get(key, 0) or 0
    split = (case.get("by_person") or {}).get(key)
    if isinstance(v, dict):
        split, total = v, None
    else:
        total = float(v)
    if split is None:
        return {people[0]: total, people[1]: 0.0}
    unknown = set(split) - set(people)
    if unknown:
        raise ValueError(f"{case.get('id')}: {key} names unknown people {sorted(unknown)}")
    out = {p: float(split.get(p, 0) or 0) for p in people}
    if total is not None and abs(sum(out.values()) - total) > 0.005:
        raise ValueError(f"{case.get('id')}: by_person.{key} does not add up to {key}")
    return out


def build_situation(cases, year, conversion_as_ira=False, force_standard=True):
    """One household per case; person ids are 'h<j>_<name>'."""
    y = str(year)
    S = {"people": {}, "tax_units": {}, "marital_units": {}, "families": {},
         "spm_units": {}, "households": {}}
    for j, c in enumerate(cases):
        people = _people(c)
        st = c["state"]
        if st not in STATE_FIPS:
            raise ValueError(f"{c['id']}: unknown state {st}")
        get = {k: _per_person(c, k, people) for k in (
            "wages", "k401", "ira_distributions", "roth_conversion", "pension",
            "social_security", "qualified_dividends", "long_term_gains")}
        ids = []
        for p in people:
            pid = f"h{j}_{p}"
            ids.append(pid)
            ira = get["ira_distributions"][p]
            conv = get["roth_conversion"][p]
            if conversion_as_ira:
                ira, conv = ira + conv, 0.0
            S["people"][pid] = {
                "age": {y: int(c["ages"][p])},
                "employment_income": {y: get["wages"][p]},
                "traditional_401k_contributions_desired": {y: get["k401"][p]},
                "taxable_ira_distributions": {y: ira},
                "taxable_roth_conversions": {y: conv},
                "taxable_private_pension_income": {y: get["pension"][p]},
                "social_security_retirement": {y: get["social_security"][p]},
                "qualified_dividend_income": {y: get["qualified_dividends"][p]},
                "long_term_capital_gains": {y: get["long_term_gains"][p]},
                # Income not in the case: PolicyEngine would otherwise add the
                # Alaska Permanent Fund Dividend (and energy relief) to every
                # Alaska resident's income.
                "takes_up_ak_permanent_fund_dividend_if_eligible": {y: False},
            }
        hp = _per_person(c, "hsa_contrib", people)
        tu = {"members": ids, "health_savings_account_ald": {y: sum(hp.values())}}
        if force_standard:
            # INTERFACE.md: standard deduction, no itemizing.
            tu["tax_unit_itemizes"] = {y: False}
        if isinstance(c.get("hsa_contrib"), dict) or "hsa_contrib" in (c.get("by_person") or {}):
            for pid, p in zip(ids, people):
                S["people"][pid]["health_savings_account_ald_person"] = {y: hp[p]}
        S["tax_units"][f"tu{j}"] = tu
        S["marital_units"][f"mu{j}"] = {"members": ids}
        S["families"][f"f{j}"] = {"members": ids}
        S["spm_units"][f"s{j}"] = {"members": ids}
        S["households"][f"hh{j}"] = {"members": ids, "state_fips": {y: STATE_FIPS[st]}}
    return S


def simulate(cases, year, conversion_as_ira=False, force_standard=True, reform=None, inspect=None):
    """Run one PolicyEngine Simulation over `cases`; return per-case dicts of raw outputs.

    `reform` (optional) is a PolicyEngine parameter-reform dict; `inspect(sim)` (optional) is called on the new
    Simulation, e.g. to read the reformed parameters back (oracles/plan_years_pe.py)."""
    sim = Simulation(situation=build_situation(cases, year, conversion_as_ira, force_standard), reform=reform)
    if inspect is not None:
        inspect(sim)
    n = len(cases)
    tu = {v: np.asarray(sim.calculate(v, year)) for v in TAX_UNIT_VARS}
    pe = {v: np.asarray(sim.calculate(v, year)) for v in PERSON_VARS}
    fs = np.asarray(sim.calculate("filing_status", year, decode_enums=True)).astype(str)
    st = np.asarray(sim.calculate("state_code_str", year)).astype(str)
    itm = np.asarray(sim.calculate("tax_unit_itemizes", year))
    use_tax = np.asarray(sim.calculate("state_use_tax", year)) if "state_use_tax" in sim.tax_benefit_system.variables else None
    assert len(fs) == n and len(st) == n and len(pe["age"]) == 2 * n
    out = []
    for j, c in enumerate(cases):
        people = _people(c)
        # entity order = situation insertion order; verify it
        if st[j] != c["state"]:
            raise RuntimeError(f"{c['id']}: household order mismatch ({st[j]} != {c['state']})")
        for k, p in enumerate(people):
            if int(round(pe["age"][2 * j + k])) != int(c["ages"][p]):
                raise RuntimeError(f"{c['id']}: person order mismatch")
        r = {v: float(tu[v][j]) for v in TAX_UNIT_VARS}
        for v in PERSON_VARS:
            r[v] = [float(pe[v][2 * j + k]) for k in range(2)]
        r["filing_status"] = fs[j]
        r["itemizes"] = bool(itm[j])
        r["state_use_tax"] = None if use_tax is None else float(use_tax[j])
        out.append(r)
    return out


def run_pe(cases, batch, reform_of=None):
    """The oracle: PolicyEngine-US current law, one Simulation per (year, batch).

    `reform_of(case) -> (group_key, reform, inspect)` (optional) lets a caller run cases under parameter
    overrides: cases are grouped by (year, group_key), one Simulation per group and batch.  Without it the
    law is PolicyEngine's own."""
    results = [None] * len(cases)
    by_year = {}
    spec = {}
    for i, c in enumerate(cases):
        key, reform, inspect = reform_of(c) if reform_of else (None, None, None)
        by_year.setdefault((int(c["year"]), key), []).append(i)
        spec[(int(c["year"]), key)] = (reform, inspect)
    for (year, key), idx in sorted(by_year.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        reform, inspect = spec[(year, key)]
        for b in range(0, len(idx), batch):
            part = idx[b:b + batch]
            sub = [cases[i] for i in part]
            main = simulate(sub, year, reform=reform, inspect=inspect)
            conv_pos = [k for k, c in enumerate(sub)
                        if sum(_per_person(c, "roth_conversion", _people(c)).values()) > 0]
            alt = {}
            if conv_pos:
                alt_rows = simulate([sub[k] for k in conv_pos], year, conversion_as_ira=True,
                                    reform=reform, inspect=inspect)
                alt = dict(zip(conv_pos, alt_rows))
            free = simulate(sub, year, force_standard=False, reform=reform, inspect=inspect)
            for k, i in enumerate(part):
                c, r = cases[i], main[k]
                people = _people(c)
                rd = lambda v: round(r[v], 2)
                notes = []
                if r["filing_status"] != "JOINT":
                    notes.append(f"filing_status={r['filing_status']}")
                k401 = _per_person(c, "k401", people)
                for p, eff in zip(people, r["traditional_401k_contributions"]):
                    if abs(eff - k401[p]) > 0.005:
                        notes.append(f"401k deferral of {p} limited to {eff:.2f}")
                res = {
                    "id": c["id"],
                    "agi": rd("adjusted_gross_income"),
                    "taxable_social_security": rd("tax_unit_taxable_social_security"),
                    "taxable_income": rd("taxable_income"),
                    "federal_income_tax": round(r["income_tax"] - r["net_investment_income_tax"], 2),
                    "niit": rd("net_investment_income_tax"),
                    "payroll_tax_employee": round(sum(r["employee_social_security_tax"])
                                                  + sum(r["employee_medicare_tax"]), 2),
                    "additional_medicare_tax": rd("additional_medicare_tax"),
                    "state_income_tax": rd("state_income_tax"),
                    "oracle": ORACLE,
                    "notes": "; ".join(notes),
                    "extra": {
                        "filing_status": r["filing_status"],
                        "standard_deduction": rd("standard_deduction"),
                        "senior_deduction": rd("additional_senior_deduction"),
                        "income_tax_before_credits": rd("income_tax_before_credits"),
                        "refundable_credits": rd("income_tax_refundable_credits"),
                        "income_tax_incl_niit": rd("income_tax"),
                        "state_income_tax_before_refundable_credits":
                            rd("state_income_tax_before_refundable_credits"),
                        "local_income_tax": rd("local_income_tax"),
                        "state_use_tax": None if r["state_use_tax"] is None else round(r["state_use_tax"], 2),
                        "tax_year": year,
                    },
                }
                if k in alt:
                    a = alt[k]
                    res["extra"]["alt_conversion_as_ira_distribution"] = {
                        "agi": round(a["adjusted_gross_income"], 2),
                        "federal_income_tax": round(a["income_tax"] - a["net_investment_income_tax"], 2),
                        "state_income_tax": round(a["state_income_tax"], 2),
                    }
                f = free[k]
                if f["itemizes"]:
                    res["extra"]["alt_policyengine_chooses_itemizing"] = {
                        "taxable_income": round(f["taxable_income"], 2),
                        "federal_income_tax": round(f["income_tax"] - f["net_investment_income_tax"], 2),
                        "state_income_tax": round(f["state_income_tax"], 2),
                    }
                    notes.append("PolicyEngine would itemize (see extra)")
                    res["notes"] = "; ".join(notes)
                results[i] = res
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", type=int, default=400)
    args = ap.parse_args()
    cases = [json.loads(line) for line in sys.stdin if line.strip()]
    if not cases:
        return
    for res in run_pe(cases, args.batch):
        sys.stdout.write(json.dumps(res) + "\n")


if __name__ == "__main__":
    main()
