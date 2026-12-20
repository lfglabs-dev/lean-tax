#!/usr/bin/env python3
"""Fill the generated blocks of README.md and docs/*.md from scenarios/*/result.json, evidence/** and the sources.

    python3 scripts/gen_docs.py            # rewrite the blocks
    python3 scripts/gen_docs.py --check    # exit 1 if any block is stale (prints which)

A block is `<!-- gen:NAME -->` ... `<!-- /gen -->`. Everything between the markers is replaced. Numbers that change
when the proofs are rerun (optima, times, line counts, audit counts) live only in these blocks. Standard library only.
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORDER = ["stay_ca", "free_1_move", "high_gain_shock", "multi_move_col"]
BLOCK = re.compile(r"(<!-- gen:(?P<name>[a-z_-]+) -->\n)(?P<body>.*?)(<!-- /gen -->)", re.S)


def lean_name(sc: str) -> str:
    return "".join(p.capitalize() for p in sc.split("_"))


def table(head, rows, align=None):
    align = align or ["---"] * len(head)
    out = ["| " + " | ".join(head) + " |", "|" + "|".join(align) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def read(p: str) -> str:
    return (ROOT / p).read_text()


def secs(sec: float) -> str:
    return f"{sec:,.0f} s"


def hours(sec: float) -> str:
    return f"{sec / 3600:.1f} h"


def lines(p: Path) -> int:
    return sum(1 for _ in p.open("rb"))


def scenarios():
    names = sorted(p.parent.name for p in (ROOT / "scenarios").glob("*/result.json"))
    return [n for n in ORDER if n in names] + [n for n in names if n not in ORDER]


def residence(sc: str, res: dict) -> str:
    case = json.loads(read(f"scenarios/{sc}/case.json"))
    years = [y["year"] for y in case["years"]]
    runs = []                                    # [state, first year, last year]
    for y, s in zip(years, res["states_by_year"]):
        if runs and runs[-1][0] == s:
            runs[-1][2] = y
        else:
            runs.append([s, y, y])
    parts = []
    for i, (s, a, b) in enumerate(runs):
        if i == 0 and s == case["home"]:
            parts.append(f"{s} throughout" if len(runs) == 1 else f"{s} through {b}")
        else:
            parts.append(f"{s} from {a}")
    return ", ".join(parts)


# ----------------------------------------------------------------------------- generators


def g_results(base):
    rows = []
    for sc in scenarios():
        r = json.loads(read(f"scenarios/{sc}/result.json"))
        rows.append([f"`{sc}`", f"${float(r['W_usd']):,.2f}", residence(sc, r), f"`{r['theorem']}`"])
    return table(["Scenario", "Optimal terminal wealth", "Residence in the optimal plan", "Theorem"], rows,
                 ["---", "---:", "---", "---"])


TRUST_FILES = [
    (["lean/Statement.lean"], "The four theorems and their exact values of `W`."),
    (["lean/LeanTax/Dsl"], "The five node kinds (`var`, `lin`, `relu`, `step`, `gate`) and what "
     "they mean. Every tax rule is built from these."),
    (["lean/LeanTax/Model", "lean/LeanTax/Model.lean"],
     "The tax rules, the yearly cash flow, `legal` and `terminalWealth`. This is the specification in code; "
     "[RULES.md](RULES.md) is the same in prose."),
    (["lean/LeanTax/Input.lean", "lean/LeanTax/Juris.lean"],
     "The input types and the state and federal parameter types."),
]


def count_lean(paths):
    n = 0
    for p in paths:
        f = ROOT / p
        n += sum(lines(x) for x in sorted(f.rglob("*.lean"))) if f.is_dir() else lines(f)
    return n


def g_trust_lines(base):
    rows, total = [], 0
    for paths, why in TRUST_FILES:
        n = count_lean(paths)
        total += n
        first = paths[0]
        label = " and ".join(f"`{p + '/' if (ROOT / p).is_dir() else p}`" for p in paths)
        rows.append([f"[{label}](../{first})", f"{n:,}", why])
    out = table(["File", "Lines", "Why it matters"], rows, ["---", "---:", "---"])
    cc = lines(ROOT / "py/leantax/compile_case.py")
    return (f"{out}\n\nThat is {total:,} lines of Lean. Outside Lean, the translation from `inputs/` to `case.json` "
            f"([`py/leantax/compile_case.py`](../py/leantax/compile_case.py), {cc:,} lines) is not proved; "
            f"`audit/check_inputs.py` checks its output.")


def proof_facts():
    s = read("evidence/proof/summary.txt")
    build = {m[0]: int(m[1]) for m in re.findall(r"BUILD TIME (\w+) (\d+) s", read("evidence/proof/build.log"))}
    t = dict(zip(("build", "stmt", "lc"),
                 map(int, re.search(r"build: (\d+) s; statement \+ witnesses: (\d+) s; leanchecker: (\d+) s",
                                    s).groups())))
    return s, build, t


def g_verify_times(base):
    s, build, t = proof_facts()
    lc = read("evidence/proof/leanchecker.txt").splitlines()
    names = [lean_name(sc) for sc in scenarios()]
    rows = [[f"Kernel check of `Proofs.{n}` (clean `lake build`)", secs(build[n])] for n in names if n in build]
    rows.append([f"`leanchecker` over {sum(1 for x in lc if x.startswith('ok'))} modules", secs(t["lc"])])
    whole = t["build"] + t["stmt"] + t["lc"]
    rows.append(["Whole `make verify` (build, then `leanchecker`)", hours(whole)])
    return table(["Step", "Time"], rows, ["---", "---:"])


def g_proof_summary(base):
    s, _, _ = proof_facts()
    ev = "evidence/proof/"
    st = read(ev + "statement.txt")
    wt = read(ev + "witnesses.txt")
    n_st, n_wt = st.count("depends on axioms"), wt.count("depends on axioms")
    std = "[propext, Classical.choice, Quot.sound]"
    ok_ax = all(std in ln for ln in (st + wt).splitlines() if "depends on axioms" in ln)
    scan = [x for x in read(ev + "scan.txt").splitlines() if x.strip()]
    lc = read(ev + "leanchecker.txt").splitlines()
    crashed = [x.split()[1] for x in lc if "crashed" in x]
    rows = [
        ["Combined statement and the theorems it combines", f"{n_st} `#print axioms` lines, "
         + ("all standard" if ok_ax else "NOT all standard"), f"[statement.txt](../{ev}statement.txt)"],
        ["Greedy witnesses legal and strictly worse than `W`", f"{n_wt} proved", f"[witnesses.txt](../{ev}witnesses.txt)"],
        ["Source scan for escape hatches", f"{len(scan)} hits", f"[scan.txt](../{ev}scan.txt)"],
        ["`leanchecker` replay", f"{sum(x.startswith('ok') for x in lc)} modules ok, "
         f"{sum(x.startswith('FAIL') for x in lc)} failed"
         + (f"; {len(crashed)} crash it before it checks anything ({', '.join(f'`{c}`' for c in crashed)}) and "
            "pass in `--fresh` mode" if crashed else ""), f"[leanchecker.txt](../{ev}leanchecker.txt)"],
        ["Verdict", s.strip().splitlines()[-1], f"[summary.txt](../{ev}summary.txt)"],
    ]
    return table(["Check", "Result", "Output"], rows)


def g_fidelity(base):
    q = json.loads(read("evidence/fidelity/summary.json"))["quantities"].values()
    name = {"agi": "AGI", "taxable_social_security": "taxable Social Security", "taxable_income": "taxable income",
            "federal_income_tax": "Federal income tax", "niit": "NIIT", "payroll_tax_employee": "employee payroll tax",
            "additional_medicare_tax": "Additional Medicare tax", "state_income_tax": "State income tax (51 jurisdictions)"}
    orc = {"tc": "Tax-Calculator", "pe": "PolicyEngine-US"}
    clean = [r for r in q if r["mismatch_gt_1"] == 0]
    rows = []
    if clean:
        names = list(dict.fromkeys(name[r["quantity"]] for r in clean))
        cmp_ = sorted({r["compared"] for r in clean})
        rows.append([", ".join(names), "both", "/".join(f"{c:,}" for c in cmp_), 0, 0, 0, 0, 0])
    for r in q:
        if r["mismatch_gt_1"]:
            rows.append([name[r["quantity"]], orc[r["oracle"]], f"{r['compared']:,}", f"{r['mismatch_gt_1']:,}",
                         r["model_bug"], r["unexplained"], r["oracle_quirk"] + r["param_estimate"], r["simplification"]])
    return table(["Quantity", "Oracle", "Cases", "Diffs > $1", "Model bug", "Unexplained", "Oracle quirk or estimate",
                  "Documented simplification"], rows, ["---", "---", "---:", "---:", "---:", "---:", "---:", "---:"])


def g_fidelity_states(base):
    want = ["CA", "TX", "FL", "WA", "IL", "PA", "NY"]
    rows = {r["state"]: r for r in csv.DictReader((ROOT / "evidence/fidelity/summary_states.csv").open())}
    out = [[s, rows[s]["compared"], rows[s]["mismatch_gt_1"], rows[s]["model_bug"], rows[s]["unexplained"],
            int(rows[s]["oracle_quirk"]) + int(rows[s]["param_estimate"]), rows[s]["simplification"]]
           for s in want if s in rows]
    return table(["State", "Cases", "Diffs > $1", "Model bug", "Unexplained", "Oracle quirk or estimate",
                  "Documented simplification"], out, ["---", "---:", "---:", "---:", "---:", "---:", "---:"])


def g_cliffs(base):
    rows = list(csv.DictReader((ROOT / "evidence/fidelity/cliffs.csv").open()))
    agree = sum(r["agrees_to_the_cent"] == "yes" for r in rows)
    probes = sorted({r["probe"] for r in rows})
    return (f"{len(rows)} probes ({', '.join(f'`{p}`' for p in probes)}); {agree} agree to the cent with the "
            "reference. [cliffs.csv](../evidence/fidelity/cliffs.csv) has every probe.")


def g_mutants(base):
    txt = read("evidence/fidelity/mutant_test.txt")
    label = ["NIIT threshold +$10,000 in the Lean rules", "California 9.3% bracket changed to 9.4% in the law input"]
    parts = txt.split("MUTANT DETECTED")[:2]
    rows = []
    for lab, part in zip(label, parts):
        flagged = [ln for ln in part.splitlines() if "<-- FLAGGED" in ln]
        for ln in flagged:
            qty, b1, m1, bu, mu = ln.replace("<-- FLAGGED", "").split()
            q, oracle = qty.split("|")
            rows.append([lab, f"`{q}` against {oracle.upper()}", bu, mu])
    return table(["Mutant", "Quantity flagged", "Unexplained before", "Unexplained after"], rows,
                 ["---", "---", "---:", "---:"])


def md_tables(path: str, heading: str):
    """Tables that follow the heading line (up to the next heading), verbatim."""
    txt = read(path)
    i = txt.index(heading)
    nxt = re.search(r"^## ", txt[i + len(heading):], re.M)
    sect = txt[i:i + len(heading) + (nxt.start() if nxt else len(txt))]
    return [m.group(0).rstrip() for m in re.finditer(r"(?:^\|.*\n?)+", sect, re.M)]


def g_baselines(base):
    return md_tables("evidence/baselines/nontrivial.md", "# Non-triviality")[0]


def g_owl(base):
    return md_tables("evidence/baselines/nontrivial.md", "## Owl on free_1_move")[0]


def g_plans(base):
    p = ROOT / "evidence/plans/summary.md"
    if not p.exists():
        return "_`evidence/plans/summary.md` has not been generated yet._"
    text = p.read_text()
    table = re.search(r"^## Pinned: .*?\n\n(\|.*?)\n\n(Pinned rows: [^\n]*)", text, re.S | re.M)
    if not table:
        sys.exit("evidence/plans/summary.md: no pinned table")
    return ("Largest pinned difference in dollars over the six years:\n\n" + table[1] + "\n\n" + table[2]
            + " Method, unpinned totals and premiums: [summary.md](../evidence/plans/summary.md).")


GENERATORS = {"results": g_results, "trust-lines": g_trust_lines, "verify-times": g_verify_times,
              "proof-summary": g_proof_summary, "fidelity": g_fidelity, "fidelity-states": g_fidelity_states,
              "cliffs": g_cliffs, "mutants": g_mutants, "baselines": g_baselines, "owl": g_owl, "plans": g_plans}


def docs():
    return [ROOT / "README.md"] + sorted((ROOT / "docs").glob("*.md"))


def render(path: Path):
    text = path.read_text()
    seen = []

    def sub(m):
        name = m.group("name")
        if name not in GENERATORS:
            sys.exit(f"{path.relative_to(ROOT)}: unknown block gen:{name}")
        seen.append(name)
        return m.group(1) + GENERATORS[name](path).rstrip("\n") + "\n" + m.group(4)

    return text, BLOCK.sub(sub, text), seen


def main():
    check = "--check" in sys.argv[1:]
    stale, used = [], set()
    for p in docs():
        old, new, seen = render(p)
        used.update(seen)
        if new != old:
            stale.append(p.relative_to(ROOT))
            if not check:
                p.write_text(new)
    if check:
        for p in stale:
            print(f"stale: {p} (run: python3 scripts/gen_docs.py)")
        sys.exit(1 if stale else 0)
    print(f"updated {len(stale)} file(s); blocks: {', '.join(sorted(used))}")


if __name__ == "__main__":
    main()
