# SPDX-License-Identifier: AGPL-3.0-or-later
# This adapter imports policyengine-us (AGPL-3.0) through pe_run.py, so it carries that license; see NOTICE.
"""PolicyEngine-US oracle adapter for the plan-year audit (federal + state income tax).

Usage (see oracles/INTERFACE.md for the case format; audit/plans.sh runs this):

    ~/venvs/pe/bin/python -I oracles/plan_years_pe.py [--unpinned] [--batch N] < cases.jsonl > results.jsonl

Runs the actual tax years of the winning plans through PolicyEngine-US.  A case is the usual one-year case plus an
optional `pins` object (written by audit/check_plans.py from the model's own per-year numbers).

  default (PINNED)   the parameters PolicyEngine indexes by itself are overridden, for the case's year only, with
                     the model's numbers for that year, through PolicyEngine's documented parameter-reform
                     mechanism (`Simulation(reform={"<parameter path>": {"YYYY-01-01.YYYY-12-31": value}})`):
                       gov.irs.income.bracket.thresholds.{1..6}.JOINT   <- model brackets 2..7 lower bounds
                       gov.irs.deductions.standard.amount.JOINT         <- model standard deduction
                       gov.irs.deductions.standard.aged_or_blind.amount.JOINT <- model 65+ add-on per person
                       gov.irs.capital_gains.thresholds.{1,2}.JOINT     <- model capital-gains breakpoints
                       gov.irs.payroll.social_security.cap              <- model Social Security wage base
                     and, for a state the model indexes (only California has a mapping here):
                       gov.states.ca.tax.income.rates.joint[i].threshold <- model brackets with the same rate
                           (rates below 12%: above that the model folds the 1% Behavioral Health Services Tax
                           into its brackets, PolicyEngine keeps it apart)
                       gov.states.ca.tax.income.deductions.standard.amount.JOINT <- model standard deduction
                       gov.states.ca.tax.income.exemptions.amount        <- model exemption credit per person
                       gov.states.ca.tax.income.exemptions.phase_out.start.JOINT <- model credit phase-out start
                     Every override is read back from the Simulation's parameters (`parameters(instant)`) and
                     the run stops if a value differs.  The overrides, with PolicyEngine's own value, are in
                     `extra.pins`; an indexed state with no mapping is listed in `extra.pins.state_unpinned`.
  --unpinned         PolicyEngine's own projected parameters, nothing overridden.
"""
import argparse
import json
import os
import sys
from fractions import Fraction

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pe_run  # noqa: E402
from policyengine_us import CountryTaxBenefitSystem  # noqa: E402

_BASE = None


def base_params(year):
    global _BASE
    if _BASE is None:
        _BASE = CountryTaxBenefitSystem()
    return _BASE.parameters(f"{year}-01-01")


def fl(x):
    return float(Fraction(x))


def walk(node, path):
    for k in path.split("."):
        node = getattr(node, k)
    return node


def scale_get(P, scale_path, i):
    """(threshold, rate) of bracket i of a marginal-rate scale at an instant."""
    s = walk(P, scale_path)
    return float(s.thresholds[i]), float(s.rates[i])


def wanted_federal(pin):
    f = pin["fed"]
    w = [(f"gov.irs.income.bracket.thresholds.{i}.JOINT", fl(lo)) for i, (lo, _r) in enumerate(f["brackets"][1:], 1)]
    w += [("gov.irs.deductions.standard.amount.JOINT", fl(f["std"])),
          ("gov.irs.deductions.standard.aged_or_blind.amount.JOINT", fl(f["add65"])),
          ("gov.irs.capital_gains.thresholds.1.JOINT", fl(f["cg"][1][0])),
          ("gov.irs.capital_gains.thresholds.2.JOINT", fl(f["cg"][2][0])),
          ("gov.irs.payroll.social_security.cap", fl(f["ssWageBase"]))]
    return w


