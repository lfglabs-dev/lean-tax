import Lean
import LeanTax.Cert.Check
/-!
# Loading data from JSON as Lean terms

`case_input% "file"`, `house_table% "case"`, `state_table% "case" "cert"`, `cert_tree% "cert"`, `plan% "file"`
read JSON when the file is elaborated and build the term directly (no parsing of Lean syntax, which is far
slower for data of this size). Rationals become canonical `Rat.mk'` literals whose side conditions the kernel
checks by computation.

What a theorem says does not depend on this loader: the statement mentions only the resulting constants, and
anyone can print them (or evaluate `legal` / `terminalWealth` on them) to see the data.
-/
namespace LeanTax
open Lean Elab Term Meta

def ratExpr (q : Rat) : Expr :=
  let den := mkRawNatLit q.den
  let hnz := mkApp (mkConst ``Nat.succ_ne_zero) (mkRawNatLit (q.den - 1))
  let hcop := mkApp2 (mkConst ``Eq.refl [1]) (mkConst ``Nat) (mkRawNatLit 1)
  mkApp4 (mkConst ``Rat.mk') (toExpr q.num) den hnz hcop

instance (priority := high) ratToExpr : ToExpr Rat where
  toExpr := ratExpr
  toTypeExpr := mkConst ``Rat

deriving instance ToExpr for Juris
deriving instance ToExpr for FedYear
deriving instance ToExpr for MedYear
deriving instance ToExpr for Excl
deriving instance ToExpr for StateYear
deriving instance ToExpr for YearInput
deriving instance ToExpr for Lot
deriving instance ToExpr for CaseInput
deriving instance ToExpr for Op
deriving instance ToExpr for Program
deriving instance ToExpr for YearHandles
deriving instance ToExpr for YearPlan
deriving instance ToExpr for Plan
deriving instance ToExpr for Cert.Q
deriving instance ToExpr for Cert.Leaf
deriving instance ToExpr for Cert.Tree

def readJsonFile (path : System.FilePath) : IO Json := do
  match Json.parse (← IO.FS.readFile path) with
  | .ok j => pure j
  | .error e => throw <| IO.userError s!"{path}: {e}"

def decodeFile (α) [FromJson α] (path : System.FilePath) : IO α := do
  match fromJson? (← readJsonFile path) with
  | .ok v => pure v
  | .error e => throw <| IO.userError s!"{path}: {e}"

/-- Paths are relative to the directory of the file being elaborated. -/
def resolvePath (p : String) : TermElabM System.FilePath := do
  let dir := (System.FilePath.mk (← getFileName)).parent.getD "."
  return dir / p

syntax (name := caseInputStx) "case_input% " str : term
@[term_elab caseInputStx] def elabCaseInput : TermElab := fun stx _ => do
  let some p := stx[1].isStrLit? | throwUnsupportedSyntax
  let inp ← decodeFile CaseInput (← resolvePath p)
  return toExpr inp

syntax (name := planStx) "plan% " str : term
@[term_elab planStx] def elabPlan : TermElab := fun stx _ => do
  let some p := stx[1].isStrLit? | throwUnsupportedSyntax
  return toExpr (← decodeFile Plan (← resolvePath p))

/-- Wage patterns of a case: one per assignment of the wage-tied years. -/
def wagePatterns (inp : CaseInput) : List (List Bool) :=
  let tied := (inp.years.zipIdx.filter (·.1.wagesTied)).map (·.2)
  (List.range (2 ^ tied.length)).map fun m =>
    (List.range inp.years.length).map fun t =>
      match tied.idxOf? t with
      | some i => (m >>> i) % 2 == 0
      | none => true

def stripLabels (p : Program) : Program := { p with labels := [] }

syntax (name := houseTableStx) "house_table% " str : term
@[term_elab houseTableStx] def elabHouseTable : TermElab := fun stx _ => do
  let some p := stx[1].isStrLit? | throwUnsupportedSyntax
  let inp ← decodeFile CaseInput (← resolvePath p)
  let rows := (wagePatterns inp).map fun w =>
    let (prog, hs) := buildProgram inp w
    (w, stripLabels prog, hs)
  return toExpr rows

/-- Certificate file: `{"W": "n/d", "states_needed": [[t, "XX"], …], "tree": …}`. -/
structure CertFile where
  W : Rat
  states_needed : List (Nat × Juris)
  tree : Json

syntax (name := stateTableStx) "state_table% " str str : term
@[term_elab stateTableStx] def elabStateTable : TermElab := fun stx _ => do
  let some p := stx[1].isStrLit? | throwUnsupportedSyntax
  let some c := stx[2].isStrLit? | throwUnsupportedSyntax
  let inp ← decodeFile CaseInput (← resolvePath p)
  let j ← readJsonFile (← resolvePath c)
  let needed : List (Nat × Juris) ← match j.getObjValAs? (List (Nat × Juris)) "states_needed" with
    | .ok v => pure v
    | .error e => throwError e
  let rows := needed.map fun (t, s) => ((t, s), stripLabels (stateProgram (inp.years.getD t default) s))
  return toExpr rows

/-! Certificate trees in JSON:
`{"leaf": "empty"}`, `{"leaf": "moves"}`,
`{"leaf": "lp", "c": "1", "house": [[i, kind, "μ"], …], "states": [[t, [[i, kind, "μ"], …]], …],
  "cons": [[pos, "μ"], …], "floors": [[t, "μ"], …], "taxes": [[t, "μ"], …]}`,
`{"split": ["reg", sp, i] | ["mem", t, mask], "yes": …, "no": …}` -/
partial def treeOfJson (j : Json) : Except String Cert.Tree := do
  match j.getObjVal? "split" with
  | .ok q =>
    let q ← match q with
      | .arr #[.str "reg", sp, i] => pure (Cert.Q.reg (← fromJson? sp) (← fromJson? i))
      | .arr #[.str "mem", t, m] => pure (Cert.Q.mem (← fromJson? t) (← fromJson? m))
      | _ => throw s!"bad split {q}"
    return .split q (← treeOfJson (← j.getObjVal? "yes")) (← treeOfJson (← j.getObjVal? "no"))
  | .error _ =>
  match j.getObjVal? "lemma" with
  | .ok a =>
    return .lemma (← fromJson? a) (← j.getObjValAs? Rat "d") (← treeOfJson (← j.getObjVal? "proof"))
      (← treeOfJson (← j.getObjVal? "then"))
  | .error _ =>
    match ← j.getObjValAs? String "leaf" with
    | "empty" => return .leaf .empty
    | "moves" => return .leaf .moves
    | "lp" =>
      let get (k : String) {α} [FromJson α] (d : α) : Except String α :=
        match j.getObjVal? k with
        | .ok v => fromJson? v
        | .error _ => pure d
      return .leaf (.lp (← j.getObjValAs? Rat "c") (← get "house" []) (← get "states" []) (← get "cons" [])
        (← get "floors" []) (← get "taxes" []) (← get "lems" []))
    | k => throw s!"bad leaf {k}"

syntax (name := certTreeStx) "cert_tree% " str : term
@[term_elab certTreeStx] def elabCertTree : TermElab := fun stx _ => do
  let some c := stx[1].isStrLit? | throwUnsupportedSyntax
  let j ← readJsonFile (← resolvePath c)
  let t ← match j.getObjVal? "tree" >>= treeOfJson with
    | .ok t => pure t
    | .error e => throwError e
  return toExpr t

syntax (name := certFactsStx) "cert_facts% " str : term
@[term_elab certFactsStx] def elabCertFacts : TermElab := fun stx _ => do
  let some c := stx[1].isStrLit? | throwUnsupportedSyntax
  let j ← readJsonFile (← resolvePath c)
  let fs : Except String Cert.Facts := do
    let arr ← j.getObjValAs? (List Json) "facts"
    arr.mapM fun f => do
      match f with
      | .arr #[.arr #[.str "reg", sp, i], side] =>
        pure (Cert.Q.reg (← fromJson? sp) (← fromJson? i), ← fromJson? side)
      | .arr #[.arr #[.str "mem", t, m], side] =>
        pure (Cert.Q.mem (← fromJson? t) (← fromJson? m), ← fromJson? side)
      | _ => throw s!"bad fact {f}"
  match fs with
  | .ok v => return toExpr v
  | .error e => throwError e

syntax (name := certWStx) "cert_W% " str : term
@[term_elab certWStx] def elabCertW : TermElab := fun stx _ => do
  let some c := stx[1].isStrLit? | throwUnsupportedSyntax
  let j ← readJsonFile (← resolvePath c)
  match j.getObjValAs? Rat "W" with
  | .ok w => return toExpr w
  | .error e => throwError e

end LeanTax
