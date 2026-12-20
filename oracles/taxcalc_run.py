"""Tax-Calculator 6.9.1 oracle adapter (federal only, current law).

Usage (see oracles/INTERFACE.md):

    ~/venvs/taxcalc/bin/python -I oracles/taxcalc_run.py < cases.jsonl > results.jsonl

Reads one case per line on stdin, runs all cases through one Tax-Calculator
`Calculator` (current-law `Policy()`, no growth factors, no weights,
`exact_calculations=True`) for the case's year, and writes one result per line
on stdout, in input order.  This file is the whole adapter: it reads the rules
only through Tax-Calculator and never imports anything from this repository.

Input field mapping (case -> Tax-Calculator `Records` variable)
----------------------------------------------------------------
Tax-Calculator 6.9.1 `records_variables.json` definitions are quoted in [..].

  ages[head], ages[spouse]  -> age_head, age_spouse
        Head = first key of `ages`, spouse = second.  Tax-Calculator gives the
        65+ standard-deduction add-on and the OBBBA senior deduction to
        whoever has age >= 65.
  (filing status)           -> MARS = 2 (joint), XTOT = 2, no dependents
  wages[p] - k401[p]        -> e00200p / e00200s, e00200 = sum
        [e00200p: "Wages, salaries, tips/otime for taxpayer net of pension
        contributions (pencon_p)"].  The case's `wages` are gross (W-2 box 5,
        Medicare wages); the elective 401(k) deferral is taken out here.
  k401[p]                   -> pencon_p / pencon_s
        ["Contributions to defined-contribution pension plans"].
        Tax-Calculator adds pencon back for FICA (EI_PayrollTax:
        gross_ws = e00200 + pencon) and for Form 8959 line 1.
  hsa_contrib (total)       -> e03290 ["Health savings account deduction from
        Form 8889"], an above-the-line deduction (Sch 1 line 13).  The HSA is
        assumed funded outside a cafeteria plan, so wages for FICA stay gross.
  sum ira_distributions[p] + roth_conversion
                            -> e01400 ["Taxable IRA distributions"]
        (a traditional-to-Roth conversion is a taxable IRA distribution,
        Form 1040 line 4b).
  pension (total)           -> e01500 = e01700 (fully taxable pension)
  social_security (total)   -> e02400 ["Total social security (OASDI) benefits"]
  qualified_dividends       -> e00650 and e00600 (qualified dividends are a
        subset of ordinary dividends; Records requires e00600 >= e00650)
  long_term_gains           -> p23250 ["Sch D: Net long-term capital gains"]

  Per-person amounts may be given as {person: amount}, or as one number split
  by the optional `by_person` object (see run_grid.py), else attributed to the
  head.  Tax-Calculator only needs per-person wages and 401(k) amounts;
  everything else is summed.

Output fields (Tax-Calculator calculated variable)
--------------------------------------------------
  agi                      = c00100
  taxable_social_security  = c02500
  taxable_income           = c04800
  federal_income_tax       = c05800 - c07100 - refund
        (regular tax incl. the 0/15/20% schedule, plus AMT, less
        nonrefundable and refundable credits; excludes NIIT, Additional
        Medicare Tax and other Sch 2 taxes)
  niit                     = niit
  payroll_tax_employee     = ptax_was - ptax_er_p - ptax_er_s
        (employee OASDI 6.2% + HI 1.45%; excludes Additional Medicare Tax)
  additional_medicare_tax  = ptax_amc (Form 8959)
  state_income_tax         = null (Tax-Calculator is federal only)
  extra                    = diagnostics: standard deduction, senior deduction,
        regular tax before credits (taxbc), AMT (c09600), credits, iitax.

RULES.md §4's `payroll` equals payroll_tax_employee + additional_medicare_tax.
"""

import json
import sys

import pandas as pd
import taxcalc as tc

ORACLE = "taxcalc-" + tc.__version__


def _people(case):
    people = list(case["ages"].keys())
    if len(people) != 2:
        raise ValueError(f"{case.get('id')}: MFJ needs exactly two people in 'ages'")
    return people


