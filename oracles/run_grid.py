"""Test-case grid for the one-year oracles (standard library only).

    python3 -I oracles/run_grid.py grid [--year 2026] > oracles/out/grid.jsonl
    python3 -I oracles/run_grid.py merge grid.jsonl taxcalc.jsonl pe.jsonl > results.csv
    python3 -I oracles/run_grid.py summary grid.jsonl taxcalc.jsonl pe.jsonl

`grid` writes cases in the format of oracles/INTERFACE.md.  Every case is a
married couple filing jointly, no dependents, full-year residents of `state`.
The grid is deterministic (no randomness): re-running it gives the same file.

Blocks (id prefix after the state code):
  W   wages-only working years (both or one spouse 65+ while working), with
      401(k) deferrals, HSA contributions, small dividends/gains, optional
      Roth conversion.                               7 detailed states
  R   retirement years: IRA withdrawals, Roth conversions, Social Security,
      a pension, dividends and gains.                7 detailed states
  G   dividend / capital-gain heavy years.           7 detailed states
  CW, CR, CG, TL  a coarser version of W/R/G plus a household-timeline-like
      sequence (ages and incomes like 2026..2031, all under one year's law).
                                                     all 50 states + DC
  P-*  exact cliff probes (field `probe` gives the kind and target):
      IRMAA   MAGI 217,999 / 218,000 / 218,001 (Part B/D IRMAA tier 1,
              "greater than $218,000"), three income mixes; plus the other
              2026 MFJ tier edges (274k, 342k, 410k, 750k).  No oracle computes
              IRMAA: these cases exist so the model's MAGI at the edge can be
              checked against the oracles' AGI.
      NIIT    MAGI 249,999 / 250,000 / 250,001 with investment income.
      AMT     Medicare wages 249,999 / 250,000 / 250,001 (Additional Medicare
              Tax threshold).
      SEN     senior-deduction phase-out edges (MAGI 150k, 250k), one or two
              spouses 65+.
      SSB     Social Security provisional income at 32,000 and 44,000 +/- 1.
      CG0     taxable income at the top of the 0% capital-gains bracket.
      AGE     age 64 vs 65 for the 65+ add-on and the senior deduction.
                                                     7 detailed states
      WACG    Washington long-term gains just below / at / above the 2026
              WA capital-gains standard deduction, and at the $1M surcharge
              edge.                                  WA only

Per-person split.  INTERFACE.md gives `pension`, `social_security`,
`hsa_contrib` and `roth_conversion` as household totals; the grid keeps those
totals and adds `by_person` with the split, because state retirement
exclusions are per person.  Adapters use `by_person` when present.  Roth
conversions are always Jack's (household.json: only Jack converts).

Amounts are whole dollars.  `year` is the law year (2026 by default); `like_year`
only says which household year a timeline case imitates.
"""

import csv
import io
import json
import sys

PEOPLE = ("jack", "jill")
DETAILED = ["CA", "TX", "FL", "WA", "PA", "IL", "NY"]
ALL_STATES = ["AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL",
              "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE",
              "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD",
              "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY"]

# Washington capital gains excise tax, standard deduction for tax year 2026: one
# amount per individual or per married couple/domestic partners (RCW 82.87.060(1)),
# inflation-adjusted under RCW 82.87.150.  WA DOR "Updated Amounts" table:
# 2022 250,000 / 2023 262,000 / 2024 270,000 / 2025 278,000 / 2026 290,000.
WA_STD_DED_2026 = 290000
WA_STD_DED_SOURCE = ("https://dor.wa.gov/taxes-rates/other-taxes/capital-gains-tax/"
                     "do-you-owe-capital-gains-tax")
# RCW 82.87.040(1)(b): additional 2.9% on Washington capital gains (i.e. after the
# deductions of RCW 82.87.060) above $1,000,000, from 2025.
WA_SURCHARGE_OVER = 1000000

# 2026 MFJ IRMAA edges (CMS 2026 Part B premium fact sheet)
IRMAA_EDGES = [218000, 274000, 342000, 410000, 750000]


