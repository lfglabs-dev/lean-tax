import Lean
import LeanTax.Data
import LeanTax.Cert.Sound
/-!
# Checking a large certificate in pieces

One `decide +kernel` over a whole certificate keeps every intermediate value in the kernel's caches (memory
grows with the whole check). Here the tree is cut into pieces, each checked by its own theorem (its own kernel
run, and different files can be checked in parallel), and the pieces are put back together with two
composition lemmas that follow `checkTree`'s definition. Nothing is trusted beyond the kernel: the pieces are
ordinary theorems, and the assembled statement is the same `checkTree inp tb (.tw W) [] [] tree = true` that
`optimal_of_check` takes.

* `cert_data% N "cert.json"` defines the data: `N.a<j>`, `N.d<j>`, `N.pf<j>` (lemma `j`: its row and proof),
  `N.L<j>` (the lemmas in scope at lemma `j`), `N.fin<m>`, `N.LF<m>` (final subtree `m` and its lemmas in scope),
  and `N.tree`, the whole certificate built from them. It also records the certificate's shape (`Index`) for the next
  two commands, so that they need not read the JSON again (that takes gigabytes for a large certificate).
* `cert_check% N inp tb W i k` proves the pieces whose number is `i` modulo `k`
  (`N.okl<j>`, `N.okf<m>`), each by kernel evaluation.
* `cert_assemble% N inp tb W thm` proves `thm : checkTree inp tb (.tw W) [] [] N.tree = true`.

Pieces: every lemma's proof; every subtree without lemmas and with at most `leafMax` leaves. Pieces are numbered
in depth-first order.
-/
namespace LeanTax.Cert

theorem checkTree_split_of (inp : CaseInput) (tb : Tables) (g : Goal) (facts : Facts) (lems : List Row)
    (q : Q) (yes no : Tree) (h1 : checkTree inp tb g ((q, true) :: facts) lems yes = true)
    (h2 : checkTree inp tb g ((q, false) :: facts) lems no = true) :
    checkTree inp tb g facts lems (.split q yes no) = true := by
  simp only [checkTree, h1, h2, Bool.and_self]

theorem checkTree_lemma_of (inp : CaseInput) (tb : Tables) (g : Goal) (facts : Facts) (lems : List Row)
    (a : List (Nat × Rat)) (d : Rat) (proof child : Tree)
    (h1 : checkTree inp tb (.row a d) facts lems proof = true)
    (h2 : checkTree inp tb g facts (⟨a, d, false⟩ :: lems) child = true) :
    checkTree inp tb g facts lems (.lemma a d proof child) = true := by
  simp only [checkTree, h1, h2, Bool.and_self]

def Tree.hasLemma : Tree → Bool
  | .leaf _ => false
  | .split _ y n => y.hasLemma || n.hasLemma
  | .lemma .. => true

def Tree.leaves : Tree → Nat
  | .leaf _ => 1
  | .split _ y n => y.leaves + n.leaves
  | .lemma _ _ p c => p.leaves + c.leaves

/-- The certificate's shape once pieces are cut out. -/
inductive Skel where
  | split (q : Q) (yes no : Skel)
  | lemma (j : Nat) (child : Skel)
  | fin (m : Nat)
  deriving Inhabited

/-- Lemma `j`: row `a·x ≤ d`, proof tree, facts at that node, previous lemma in scope (if any). -/
structure PieceL where
  j : Nat
  a : List (Nat × Rat)
  d : Rat
  pf : Tree
  facts : Facts
  prev : Option Nat

structure PieceF where
  m : Nat
  t : Tree
  facts : Facts
  prev : Option Nat

structure Cut where
  ls : Array PieceL := #[]
  fs : Array PieceF := #[]

def leafMax : Nat := 8

partial def cut (t : Tree) (facts : Facts) (prev : Option Nat) : StateM Cut Skel := do
  let fin : StateM Cut Skel := do
    let m := (← get).fs.size
    modify fun s => { s with fs := s.fs.push ⟨m, t, facts, prev⟩ }
    return .fin m
  match t with
  | .lemma a d pf child =>
    let j := (← get).ls.size
    modify fun s => { s with ls := s.ls.push ⟨j, a, d, pf, facts, prev⟩ }
    return .lemma j (← cut child facts (some j))
  | .split q y n =>
    if t.hasLemma || t.leaves > leafMax then
      let y' ← cut y ((q, true) :: facts) prev
      let n' ← cut n ((q, false) :: facts) prev
      return .split q y' n'
    else fin
  | .leaf _ => fin

