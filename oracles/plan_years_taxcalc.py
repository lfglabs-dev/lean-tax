"""Tax-Calculator oracle adapter for the plan-year audit (federal only).

Usage (see oracles/INTERFACE.md for the case format; audit/plans.sh runs this):

    ~/venvs/taxcalc/bin/python -I oracles/plan_years_taxcalc.py [--unpinned] < cases.jsonl > results.jsonl

Runs the actual tax years of the winning plans through Tax-Calculator.  A case is the usual one-year case plus an
optional `pins` object (written by audit/check_plans.py from the model's own per-year numbers).

  default (PINNED)   the parameters Tax-Calculator indexes by itself are overridden, for the case's year only, with
                     the model's numbers for that year, through Tax-Calculator's documented reform mechanism
                     (`Policy.implement_reform({param: {year: value}})`).  Rules stay Tax-Calculator's.
                       II_brk1..II_brk6 [joint]  <- model brackets 2..7 lower bounds   (rates are not overridden)
                       STD [joint]               <- model standard deduction
                       STD_Aged [joint]          <- model 65+ add-on per person
                       CG_brk1, CG_brk2 [joint]  <- model capital-gains breakpoints (0%/15%, 15%/20%)
                       SS_Earnings_c             <- model Social Security wage base
                     Every override is read back from the Calculator after it is built
                     (`Calculator.policy_param`) and the run stops if a value differs.  The overrides, with
                     Tax-Calculator's own value for comparison, and the rate check are in `extra.pins`.
  --unpinned         Tax-Calculator's own projected parameters, nothing overridden.

This file imports only taxcalc_run.py (same folder) and taxcalc; nothing from the model.
"""
import json
import os
import sys
from fractions import Fraction

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np  # noqa: E402
import taxcalc as tc  # noqa: E402
import taxcalc_run  # noqa: E402

JOINT = 1  # column of the MARS-indexed parameter arrays: [single, joint, separate, head, widow(er)]


def fl(x):
    return float(Fraction(x))


def wanted(pin):
    """{taxcalc parameter: (column or None, value)} from the model's federal pin."""
    f = pin["fed"]
    w = {}
    for i, (lo, _rate) in enumerate(f["brackets"][1:], start=1):
        w[f"II_brk{i}"] = (JOINT, fl(lo))
    w["STD"] = (JOINT, fl(f["std"]))
    w["STD_Aged"] = (JOINT, fl(f["add65"]))
    w["CG_brk1"] = (JOINT, fl(f["cg"][1][0]))
    w["CG_brk2"] = (JOINT, fl(f["cg"][2][0]))
    w["SS_Earnings_c"] = (None, fl(f["ssWageBase"]))
    return w


def current(pol_or_calc, name, col):
    v = np.asarray(pol_or_calc(name) if callable(pol_or_calc) else getattr(pol_or_calc, name)).ravel()
    return float(v[col] if col is not None else v[0])


def make_policy_factory(pin):
    def make(year):
        pol = tc.Policy()
        pol.set_year(year)
        reform = {}
        for name, (col, val) in wanted(pin).items():
            arr = np.asarray(getattr(pol, name)).ravel().astype(float)
            if col is not None:
                arr[col] = val
            else:
                arr = np.array([val])
            reform[name] = {str(year): [float(a) for a in arr] if col is not None else float(arr[0])}
        pol = tc.Policy()
        pol.implement_reform(reform, print_warnings=False, raise_errors=True)
        return pol
    return make


def main():
    unpinned = "--unpinned" in sys.argv[1:]
    cases = [json.loads(line) for line in sys.stdin if line.strip()]
    if not cases:
        return
    readback = {}

    def policy_of(c):
        if unpinned or not c.get("pins"):
            return ("own", None, None)
        pin = c["pins"]
        key = json.dumps(pin["fed"], sort_keys=True)

        def inspect(calc):
            year = calc.current_year
            base = tc.Policy()
            base.set_year(year)
            rows, rates_ok = [], True
            for name, (col, val) in wanted(pin).items():
                got = current(calc.policy_param, name, col)
                if abs(got - val) > 1e-6:
                    raise SystemExit(f"{year} {name}: override did not take effect (read back {got}, wanted {val})")
                rows.append({"param": name, "taxcalc_own": current(base, name, col), "model": val,
                             "read_back": got})
            for i, (_lo, rate) in enumerate(pin["fed"]["brackets"], start=1):
                if abs(current(calc.policy_param, f"II_rt{i}", None) - fl(rate)) > 1e-9:
                    rates_ok = False
            readback[(year, key)] = {"overrides": rows, "bracket_rates_equal": rates_ok}
        return (key, make_policy_factory(pin), inspect)

    results = taxcalc_run.run_taxcalc(cases, policy_of)
    for c, r in zip(cases, results):
        pin = c.get("pins")
        if pin and not unpinned:
            r["extra"]["pins"] = readback[(int(c["year"]), json.dumps(pin["fed"], sort_keys=True))]
        r["extra"]["mode"] = "unpinned" if unpinned or not c.get("pins") else "pinned"
        r["oracle"] = taxcalc_run.ORACLE
        sys.stdout.write(json.dumps(r) + "\n")


if __name__ == "__main__":
    main()