def mk(cid, state, year, ages, wages=(0, 0), k401=(0, 0), hsa=(0, 0), pension=(0, 0),
       ss=(0, 0), ira=(0, 0), conv=0, qd=0, ltcg=0, block="", probe=None, like_year=None):
    """Build one case. Tuples are (jack, jill)."""
    per = lambda t: {p: int(v) for p, v in zip(PEOPLE, t)}
    for t in (wages, k401, hsa, pension, ss, ira):
        assert min(t) >= 0
    assert conv >= 0 and qd >= 0 and ltcg >= 0
    for w, k in zip(wages, k401):
        assert k == 0 or w >= k, "401(k) deferral needs wages"
    c = {
        "id": cid, "year": year, "state": state,
        "ages": per(ages),
        "wages": per(wages), "k401": per(k401),
        "hsa_contrib": int(sum(hsa)),
        "pension": int(sum(pension)),
        "social_security": int(sum(ss)),
        "ira_distributions": per(ira),
        "roth_conversion": int(conv),
        "qualified_dividends": int(qd), "long_term_gains": int(ltcg),
        "by_person": {"hsa_contrib": per(hsa), "pension": per(pension),
                      "social_security": per(ss), "roth_conversion": per((conv, 0))},
        "block": block,
    }
    if probe:
        c["probe"] = probe
    if like_year:
        c["like_year"] = like_year
    return c


def magi_no_ss(c):
    """AGI when there is no Social Security (exact; used to aim the probes)."""
    w = sum(c["wages"].values()) - sum(c["k401"].values()) - c["hsa_contrib"]
    return (w + c["pension"] + sum(c["ira_distributions"].values()) + c["roth_conversion"]
            + c["qualified_dividends"] + c["long_term_gains"])


def detailed_blocks(st, year):
    out = []
    n = 0
    # W: working years
    for ages in [(63, 60), (65, 62)]:
        for tot in [60000, 120000, 180000, 240000, 320000]:
            wj = round(tot * 0.55)
            wages = (wj, tot - wj)
            for k in [0, 15000]:
                for hsa in [(0, 0), (4000, 4000)]:
                    for qd, lt in [(0, 0), (2500, 10000)]:
                        for conv in [0, 50000]:
                            n += 1
                            out.append(mk(f"{st}-W-{n:04d}", st, year, ages, wages=wages, k401=(k, 0),
                                          hsa=hsa, qd=qd, ltcg=lt, conv=conv, block="W"))
    # R: retirement years
    n = 0
    for ages in [(66, 63), (68, 65)]:
        for ira in [0, 30000, 80000]:
            for conv in [0, 50000, 100000]:
                for ss in [(0, 0), (0, 20000), (36000, 20000)]:
                    for pen in [0, 24000]:
                        for qd, lt in [(1500, 0), (5000, 20000)]:
                            n += 1
                            out.append(mk(f"{st}-R-{n:04d}", st, year, ages, ira=(ira, 0), conv=conv,
                                          ss=ss, pension=(0, pen), qd=qd, ltcg=lt, block="R"))
    # G: dividend / gain heavy
    n = 0
    for ages in [(63, 60), (66, 63)]:
        for qd in [10000, 40000]:
            for lt in [25000, 100000, 250000, 600000]:
                for base in ["none", "ira", "wages"]:
                    kw = {}
                    if base == "ira":
                        kw = {"ira": (40000, 0)}
                    elif base == "wages":
                        kw = {"wages": (100000, 80000), "k401": (15000, 0), "hsa": (4000, 4000)}
                    n += 1
                    out.append(mk(f"{st}-G-{n:04d}", st, year, ages, qd=qd, ltcg=lt, block="G", **kw))
    return out