/-- What the checks need to know of a certificate besides the definitions of `cert_data%`: the skeleton, and for each
lemma and each final piece its number, the facts at that node and the previous lemma in scope. -/
structure Index where
  sk : Skel
  ls : Array (Nat × Facts × Option Nat)
  fs : Array (Nat × Facts × Option Nat)
  deriving Inhabited

open Lean Elab Command Term Meta

initialize indexExt : SimplePersistentEnvExtension (Name × Index) (NameMap Index) ←
  registerSimplePersistentEnvExtension {
    addEntryFn := fun m (n, x) => m.insert n x
    addImportedFn := fun es => mkStateFromImportedEntries (fun m (n, x) => m.insert n x) {} es }

def getIndex (N : Name) : TermElabM Index := do
  let some x := (indexExt.getState (← getEnv)).find? N | throwError "no cert_data% for {N}"
  return x

def nm (N : Name) (s : String) : Name := .str N s

def rowType : Expr := mkConst ``Row
def lemsType : Expr := mkApp (mkConst ``List [0]) rowType

/-- The lemmas in scope after lemma `prev` was pushed: `⟨a, d, false⟩ :: L<prev>` (or `[]`). -/
def lemsAfter (N : Name) : Option Nat → Expr
  | none => mkApp (mkConst ``List.nil [0]) rowType
  | some i => mkApp3 (mkConst ``List.cons [0]) rowType
      (mkApp3 (mkConst ``Row.mk) (mkConst (nm N s!"a{i}")) (mkConst (nm N s!"d{i}")) (mkConst ``Bool.false))
      (mkConst (nm N s!"L{i}"))

def skelExpr (N : Name) : Skel → Expr
  | .split q y n => mkApp3 (mkConst ``Tree.split) (toExpr q) (skelExpr N y) (skelExpr N n)
  | .lemma j c => mkApp4 (mkConst ``Tree.lemma) (mkConst (nm N s!"a{j}")) (mkConst (nm N s!"d{j}"))
      (mkConst (nm N s!"pf{j}")) (skelExpr N c)
  | .fin m => mkConst (nm N s!"fin{m}")

def loadCut (file : String) : TermElabM (Skel × Cut) := do
  let j ← readJsonFile (← resolvePath file)
  let t ← match j.getObjVal? "tree" >>= treeOfJson with
    | .ok t => pure t
    | .error e => throwError e
  return (cut t [] none).run {}

def addDef (n : Name) (type value : Expr) : CoreM Unit := do
  let env ← getEnv
  addDecl <| .defnDecl { name := n, levelParams := [], type, value, safety := .safe,
                         hints := .regular (getMaxHeight env value + 1) }

def addCheck (n : Name) (lhs : Expr) : CoreM Unit := do
  let prop := mkApp3 (mkConst ``Eq [1]) (mkConst ``Bool) lhs (mkConst ``Bool.true)
  let inst := mkApp2 (mkConst ``instDecidableEqBool) lhs (mkConst ``Bool.true)
  let h := mkApp2 (mkConst ``Eq.refl [1]) (mkConst ``Bool) (mkConst ``Bool.true)
  addDecl <| .thmDecl { name := n, levelParams := [], type := prop,
                        value := mkApp3 (mkConst ``of_decide_eq_true) prop inst h }

def checkTreeE (inp tb g facts lems t : Expr) : Expr :=
  mkAppN (mkConst ``checkTree) #[inp, tb, g, facts, lems, t]