def wanted_state(pin, year):
    """(param, value) list and (scale param, index, value, rate) list for the state; and the unpinned note."""
    st = pin.get("state")
    if not st or not any(st["indexing"].values()):
        return [], [], None
    code = st["code"]
    if code != "CA":
        return [], [], f"{code} is indexed in the model but this adapter has no PolicyEngine mapping for it"
    sy = st["stateYear"]
    ix = st["indexing"]
    plain, scales = [], []
    if ix.get("deductions"):
        plain.append(("gov.states.ca.tax.income.deductions.standard.amount.JOINT", fl(sy["stdAmt"])))
    if ix.get("credits"):
        if st.get("personalCredit") is not None:
            plain.append(("gov.states.ca.tax.income.exemptions.amount", fl(st["personalCredit"])))
        if sy.get("creditPhaseThr") is not None:
            plain.append(("gov.states.ca.tax.income.exemptions.phase_out.start.JOINT", fl(sy["creditPhaseThr"])))
    if ix.get("brackets"):
        P = base_params(pin["year"])
        scale = walk(P, "gov.states.ca.tax.income.rates.joint")
        seen = set()
        for i, rate in enumerate(scale.rates):
            if float(rate) in seen:          # PolicyEngine repeats a rate in later years: pin its first bracket only
                continue
            seen.add(float(rate))
            if i == 0 or float(rate) >= 0.12:
                continue
            hits = [lo for lo, r in sy["brackets"] if abs(fl(r) - float(rate)) < 1e-9]
            if len(hits) == 1:
                scales.append(("gov.states.ca.tax.income.rates.joint", i, fl(hits[0]), float(rate)))
    return plain, scales, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", type=int, default=400)
    ap.add_argument("--unpinned", action="store_true")
    args = ap.parse_args()
    cases = [json.loads(line) for line in sys.stdin if line.strip()]
    if not cases:
        return
    readback = {}
    notes = {}      # year -> {state: why it is not pinned}

    # One Simulation (and so one derived tax-benefit system) per year: the overrides of every state that occurs in
    # that year are applied together (a California override does not touch a Florida household), and read back.
    merged = {}
    if not args.unpinned:
        for c in cases:
            if not c.get("pins"):
                continue
            year = int(c["year"])
            pin = dict(c["pins"], year=year)
            m = merged.setdefault(year, {"fed": pin["fed"], "plain": {}, "scales": {}})
            if m["fed"] != pin["fed"]:
                raise SystemExit(f"{year}: the federal numbers differ between scenarios")
            plain, scales, note = wanted_state(pin, year)
            for p, v in plain:
                if m["plain"].setdefault(p, v) != v:
                    raise SystemExit(f"{year}: two different values for {p}")
            for scale, i, v, rate in scales:
                if m["scales"].setdefault((scale, i), (v, rate))[0] != v:
                    raise SystemExit(f"{year}: two different values for {scale}[{i}]")
            if note:
                notes.setdefault(year, {})[pin["state"]["code"]] = note

    def reform_of(c):
        if args.unpinned or not c.get("pins"):
            return ("own", None, None)
        year = int(c["year"])
        key = year
        m = merged[year]
        period = f"{year}-01-01.{year}-12-31"
        plain = wanted_federal(dict(c["pins"], year=year)) + sorted(m["plain"].items())
        sc = [(s, i, v, r) for (s, i), (v, r) in sorted(m["scales"].items())]
        unpinned_note = "; ".join(notes.get(year, {}).values()) or None
        reform = {p: {period: v} for p, v in plain}
        for scale, i, v, _rate in sc:
            reform[f"{scale}[{i}].threshold"] = {period: v}

        def inspect(sim):
            P = sim.tax_benefit_system.parameters(f"{year}-01-01")
            rows = []
            for p, v in plain:
                got = float(walk(P, p))
                if abs(got - v) > 1e-6:
                    raise SystemExit(f"{year} {p}: override did not take effect (read back {got}, wanted {v})")
                rows.append({"param": p, "policyengine_own": float(walk(base_params(year), p)), "model": v,
                             "read_back": got})
            for scale, i, v, rate in sc:
                got, got_rate = scale_get(P, scale, i)
                if abs(got - v) > 1e-6 or abs(got_rate - rate) > 1e-9:
                    raise SystemExit(f"{year} {scale}[{i}]: override did not take effect (read back {got})")
                rows.append({"param": f"{scale}[{i}].threshold (rate {rate})",
                             "policyengine_own": scale_get(base_params(year), scale, i)[0], "model": v,
                             "read_back": got})
            rates_ok = all(abs(float(walk(P, f"gov.irs.income.bracket.rates.{i}")) - fl(r)) < 1e-9
                           for i, (_lo, r) in enumerate(m["fed"]["brackets"], 1))
            readback[(year, key)] = {"overrides": rows, "bracket_rates_equal": rates_ok,
                                     "state_unpinned": unpinned_note}
        return (key, reform, inspect)

    results = pe_run.run_pe(cases, args.batch, reform_of)
    for c, r in zip(cases, results):
        pinned = bool(c.get("pins")) and not args.unpinned
        if pinned:
            r["extra"]["pins"] = readback[(int(c["year"]), int(c["year"]))]
        r["extra"]["mode"] = "pinned" if pinned else "unpinned"
        sys.stdout.write(json.dumps(r) + "\n")


if __name__ == "__main__":
    main()