def coarse_blocks(st, year):
    out = []
    n = 0
    for tot in [80000, 180000, 300000]:
        wj = round(tot * 0.55)
        for conv in [0, 50000]:
            n += 1
            out.append(mk(f"{st}-CW-{n:03d}", st, year, (63, 60), wages=(wj, tot - wj), k401=(15000, 0),
                          hsa=(4000, 4000), qd=2500, ltcg=10000, conv=conv, block="CW"))
    n = 0
    for ages in [(66, 63), (68, 65)]:
        for ira in [30000, 80000]:
            for conv in [0, 100000]:
                for ss in [(0, 20000), (36000, 20000)]:
                    for pen in [0, 24000]:
                        n += 1
                        out.append(mk(f"{st}-CR-{n:03d}", st, year, ages, ira=(ira, 0), conv=conv, ss=ss,
                                      pension=(0, pen), qd=5000, ltcg=20000, block="CR"))
    n = 0
    for lt in [50000, 250000]:
        n += 1
        out.append(mk(f"{st}-CG-{n:03d}", st, year, (66, 63), ira=(40000, 0), qd=20000, ltcg=lt,
                      block="CG"))
    # TL: household-timeline-like years (ages/incomes like 2026..2031; law of `year`)
    tl = [
        (2026, (63, 60), dict(wages=(100000, 80000), k401=(15000, 0), hsa=(4000, 4000), qd=2600, ltcg=10000, conv=50000)),
        (2027, (64, 61), dict(wages=(100000, 80000), k401=(15000, 0), hsa=(4000, 4000), qd=2700, ltcg=10000, conv=50000)),
        (2028, (65, 62), dict(wages=(100000, 85000), hsa=(0, 4000), ss=(0, 12700), qd=2800, ltcg=10000)),
        (2029, (66, 63), dict(hsa=(0, 4000), ss=(0, 14200), ira=(40000, 0), conv=80000, qd=2900, ltcg=15000)),
        (2030, (67, 64), dict(hsa=(0, 4000), ss=(0, 14600), ira=(40000, 0), conv=80000, qd=3000, ltcg=15000)),
        (2031, (68, 65), dict(ss=(0, 15000), pension=(0, 22000), ira=(40000, 0), conv=80000, qd=3100, ltcg=15000)),
    ]
    for ly, ages, kw in tl:
        out.append(mk(f"{st}-TL-{ly}", st, year, ages, block="TL", like_year=ly, **kw))
    return out


def probe_blocks(st, year):
    out = []

    def add(kind, tag, target, c):
        c["probe"] = {"kind": kind, "variant": tag, "target": target}
        c["block"] = "P"
        out.append(c)

    # IRMAA tier 1 (and other tier edges), MAGI = AGI here (no tax-exempt interest)
    for target in [217999, 218000, 218001]:
        c = mk("", st, year, (66, 63), qd=5000, ltcg=10000, ira=(target - 15000, 0))
        assert magi_no_ss(c) == target
        c["id"] = f"{st}-P-IRMAA-{target}-ret"; add("irmaa", "ret", target, c)
        # with Social Security: 85% taxable (checked below with the statutory formula)
        ss = (36000, 20000)
        taxable_ss = 0.85 * sum(ss)
        other = target - taxable_ss - 15000 - 24000
        c = mk(f"{st}-P-IRMAA-{target}-ss", st, year, (68, 65), ss=ss, pension=(0, 24000),
               qd=5000, ltcg=10000, ira=(other, 0))
        assert other == int(other)
        pi = magi_no_ss(c) + 0.5 * sum(ss)
        assert min(0.85 * sum(ss), 0.85 * max(0, pi - 44000) + min(0.5 * sum(ss), 0.5 * 12000)) == taxable_ss
        assert magi_no_ss(c) + taxable_ss == target
        add("irmaa", "ss", target, c)
        c = mk(f"{st}-P-IRMAA-{target}-work", st, year, (63, 60), wages=(100000, 80000), k401=(15000, 0),
               hsa=(4000, 4000), qd=2500, ltcg=10000, conv=target - 169500)
        assert magi_no_ss(c) == target
        add("irmaa", "work", target, c)
    for edge in IRMAA_EDGES[1:]:
        for target in [edge - 1, edge, edge + 1]:
            c = mk(f"{st}-P-IRMAA-{target}-ret", st, year, (66, 63), qd=5000, ltcg=10000,
                   ira=(target - 15000, 0))
            add("irmaa", "ret", target, c)
    # NIIT threshold with investment income
    for target in [249999, 250000, 250001]:
        c = mk(f"{st}-P-NIIT-{target}-ret", st, year, (66, 63), qd=10000, ltcg=40000, ira=(target - 50000, 0))
        assert magi_no_ss(c) == target
        add("niit", "ret", target, c)
        c = mk(f"{st}-P-NIIT-{target}-work", st, year, (63, 60), wages=(100000, 80000), k401=(15000, 0),
               hsa=(4000, 4000), qd=10000, ltcg=40000, conv=target - 207000)
        assert magi_no_ss(c) == target
        add("niit", "work", target, c)
    # Additional Medicare Tax: Medicare wages (gross; 401(k) deferrals stay in)
    for target in [249999, 250000, 250001]:
        c = mk(f"{st}-P-AMT-{target}", st, year, (63, 60), wages=(150000, target - 150000),
               k401=(24500, 0), qd=2500)
        add("addl_medicare", "wages", target, c)
    # Senior deduction phase-out (one or two spouses 65+)
    for ages, tag in [((66, 65), "two"), ((66, 63), "one")]:
        for target in [149999, 150000, 150001, 249999, 250001]:
            c = mk(f"{st}-P-SEN-{target}-{tag}", st, year, ages, qd=5000, ltcg=10000, ira=(target - 15000, 0))
            assert magi_no_ss(c) == target
            add("senior_ded", tag, target, c)
    # Social Security provisional income edges (half of benefits = 10,000)
    for pi in [31999, 32001, 43999, 44001]:
        c = mk(f"{st}-P-SSB-{pi}", st, year, (66, 63), ss=(0, 20000), ira=(pi - 10000 - 1000, 0), qd=1000)
        assert magi_no_ss(c) + 10000 == pi
        add("ss_provisional", "ira", pi, c)
    # 0% capital-gains bracket top: TI = 98,900 +/- 1 (std 32,200, no one 65+)
    for ti in [98899, 98900, 98901]:
        c = mk(f"{st}-P-CG0-{ti}", st, year, (63, 60), ira=(ti + 32200 - 50000, 0), qd=10000, ltcg=40000)
        add("cg0_top", "ira", ti, c)
    # Age 64 vs 65
    for a in [64, 65]:
        c = mk(f"{st}-P-AGE-{a}", st, year, (a, 60), ira=(60000, 0), qd=5000, ltcg=5000)
        add("age65", "head", a, c)
    return out


