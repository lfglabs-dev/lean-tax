/-!
# Tax programs

A tax computation is written as a *program*: a list of nodes, each computed exactly (over `Rat`) from the plan's
decision amounts and from earlier nodes. Only five kinds of node exist, and together they express every rule in
`docs/RULES.md`:

* `var j`        — the plan's j-th decision amount;
* `lin c ts`     — `c + Σ aₖ · node[k]` (an affine combination of earlier nodes);
* `relu k b`     — `max 0 (node[k] - b)` (brackets, floors, caps, phase-outs, `min`/`max`);
* `step k b s`   — `1` if `node[k] > b` (`s = true`) or `node[k] ≥ b` (`s = false`), else `0` (Medicare tiers);
* `gate k b s x` — `node[x]` if that same test holds, else `0` (income cliffs such as "exclusion lost above AGI X").

The program is the model: `terminalWealth` and `legal` (in `LeanTax.Model`) are defined by evaluating it.
-/
namespace LeanTax

inductive Op where
  | var  (j : Nat)
  | lin  (c : Rat) (terms : List (Nat × Rat))
  | relu (k : Nat) (b : Rat)
  | step (k : Nat) (b : Rat) (strict : Bool)
  | gate (k : Nat) (b : Rat) (strict : Bool) (x : Nat)
  deriving Repr, Inhabited, DecidableEq

structure Program where
  /-- node `i` is `ops[i]` -/
  ops    : List Op
  /-- node holding terminal wealth -/
  obj    : Nat
  /-- nodes that must be `≥ 0` for the plan to be legal -/
  cons   : List Nat
  /-- number of decision amounts the program reads -/
  nvars  : Nat
  /-- human-readable names of some nodes (reporting only; never used by the proofs) -/
  labels : List (String × Nat)
  deriving Repr, Inhabited

/-- Value of node `k`, or `0` if out of range. -/
def getV (vals : List Rat) (k : Nat) : Rat := vals.getD k 0

/-- The comparison used by `step` and `gate`. -/
def testGt (x b : Rat) (strict : Bool) : Bool := if strict then decide (b < x) else decide (b ≤ x)

def dotNodes (vals : List Rat) : List (Nat × Rat) → Rat
  | [] => 0
  | (k, a) :: ts => a * getV vals k + dotNodes vals ts

def Op.eval (amounts vals : List Rat) : Op → Rat
  | .var j        => amounts.getD j 0
  | .lin c ts     => c + dotNodes vals ts
  | .relu k b     => max 0 (getV vals k - b)
  | .step k b s   => if testGt (getV vals k) b s then 1 else 0
  | .gate k b s x => if testGt (getV vals k) b s then getV vals x else 0

/-- Evaluate nodes in order; node `i` sees the values of nodes `0..i-1`. -/
def evalOps (amounts : List Rat) (vals : List Rat) : List Op → List Rat
  | [] => vals
  | op :: ops => evalOps amounts (vals ++ [op.eval amounts vals]) ops

def Program.evalAll (p : Program) (amounts : List Rat) : List Rat := evalOps amounts [] p.ops

/-- Every reference in node `i` points to a node `< i`. -/
def Op.refsBelow (i : Nat) : Op → Bool
  | .var _        => true
  | .lin _ ts     => ts.all (·.1 < i)
  | .relu k _     => k < i
  | .step k _ _   => k < i
  | .gate k _ _ x => k < i && x < i

def Program.wf (p : Program) : Bool :=
  (p.ops.zipIdx.all fun (op, i) => op.refsBelow i) && p.obj < p.ops.length &&
  p.cons.all (· < p.ops.length)

end LeanTax