def _per_person(case, key, people):
    """Return {person: amount}.

    A {person: amount} value is used as is.  A bare number is split as given in
    the optional `by_person[key]` (which must add up to it), else it goes to the
    head.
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


def _total(case, key, people):
    return sum(_per_person(case, key, people).values())


def case_to_record(case, recid):
    """Map one case to one Tax-Calculator input row (see module docstring)."""
    people = _people(case)
    head, spouse = people
    wages = _per_person(case, "wages", people)
    k401 = _per_person(case, "k401", people)
    ira = _total(case, "ira_distributions", people) + _total(case, "roth_conversion", people)
    pension = _total(case, "pension", people)
    qdiv = float(case.get("qualified_dividends", 0) or 0)
    return {
        "RECID": recid,
        "MARS": 2,
        "XTOT": 2,
        "age_head": int(case["ages"][head]),
        "age_spouse": int(case["ages"][spouse]),
        "e00200p": wages[head] - k401[head],
        "e00200s": wages[spouse] - k401[spouse],
        "e00200": (wages[head] - k401[head]) + (wages[spouse] - k401[spouse]),
        "pencon_p": k401[head],
        "pencon_s": k401[spouse],
        "e03290": _total(case, "hsa_contrib", people),
        "e01400": ira,
        "e01500": pension,
        "e01700": pension,
        "e02400": _total(case, "social_security", people),
        "e00600": qdiv,
        "e00650": qdiv,
        "p23250": float(case.get("long_term_gains", 0) or 0),
    }


OUT_VARS = ["c00100", "c02500", "c04800", "taxbc", "c09600", "c05800", "c07100", "refund",
            "niit", "ptax_was", "ptax_er_p", "ptax_er_s", "ptax_amc", "iitax", "c09200",
            "othertaxes", "standard", "senior_deduction", "c04470", "qbided"]


def run_taxcalc(cases, policy_of=None):
    """The oracle: run Tax-Calculator once per tax year over all cases of that year.

    `policy_of(case) -> (group_key, make_policy, inspect)` (optional) lets a caller run cases under parameter
    overrides (oracles/plan_years_taxcalc.py): cases are grouped by (year, group_key), `make_policy(year)` returns
    the `Policy` and `inspect(calc)` is called on the Calculator.  Without it the law is Tax-Calculator's own."""
    results = [None] * len(cases)
    by_year = {}
    spec = {}
    for i, c in enumerate(cases):
        key, make_policy, inspect = policy_of(c) if policy_of else (None, None, None)
        by_year.setdefault((int(c["year"]), key), []).append(i)
        spec[(int(c["year"]), key)] = (make_policy, inspect)
    for (year, key), idx in sorted(by_year.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        make_policy, inspect = spec[(year, key)]
        df = pd.DataFrame([case_to_record(cases[i], k + 1) for k, i in enumerate(idx)])
        recs = tc.Records(data=df, start_year=year, gfactors=None, weights=None,
                          adjust_ratios=None, exact_calculations=True)
        pol = make_policy(year) if make_policy else tc.Policy()
        calc = tc.Calculator(policy=pol, records=recs, verbose=False)
        assert calc.current_year == year
        if inspect is not None:
            inspect(calc)
        calc.calc_all()
        out = calc.dataframe(OUT_VARS)
        for k, i in enumerate(idx):
            r = out.iloc[k]
            f = lambda v: round(float(r[v]), 2)
            results[i] = {
                "id": cases[i]["id"],
                "agi": f("c00100"),
                "taxable_social_security": f("c02500"),
                "taxable_income": f("c04800"),
                "federal_income_tax": round(float(r["c05800"] - r["c07100"] - r["refund"]), 2),
                "niit": f("niit"),
                "payroll_tax_employee": round(float(r["ptax_was"] - r["ptax_er_p"] - r["ptax_er_s"]), 2),
                "additional_medicare_tax": f("ptax_amc"),
                "state_income_tax": None,
                "oracle": ORACLE,
                "notes": "",
                "extra": {
                    "standard_deduction": f("standard"),
                    "senior_deduction": f("senior_deduction"),
                    "itemized_deductions": f("c04470"),
                    "qbi_deduction": f("qbided"),
                    "regular_tax_before_credits": f("taxbc"),
                    "amt": f("c09600"),
                    "nonrefundable_credits": f("c07100"),
                    "refundable_credits": f("refund"),
                    "iitax": f("iitax"),
                    "tax_year": year,
                },
            }
            notes = []
            if r["c09600"] > 0:
                notes.append("AMT applies")
            if r["c07100"] > 0 or r["refund"] > 0:
                notes.append("credits applied")
            results[i]["notes"] = "; ".join(notes)
    return results


def main():
    cases = [json.loads(line) for line in sys.stdin if line.strip()]
    if not cases:
        return
    for res in run_taxcalc(cases):
        sys.stdout.write(json.dumps(res, sort_keys=False) + "\n")


if __name__ == "__main__":
    main()