def wa_probes(year):
    out = []
    d = WA_STD_DED_2026
    for lt in [d - 1, d, d + 1, d + 1000]:
        for tag, kw in [("ret", dict(ages=(66, 63), ira=(50000, 0), qd=5000)),
                        ("work", dict(ages=(63, 60), wages=(100000, 80000), k401=(15000, 0), qd=2500))]:
            ages = kw.pop("ages")
            c = mk(f"WA-P-WACG-{lt}-{tag}", "WA", year, ages, ltcg=lt, block="P", **kw)
            c["probe"] = {"kind": "wa_cg_std_ded", "variant": tag, "target": lt,
                          "wa_std_ded_2026": d, "source": WA_STD_DED_SOURCE}
            out.append(c)
    for lt in [d + WA_SURCHARGE_OVER - 1, d + WA_SURCHARGE_OVER, d + WA_SURCHARGE_OVER + 1]:
        c = mk(f"WA-P-WACG-{lt}-ret", "WA", year, (66, 63), ira=(50000, 0), qd=5000, ltcg=lt, block="P")
        c["probe"] = {"kind": "wa_cg_surcharge", "variant": "ret", "target": lt,
                      "wa_std_ded_2026": d, "source": WA_STD_DED_SOURCE}
        out.append(c)
    return out


def make_grid(year):
    cases = []
    for st in DETAILED:
        cases += detailed_blocks(st, year)
        cases += probe_blocks(st, year)
    cases += wa_probes(year)
    for st in ALL_STATES:
        cases += coarse_blocks(st, year)
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), "duplicate ids"
    return cases


# ---------------------------------------------------------------- merge / summary

FIELDS = ["agi", "taxable_social_security", "taxable_income", "federal_income_tax", "niit",
          "payroll_tax_employee", "additional_medicare_tax", "state_income_tax"]


def _load(path):
    with open(path) as f:
        return {r["id"]: r for r in (json.loads(l) for l in f if l.strip())}