syntax (name := certDataStx) "cert_data% " ident str : command
@[command_elab certDataStx] def elabCertData : CommandElab := fun stx => do
  let N := stx[1].getId
  let some file := stx[2].isStrLit? | throwUnsupportedSyntax
  liftTermElabM do
    let (sk, c) ← loadCut file
    let pairs := mkApp (mkConst ``List [0]) (mkApp2 (mkConst ``Prod [0, 0]) (mkConst ``Nat) (mkConst ``Rat))
    for p in c.ls do
      addDef (nm N s!"a{p.j}") pairs (toExpr p.a)
      addDef (nm N s!"d{p.j}") (mkConst ``Rat) (toExpr p.d)
      addDef (nm N s!"pf{p.j}") (mkConst ``Tree) (toExpr p.pf)
      addDef (nm N s!"L{p.j}") lemsType (lemsAfter N p.prev)
    for p in c.fs do
      addDef (nm N s!"fin{p.m}") (mkConst ``Tree) (toExpr p.t)
      addDef (nm N s!"LF{p.m}") lemsType (lemsAfter N p.prev)
    addDef (nm N "tree") (mkConst ``Tree) (skelExpr N sk)
    let ix : Index := ⟨sk, c.ls.map fun p => (p.j, p.facts, p.prev), c.fs.map fun p => (p.m, p.facts, p.prev)⟩
    modifyEnv (indexExt.addEntry · (N, ix))
    logInfo m!"{N}: {c.ls.size} lemmas, {c.fs.size} final pieces"

syntax (name := certCheckStx) "cert_check% " ident ident ident ident num num : command
@[command_elab certCheckStx] def elabCertCheck : CommandElab := fun stx => do
  let N := stx[1].getId
  let some i := stx[5].isNatLit? | throwUnsupportedSyntax
  let some k := stx[6].isNatLit? | throwUnsupportedSyntax
  liftTermElabM do
    let inp := Lean.mkConst (← realizeGlobalConstNoOverloadWithInfo stx[2])
    let tb := Lean.mkConst (← realizeGlobalConstNoOverloadWithInfo stx[3])
    let W := Lean.mkConst (← realizeGlobalConstNoOverloadWithInfo stx[4])
    let x ← getIndex N
    let mut idx := 0
    for (j, facts, _) in x.ls do
      if idx % k == i then
        let g := mkApp2 (mkConst ``Goal.row) (mkConst (nm N s!"a{j}")) (mkConst (nm N s!"d{j}"))
        addCheck (nm N s!"okl{j}")
          (checkTreeE inp tb g (toExpr facts) (mkConst (nm N s!"L{j}")) (mkConst (nm N s!"pf{j}")))
      idx := idx + 1
    for (m, facts, _) in x.fs do
      if idx % k == i then
        addCheck (nm N s!"okf{m}")
          (checkTreeE inp tb (mkApp (mkConst ``Goal.tw) W) (toExpr facts) (mkConst (nm N s!"LF{m}"))
            (mkConst (nm N s!"fin{m}")))
      idx := idx + 1

partial def assemble (N : Name) (inp tb g : Expr) : Skel → Facts → Option Nat → Expr
  | .split q y n, facts, prev =>
    mkAppN (mkConst ``checkTree_split_of)
      #[inp, tb, g, toExpr facts, lemsAfter N prev, toExpr q, skelExpr N y, skelExpr N n,
        assemble N inp tb g y ((q, true) :: facts) prev, assemble N inp tb g n ((q, false) :: facts) prev]
  | .lemma j c, facts, _ =>
    mkAppN (mkConst ``checkTree_lemma_of)
      #[inp, tb, g, toExpr facts, mkConst (nm N s!"L{j}"), mkConst (nm N s!"a{j}"), mkConst (nm N s!"d{j}"),
        mkConst (nm N s!"pf{j}"), skelExpr N c, mkConst (nm N s!"okl{j}"), assemble N inp tb g c facts (some j)]
  | .fin m, _, _ => mkConst (nm N s!"okf{m}")

syntax (name := certAssembleStx) "cert_assemble% " ident ident ident ident ident : command
@[command_elab certAssembleStx] def elabCertAssemble : CommandElab := fun stx => do
  let N := stx[1].getId
  let thm := stx[5].getId
  liftTermElabM do
    let inp := Lean.mkConst (← realizeGlobalConstNoOverloadWithInfo stx[2])
    let tb := Lean.mkConst (← realizeGlobalConstNoOverloadWithInfo stx[3])
    let W := Lean.mkConst (← realizeGlobalConstNoOverloadWithInfo stx[4])
    let sk := (← getIndex N).sk
    let g := mkApp (mkConst ``Goal.tw) W
    let nilF := toExpr ([] : Facts)
    let type := mkApp3 (mkConst ``Eq [1]) (mkConst ``Bool)
      (checkTreeE inp tb g nilF (lemsAfter N none) (mkConst (nm N "tree"))) (mkConst ``Bool.true)
    addDecl <| .thmDecl { name := thm, levelParams := [], type, value := assemble N inp tb g sk [] none }

end LeanTax.Cert
