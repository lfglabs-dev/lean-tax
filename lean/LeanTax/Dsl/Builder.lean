import LeanTax.Dsl.Basic
/-!
# Program builder

A small state monad that appends nodes and hands back affine expressions (`Aff`), so the tax rules in
`LeanTax.Model` read like the formulas in `docs/RULES.md`.
-/
namespace LeanTax

/-- An affine expression `c + Σ aₖ · node[k]` that has not been turned into a node yet. -/
structure Aff where
  c  : Rat := 0
  ts : List (Nat × Rat) := []
  deriving Repr, Inhabited

namespace Aff
def const (c : Rat) : Aff := { c := c }
def node (k : Nat) : Aff := { ts := [(k, 1)] }
instance : Add Aff := ⟨fun a b => { c := a.c + b.c, ts := a.ts ++ b.ts }⟩
instance : Neg Aff := ⟨fun a => { c := -a.c, ts := a.ts.map fun (k, x) => (k, -x) }⟩
instance : Sub Aff := ⟨fun a b => a + -b⟩
instance : HMul Rat Aff Aff := ⟨fun r a => { c := r * a.c, ts := a.ts.map fun (k, x) => (k, r * x) }⟩
instance : Coe Rat Aff := ⟨const⟩
def sum (as : List Aff) : Aff := as.foldl (· + ·) (const 0)
end Aff

structure BState where
  revOps : List Op := []
  n      : Nat := 0
  nvars  : Nat := 0
  cons   : List Nat := []
  labels : List (String × Nat) := []
  pfx    : String := ""

abbrev B := StateM BState

namespace B

def emit (op : Op) : B Nat :=
  modifyGet fun s => (s.n, { s with revOps := op :: s.revOps, n := s.n + 1 })

/-- A fresh decision amount. -/
def var : B Aff := do
  let s ← get
  set { s with nvars := s.nvars + 1 }
  return .node (← emit (.var s.nvars))

/-- Turn an affine expression into a node (reusing the node when it already is one). -/
def mat (a : Aff) : B Nat :=
  match a.c == 0, a.ts with
  | true, [(k, x)] => if x == 1 then pure k else emit (.lin a.c a.ts)
  | _, _ => emit (.lin a.c a.ts)

/-- Name a value for reports; returns it as an expression backed by a node. -/
def label (name : String) (a : Aff) : B Aff := do
  let k ← mat a
  modify fun s => { s with labels := (s.pfx ++ name, k) :: s.labels }
  return .node k

/-- Prefix for the labels that follow (e.g. the plan year). -/
def setPrefix (p : String) : B Unit := modify fun s => { s with pfx := p }

/-- `max 0 (a - b)` -/
def relu (a : Aff) (b : Rat := 0) : B Aff := do
  let k ← mat a
  return .node (← emit (.relu k b))

/-- `max 0 a` -/
def pos (a : Aff) : B Aff := relu a 0

/-- `min a b = a - max 0 (a - b)` -/
def min (a b : Aff) : B Aff := do
  let r ← relu (a - b) 0
  return a - r

/-- `min a cap` for a constant cap. -/
def minC (a : Aff) (cap : Rat) : B Aff := do
  let r ← relu a cap
  return a - r

/-- `1` if `a > b` (strict) or `a ≥ b`, else `0`. -/
def step (a : Aff) (b : Rat) (strict : Bool) : B Aff := do
  let k ← mat a
  return .node (← emit (.step k b strict))

/-- `x` if `a > b` (strict) or `a ≥ b`, else `0`. -/
def gate (a : Aff) (b : Rat) (strict : Bool) (x : Aff) : B Aff := do
  let k ← mat a
  let kx ← mat x
  return .node (← emit (.gate k b strict kx))

/-- Require `a ≥ 0` for the plan to be legal. -/
def require (a : Aff) : B Unit := do
  let k ← mat a
  modify fun s => { s with cons := k :: s.cons }

/-- Piecewise-linear schedule `f(x)` for `x ≥ 0`, given as `[(lower bound, marginal rate)]` starting at `0`:
`f(x) = r₀·x + Σᵢ (rᵢ - rᵢ₋₁) · max 0 (x - lᵢ)`. -/
def schedule (brs : List (Rat × Rat)) (x : Aff) : B Aff := do
  match brs with
  | [] => return .const 0
  | (_, r0) :: rest =>
    let mut acc : Aff := r0 * x
    let mut prev := r0
    for (lo, r) in rest do
      let z ← relu x lo
      acc := acc + (r - prev) * z
      prev := r
    return acc

/-- Run a builder; its result is the objective node plus extra data. -/
def buildWith {α} (m : B (Aff × α)) : Program × α :=
  let ((obj, a), s) := StateT.run (m := Id) (do let (o, a) ← m; let k ← mat o; pure (k, a)) ({} : BState)
  ({ ops := s.revOps.reverse, obj := obj, cons := s.cons.reverse, nvars := s.nvars,
     labels := s.labels.reverse }, a)

def build (m : B Aff) : Program := (buildWith (do let o ← m; pure (o, ()))).1

end B
end LeanTax