def merge(grid_path, tc_path, pe_path, out=sys.stdout):
    grid = [json.loads(l) for l in open(grid_path) if l.strip()]
    tc, pe = _load(tc_path), _load(pe_path)
    cols = ["id", "state", "year", "block", "probe_kind", "probe_variant", "probe_target", "like_year",
            "age_jack", "age_jill", "wages_jack", "wages_jill", "k401_jack", "k401_jill", "hsa_contrib",
            "pension", "social_security", "ira_jack", "ira_jill", "roth_conversion",
            "qualified_dividends", "long_term_gains"]
    cols += [f"tc_{f}" for f in FIELDS if f != "state_income_tax"]
    cols += [f"pe_{f}" for f in FIELDS]
    cols += ["pe_state_income_tax_before_refundable_credits",
             "pe_state_income_tax_conv_as_ira", "pe_itemizing_federal_income_tax",
             "pe_itemizing_state_income_tax", "pe_local_income_tax",
             "tc_senior_deduction", "pe_senior_deduction", "tc_standard_deduction", "pe_standard_deduction",
             "tc_amt", "tc_credits", "max_abs_fed_diff", "tc_notes", "pe_notes"]
    w = csv.writer(out, lineterminator="\n")
    w.writerow(cols)
    for c in grid:
        t, p = tc.get(c["id"], {}), pe.get(c["id"], {})
        pr = c.get("probe", {})
        te, pex = t.get("extra", {}), p.get("extra", {})
        diffs = [abs(t[f] - p[f]) for f in FIELDS[:-1]
                 if t.get(f) is not None and p.get(f) is not None]
        row = [c["id"], c["state"], c["year"], c.get("block", ""), pr.get("kind", ""), pr.get("variant", ""),
               pr.get("target", ""), c.get("like_year", ""),
               c["ages"]["jack"], c["ages"]["jill"], c["wages"]["jack"], c["wages"]["jill"],
               c["k401"]["jack"], c["k401"]["jill"], c["hsa_contrib"], c["pension"], c["social_security"],
               c["ira_distributions"]["jack"], c["ira_distributions"]["jill"], c["roth_conversion"],
               c["qualified_dividends"], c["long_term_gains"]]
        row += [t.get(f) for f in FIELDS if f != "state_income_tax"]
        row += [p.get(f) for f in FIELDS]
        itm = pex.get("alt_policyengine_chooses_itemizing", {})
        row += [pex.get("state_income_tax_before_refundable_credits"),
                pex.get("alt_conversion_as_ira_distribution", {}).get("state_income_tax", ""),
                itm.get("federal_income_tax", ""), itm.get("state_income_tax", ""),
                pex.get("local_income_tax"),
                te.get("senior_deduction"), pex.get("senior_deduction"),
                te.get("standard_deduction"), pex.get("standard_deduction"),
                te.get("amt"), (te.get("nonrefundable_credits") or 0) + (te.get("refundable_credits") or 0),
                round(max(diffs), 2) if diffs else "", t.get("notes", ""), p.get("notes", "")]
        w.writerow(["" if v is None else v for v in row])


def summary(grid_path, tc_path, pe_path):
    grid = [json.loads(l) for l in open(grid_path) if l.strip()]
    tc, pe = _load(tc_path), _load(pe_path)
    missing_tc = [c["id"] for c in grid if c["id"] not in tc]
    missing_pe = [c["id"] for c in grid if c["id"] not in pe]
    print(f"cases {len(grid)}; taxcalc results {len(tc)}; pe results {len(pe)}; "
          f"missing tc {len(missing_tc)}, pe {len(missing_pe)}")
    for f in FIELDS[:-1]:
        d = [(abs(tc[c['id']][f] - pe[c['id']][f]), c["id"]) for c in grid
             if c["id"] in tc and c["id"] in pe]
        big = [x for x in d if x[0] > 1.0]
        worst = max(d) if d else (0, "")
        print(f"  {f:26s} |tc-pe|>$1 in {len(big):5d} cases; max {worst[0]:.2f} ({worst[1]})")
    conv = [r for r in pe.values() if "alt_conversion_as_ira_distribution" in r.get("extra", {})]
    dif = [r for r in conv if abs(r["extra"]["alt_conversion_as_ira_distribution"]["state_income_tax"]
                                  - r["state_income_tax"]) > 1.0]
    states = sorted({r["id"].split("-")[0] for r in dif})
    print(f"  PE state tax changes when the Roth conversion is entered as an IRA distribution: "
          f"{len(dif)} of {len(conv)} cases; states {states}")
    notes = {}
    for r in list(tc.values()) + list(pe.values()):
        for n in filter(None, (r.get("notes") or "").split("; ")):
            key = n.split(" limited")[0] if "limited" in n else n
            notes[(r["oracle"], key)] = notes.get((r["oracle"], key), 0) + 1
    for (o, n), k in sorted(notes.items()):
        print(f"  note [{o}] {n}: {k}")


def main(argv):
    if not argv or argv[0] not in ("grid", "merge", "summary"):
        sys.exit(__doc__)
    if argv[0] == "grid":
        year = 2026
        if "--year" in argv:
            year = int(argv[argv.index("--year") + 1])
        for c in make_grid(year):
            sys.stdout.write(json.dumps(c) + "\n")
    elif argv[0] == "merge":
        merge(*argv[1:4])
    else:
        summary(*argv[1:4])


if __name__ == "__main__":
    main(sys.argv[1:])
