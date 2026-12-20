"""Turn pipeline output into the committed artifacts of each scenario, and regenerate the Lean proof files.

    python3 py/leantax/publish.py [--search .work/search] [--certs .work/certs] [scenario ...]

Reads (pipeline output, not committed):
    <search>/<sc>/{case.json, best_plan.json, eval.json, summary.json, milp.json, greedy_*.json, greedy_*.eval.json}
    <certs>/<sc>.cut.json      the certificate (untrusted builder output)
    <certs>/<sc>.plan.json     the plan inside the certificate

Writes scenarios/<sc>/ (committed):
    scenario.json              (already there: the user's input)
    case.json                  the compiled case, compact JSON (what the Lean model reads)
    plan.json                  the optimal plan
    certificate.json.gz        the certificate, gzip -n -9
    certificate.json           the same, unpacked (ignored by git; the Lean files read it)
    baselines/                 the two greedy plans and their `lean-tax eval`
    search/                    search summary and the best plan's evaluation
    result.json                what was proved: W, plan summary, theorem name, hashes
and lean/Proofs/<Name>/ (via py/leantax/cert/lean_files.py).
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = ["stay_ca", "free_1_move", "high_gain_shock", "multi_move_col"]


def lean_name(sc: str) -> str:
    return "".join(p.capitalize() for p in sc.split("_"))


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def count_lemmas(tree) -> int:
    n, stack = 0, [tree]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            n += "lemma" in x and "proof" in x
            stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
        elif isinstance(x, list):
            stack.extend(v for v in x if isinstance(v, (dict, list)))
    return n


def compact(src: Path, dst: Path):
    dst.write_text(json.dumps(json.loads(src.read_text()), separators=(",", ":")))


def publish(sc: str, search: Path, certs: Path):
    d = ROOT / "scenarios" / sc
    run = search / sc
    cert_path = certs / f"{sc}.cut.json"
    cert = json.loads(cert_path.read_text())
    evaluation = json.loads((run / "eval.json").read_text())
    if not evaluation["legal"] or evaluation["terminal_wealth"] != cert["W"]:
        sys.exit(f"{sc}: the evaluated plan is illegal or its wealth differs from the certificate's W")
    if cert["plan"] != json.loads((run / "best_plan.json").read_text()):
        sys.exit(f"{sc}: the certificate's plan is not the searched plan")
    (d / "baselines").mkdir(parents=True, exist_ok=True)
    (d / "search").mkdir(exist_ok=True)
    compact(run / "case.json", d / "case.json")
    shutil.copy(certs / f"{sc}.plan.json", d / "plan.json")
    raw = cert_path.read_bytes()
    with open(d / "certificate.json.gz", "wb") as f:   # no file name or time inside: the bytes are reproducible
        with gzip.GzipFile(fileobj=f, mode="wb", compresslevel=9, mtime=0, filename="") as z:
            z.write(raw)
    (d / "certificate.json").write_bytes(raw)
    for k in ("greedy_rule", "greedy_myopic"):
        shutil.copy(run / f"{k}.json", d / "baselines" / f"{k}.json")
        shutil.copy(run / f"{k}.eval.json", d / "baselines" / f"{k}.eval.json")
    for k in ("summary", "milp", "eval"):
        shutil.copy(run / f"{k}.json", d / "search" / f"{k}.json")
    plan = json.loads((d / "plan.json").read_text())
    name = lean_name(sc)
    result = {
        "scenario": sc,
        "theorem": f"Proofs.{name}.optimal",
        "statement": "(legal inp P = true ∧ terminalWealth inp P = W) ∧ ∀ Q, legal inp Q = true → terminalWealth inp Q ≤ W",
        "W": cert["W"],
        "W_usd": cert["W_usd"],
        "states_by_year": [y["state"] for y in plan["years"]],
        "moves": evaluation["moves"],
        "certificate": {"lemmas": count_lemmas(cert["tree"]),
                        "raw_bytes": len(raw), "sha256": sha(raw),
                        "builder_seconds": cert["stats"]["seconds"]},
        "sha256": {"case.json": sha((d / "case.json").read_bytes()), "plan.json": sha((d / "plan.json").read_bytes())},
        "search_wall_s": json.loads((run / "summary.json").read_text()).get("milp_wall_s"),
    }
    (d / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    st = ROOT / "lean/Statement.lean"        # the exact W literal of this scenario's theorem
    text, n = re.subn(rf"(IsOptimal Proofs\.{name}\.inp Proofs\.{name}\.P )\([^)]*\)",
                      lambda m: m[1] + f"({cert['W'].replace('/', ' / ')})", st.read_text())
    if n == 1:
        st.write_text(text)
    witnesses = []
    for k in ("greedy_rule", "greedy_myopic"):
        witnesses += ["--witness", str(d / "baselines" / f"{k}.json")]
    subprocess.run([sys.executable, "-I", str(ROOT / "py/leantax/cert/lean_files.py"), name, str(d / "case.json"),
                    str(d / "certificate.json"), str(d / "plan.json"), "--parts", "12", *witnesses], check=True)
    print(f"{sc}: W = {cert['W_usd']}, certificate {len(raw) / 1e6:.1f} MB raw, "
          f"{(d / 'certificate.json.gz').stat().st_size / 1e6:.1f} MB gz")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenario", nargs="*", default=SCENARIOS)
    ap.add_argument("--search", default=str(ROOT / ".work/search"))
    ap.add_argument("--certs", default=str(ROOT / ".work/certs"))
    a = ap.parse_args()
    for sc in a.scenario:
        publish(sc, Path(a.search), Path(a.certs))


if __name__ == "__main__":
    main()
