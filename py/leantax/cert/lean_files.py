"""Write the Lean files that check a certificate in pieces (see `LeanTax/CertSplit.lean`).

    lean/Proofs/<Name>/Data.lean      inputs, tables, W, the plan, and the certificate's pieces (`cert_data%`)
    lean/Proofs/<Name>/Tb.lean        the tables are the model's programs (`tb.valid inp = true`)
    lean/Proofs/<Name>/Attained.lean  the plan is legal and reaches W
    lean/Proofs/<Name>/Part<i>.lean   piece checks i mod n (lake checks these files in parallel)
    lean/Proofs/<Name>/Main.lean      assembly and the final theorem `optimal`

Build: `cd lean && lake build Proofs.<Name>.Main`.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HDR = "set_option maxRecDepth 1000000\nset_option maxHeartbeats 0\n"


def rel(p: Path, d: Path) -> str:
    return os.path.relpath(p.resolve(), d.resolve())


def digest(d: Path, *files) -> str:
    """One comment line per JSON input (hash, path from here). Lake only follows `.lean` files: with these lines the
    Lean file changes, and is rebuilt, when an input does. `build_proof` (scripts/lean_parts.sh) checks them."""
    return "".join(f"-- sha256 {hashlib.sha256(Path(f).read_bytes()).hexdigest()}  {rel(Path(f), d)}\n" for f in files)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", help="Lean namespace component, e.g. StayCa")
    ap.add_argument("case", help="case.json (model input)")
    ap.add_argument("cert", help="certificate JSON")
    ap.add_argument("plan", help="plan JSON (the optimum)")
    ap.add_argument("--parts", type=int, default=12)
    ap.add_argument("--witness", action="append", default=[],
                    help="a legal plan strictly worse than W (repeatable): proved legal with terminal wealth < W")
    a = ap.parse_args()
    d = ROOT / "lean" / "Proofs" / a.name
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("Part*.lean"):
        old.unlink()
    ns = f"Proofs.{a.name}"
    case, cert, plan = rel(Path(a.case), d), rel(Path(a.cert), d), rel(Path(a.plan), d)
    C = f"{ns}.C"
    (d / "Data.lean").write_text(f"""import LeanTax
{digest(d, a.case, a.cert, a.plan)}open LeanTax Cert
{HDR}
namespace {ns}

noncomputable def inp : CaseInput := case_input% "{case}"
noncomputable def tb : Tables :=
  {{ house := house_table% "{case}",
    states := state_table% "{case}" "{cert}" }}
noncomputable def W : Rat := cert_W% "{cert}"
noncomputable def P : Plan := plan% "{plan}"

cert_data% {C} "{cert}"

end {ns}
""")
    (d / "Tb.lean").write_text(f"""import {ns}.Data
open LeanTax Cert
{HDR}
namespace {ns}
theorem tb_ok : tb.valid inp = true := by decide +kernel
end {ns}
""")
    (d / "Attained.lean").write_text(f"""import {ns}.Data
open LeanTax Cert
{HDR}
namespace {ns}
theorem attained : legal inp P = true ∧ terminalWealth inp P = W := by decide +kernel
end {ns}
""")
    for i in range(a.parts):
        (d / f"Part{i}.lean").write_text(f"""import {ns}.Data
open LeanTax Cert
{HDR}
cert_check% {C} {ns}.inp {ns}.tb {ns}.W {i} {a.parts}
""")
    wit = [rel(Path(w), d) for w in a.witness]
    if wit:
        lines = [f"import {ns}.Data", digest(d, *a.witness) + "open LeanTax Cert", HDR, f"namespace {ns}", ""]
        for k, w in enumerate(wit):
            lines += [f"/-- Witness {k}: `{Path(a.witness[k]).name}`, legal and strictly worse than `W`. -/",
                      f"noncomputable def witness{k} : Plan := plan% \"{w}\"",
                      f"theorem witness{k}_suboptimal : legal inp witness{k} = true ∧ terminalWealth inp witness{k} < W"
                      " := by decide +kernel", ""]
        lines.append(f"end {ns}")
        (d / "Witness.lean").write_text("\n".join(lines) + "\n")
    elif (d / "Witness.lean").exists():
        (d / "Witness.lean").unlink()
    imports = "\n".join([f"import {ns}.Part{i}" for i in range(a.parts)] + ([f"import {ns}.Witness"] if wit else []))
    (d / "Main.lean").write_text(f"""import {ns}.Tb
import {ns}.Attained
{imports}
open LeanTax Cert
{HDR}
namespace {ns}

cert_assemble% {C} {ns}.inp {ns}.tb {ns}.W {ns}.tree_ok

/-- `P` is legal and reaches `W`, and no legal plan does better. -/
theorem optimal : (legal inp P = true ∧ terminalWealth inp P = W) ∧
    ∀ Q, legal inp Q = true → terminalWealth inp Q ≤ W :=
  ⟨attained, optimal_of_check inp tb W C.tree tb_ok tree_ok⟩

end {ns}

#print axioms {ns}.optimal
""")
    print(f"wrote {d} ({a.parts} parts)")


if __name__ == "__main__":
    main()
