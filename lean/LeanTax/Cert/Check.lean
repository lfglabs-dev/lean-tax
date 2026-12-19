import LeanTax.Model
/-!
# Optimality certificates

An untrusted search produces a *tree*: internal nodes split the set of plans by a yes/no question (is the state
lived in during year `t` in a given set? which side of its threshold is a `relu` / `step` / `gate` node on?), and
each leaf carries a linear-programming dual certificate showing that every legal plan reaching that leaf has
terminal wealth `≤ W`. `checkTree` re-checks all of it with exact rational arithmetic; `LeanTax.Cert.Sound`
proves that a successful check implies `∀ P, legal inp P → terminalWealth inp P ≤ W`.

LP variables are node values: household node `i` is variable `i`; node `i` of the state-tax program of year `t`
is variable `stateBase + t * stateStride + i`.
-/
namespace LeanTax.Cert

/-! ## A sparse accumulator (binary trie keyed by variable number) -/

inductive Acc where
  | nil
  | node (v : Rat) (z o : Acc)
  deriving Inhabited

namespace Acc

/-- Add `x` at key `k` (keys must be `< 2 ^ fuel`). -/
def add : Nat → Acc → Nat → Rat → Acc
  | _, nil, 0, x => node x nil nil
  | _, node v z o, 0, x => node (v + x) z o
  | 0, t, _ + 1, _ => t
  | f + 1, nil, k + 1, x =>
    if (k + 1) % 2 = 0 then node 0 (add f nil ((k + 1) / 2) x) nil
    else node 0 nil (add f nil ((k + 1) / 2) x)
  | f + 1, node v z o, k + 1, x =>
    if (k + 1) % 2 = 0 then node v (add f z ((k + 1) / 2) x) o
    else node v z (add f o ((k + 1) / 2) x)

def get : Nat → Acc → Nat → Rat
  | _, nil, _ => 0
  | _, node v _ _, 0 => v
  | 0, node .., _ + 1 => 0
  | f + 1, node _ z o, k + 1 => if (k + 1) % 2 = 0 then get f z ((k + 1) / 2) else get f o ((k + 1) / 2)

def allZero : Acc → Bool
  | nil => true
  | node v z o => v == 0 && allZero z && allZero o

/-- The accumulator is `c` at key `k` and `0` elsewhere. -/
def single : Nat → Acc → Nat → Rat → Bool
  | _, nil, _, c => c == 0
  | _, node v z o, 0, c => v == c && allZero z && allZero o
  | 0, node .., _ + 1, _ => false
  | f + 1, node v z o, k + 1, c =>
    v == 0 && (if (k + 1) % 2 = 0 then single f z ((k + 1) / 2) c && allZero o
               else allZero z && single f o ((k + 1) / 2) c)

end Acc

/-! ## Rows -/

/-- `Σ a·x ≤ rhs`, or `= rhs` when `eq`. -/
structure Row where
  a   : List (Nat × Rat)
  rhs : Rat
  eq  : Bool
  deriving Inhabited

def fuel : Nat := 16
def stateBase : Nat := 4096
def stateStride : Nat := 1024

/-- The yes/no outcome a region split refers to (`false` for nodes without a threshold). -/
def Op.test (vals : List Rat) : Op → Bool
  | .relu k b     => decide (b ≤ getV vals k)
  | .step k b s   => testGt (getV vals k) b s
  | .gate k b s _ => testGt (getV vals k) b s
  | _             => false

/-- Row `kind` of op `i` (variable `o + i`). `link = none` for the household program (its `var` nodes are plan
amounts, `≥ 0`); `link = some ins` for a state program (its `var j` node equals household node `ins[j]`).
`reg` is the known outcome of `Op.test`, if any. -/
def opRow (o : Nat) (link : Option (List Nat)) (i : Nat) (reg : Option Bool) : Op → Nat → Option Row
  | .var j, 0 => match link with
    | none => some ⟨[(o + i, -1)], 0, false⟩
    | some ins => some ⟨(o + i, 1) :: (match ins[j]? with | some m => [(m, -1)] | none => []), 0, true⟩
  | .lin c ts, 0 => some ⟨(o + i, 1) :: ts.map (fun (k, a) => (o + k, -a)), c, true⟩
  | .relu _ _, 0 => some ⟨[(o + i, -1)], 0, false⟩
  | .relu k b, 1 => some ⟨[(o + k, 1), (o + i, -1)], b, false⟩
  | .relu k b, 2 => match reg with
    | some true => some ⟨[(o + i, 1), (o + k, -1)], -b, true⟩
    | some false => some ⟨[(o + i, 1)], 0, true⟩
    | none => none
  | .relu k b, 3 => match reg with
    | some true => some ⟨[(o + k, -1)], -b, false⟩
    | some false => some ⟨[(o + k, 1)], b, false⟩
    | none => none
  | .step _ _ _, 0 => some ⟨[(o + i, -1)], 0, false⟩
  | .step _ _ _, 1 => some ⟨[(o + i, 1)], 1, false⟩
  | .step _ _ _, 2 => match reg with
    | some true => some ⟨[(o + i, 1)], 1, true⟩
    | some false => some ⟨[(o + i, 1)], 0, true⟩
    | none => none
  | .step k b _, 3 => match reg with
    | some true => some ⟨[(o + k, -1)], -b, false⟩
    | some false => some ⟨[(o + k, 1)], b, false⟩
    | none => none
  | .gate _ _ _ x, 2 => match reg with
    | some true => some ⟨[(o + i, 1), (o + x, -1)], 0, true⟩
    | some false => some ⟨[(o + i, 1)], 0, true⟩
    | none => none
  | .gate k b _ _, 3 => match reg with
    | some true => some ⟨[(o + k, -1)], -b, false⟩
    | some false => some ⟨[(o + k, 1)], b, false⟩
    | none => none
  | _, _ => none

/-- Add `μ · row` to the running combination (`acc`, `rhs`); fails on a negative multiplier for a `≤` row or a
variable number out of range. -/
def addRow (acc : Acc) (rhs : Rat) (mu : Rat) (r : Row) : Option (Acc × Rat) :=
  if (r.eq || decide (0 ≤ mu)) && r.a.all (fun (k, _) => decide (k < 2 ^ fuel)) then
    some (r.a.foldl (fun t (k, a) => Acc.add fuel t k (mu * a)) acc, rhs + mu * r.rhs)
  else none

/-! ## Questions, facts and leaves -/

/-- A split question. `reg sp i`: outcome of `Op.test` at node `i` of the household program (`sp = 0`) or of the
state program of year `t` (`sp = t + 1`). `mem t mask`: is the state of year `t` in the set `mask` (bit
`Juris.idx`)? -/
inductive Q where
  | reg (sp i : Nat)
  | mem (t mask : Nat)
  deriving Inhabited, DecidableEq

abbrev Facts := List (Q × Bool)

def allStates : Nat := 2 ^ 51 - 1

/-- States still possible in year `t`. -/
def maskOf (facts : Facts) (t : Nat) : Nat :=
  facts.foldl (fun m (q, b) => match q with
    | .mem t' mask => if t' = t then (if b then m &&& mask else m &&& (allStates ^^^ mask)) else m
    | .reg .. => m) allStates

def regOf (facts : Facts) (sp i : Nat) : Option Bool :=
  (facts.find? fun (q, _) => q == .reg sp i).map (·.2)

def bit (s : Juris) : Nat := 2 ^ s.idx

/-- A move is forced in year `t` when no state is possible both this year and last year. -/
def forcedMove (inp : CaseInput) (facts : Facts) (t : Nat) : Bool :=
  let prev := if t = 0 then bit inp.home else maskOf facts (t - 1)
  maskOf facts t &&& prev == 0

def colMin (y : YearInput) (mask : Nat) : Option Rat :=
  Juris.all.foldl (fun acc s => if mask.testBit s.idx then
    (match acc with | none => some (y.stateOf s).col | some c => some (min c (y.stateOf s).col)) else acc) none

/-- Lower bound on `spending` in year `t` valid for every state still possible. -/
def floorBound (inp : CaseInput) (facts : Facts) (t : Nat) (y : YearInput) : Rat :=
  y.spending * ((colMin y (maskOf facts t)).getD 0) + (if forcedMove inp facts t then y.moveCost else 0)

/-- The single state possible in year `t`, if exactly one is. -/
def onlyState (facts : Facts) (t : Nat) : Option Juris :=
  let m := maskOf facts t
  Juris.all.find? fun s => m == bit s

/-- Whether the household keeps its wages in year `t`, if the facts decide it. -/
def workingAt (inp : CaseInput) (facts : Facts) (y : YearInput) (t : Nat) : Option Bool :=
  if !y.wagesTied then some true
  else
    let m := maskOf facts t
    if m == bit inp.home then some true
    else if m &&& bit inp.home == 0 then some false
    else none

/-- Wage pattern implied by the facts (fails if some wage-tied year is undecided). -/
def workingOf (inp : CaseInput) (facts : Facts) : Option (List Bool) :=
  inp.years.zipIdx.mapM fun (y, t) => workingAt inp facts y t

/-- Precomputed programs (each one proved equal to what `buildProgram` / `stateProgram` return). -/
structure Tables where
  house  : List (List Bool × Program × List YearHandles)
  states : List ((Nat × Juris) × Program)
  deriving Inhabited

/-- The fields of a program the certificates use. -/
def progMatch (p q : Program) : Bool :=
  p.ops == q.ops && p.obj == q.obj && p.cons == q.cons && p.nvars == q.nvars

/-- A household-program table entry is what `buildProgram` returns, is well formed, and fits the numbering. -/
def houseOk (inp : CaseInput) (e : List Bool × Program × List YearHandles) : Bool :=
  let r := buildProgram inp e.1
  progMatch r.1 e.2.1 && r.2 == e.2.2 && e.2.1.wf && decide (e.2.1.ops.length ≤ stateBase) &&
  e.2.2.length == inp.years.length &&
  e.2.2.all fun h => decide (h.spend < e.2.1.ops.length) && decide (h.taxPaid < e.2.1.ops.length) &&
    h.inputs.all (· < e.2.1.ops.length)

/-- A state-program table entry is what `stateProgram` returns, is well formed, and fits the numbering. -/
def stateOk (inp : CaseInput) (e : (Nat × Juris) × Program) : Bool :=
  match inp.years[e.1.1]? with
  | some y => progMatch (stateProgram y e.1.2) e.2 && e.2.wf && decide (e.2.ops.length ≤ stateStride)
  | none => false

def Tables.valid (inp : CaseInput) (tb : Tables) : Bool :=
  tb.house.all (houseOk inp) &&
  inp.years.all (fun y => decide (0 ≤ y.spending) && decide (0 ≤ y.moveCost)) &&
  tb.states.all (stateOk inp)

def Tables.findHouse (tb : Tables) (w : List Bool) : Option (Program × List YearHandles) :=
  (tb.house.find? (·.1 == w)).map (·.2)

def Tables.findState (tb : Tables) (t : Nat) (s : Juris) : Option Program :=
  (tb.states.find? fun e => e.1.1 == t && e.1.2 == s).map (·.2)

/-- Multipliers for the rows of one program, sorted by node: `(node, row kind, μ)`. -/
abbrev Mults := List (Nat × Nat × Rat)

/-- Walk a program's ops once, adding the rows named in `ms` (which must be sorted by node). -/
def walk (o : Nat) (link : Option (List Nat)) (facts : Facts) (sp : Nat) :
    List Op → Nat → Mults → Acc → Rat → Option (Acc × Rat)
  | [], _, ms, acc, r => if ms.isEmpty then some (acc, r) else none
  | op :: ops, i, ms, acc, r =>
    let mine := ms.takeWhile (·.1 == i)
    let rest := ms.dropWhile (·.1 == i)
    let reg := regOf facts sp i
    match mine.foldlM (fun (acc, r) (_, kind, mu) => (opRow o link i reg op kind).bind (addRow acc r mu ·))
      (acc, r) with
    | some (acc', r') => walk o link facts sp ops (i + 1) rest acc' r'
    | none => none

inductive Leaf where
  /-- LP certificate: `Σ μ·row = c · goal` with `c = 1` and `Σ μ·rhs ≤ bound`, or `c = 0` and `Σ μ·rhs < 0`
  (rows: household and state-program nodes, requirements, spending floors, state tax paid, proved lemmas). -/
  | lp (c : Rat) (house : Mults) (states : List (Nat × Mults)) (cons : List (Nat × Rat))
       (floors : List (Nat × Rat)) (taxes : List (Nat × Rat)) (lems : List (Nat × Rat))
  /-- Some year has no possible state left. -/
  | empty
  /-- More forced moves than allowed. -/
  | moves
  deriving Inhabited

/-- A certificate tree. `lemma a d proof child`: `proof` shows `Σ a·x ≤ d` for every legal plan that reaches
this node; `child` may then use that row (a cutting plane, or a bound on a node value). -/
inductive Tree where
  | leaf (l : Leaf)
  | split (q : Q) (yes no : Tree)
  | lemma (a : List (Nat × Rat)) (d : Rat) (proof child : Tree)
  deriving Inhabited

/-- What a (sub)tree proves: terminal wealth `≤ W`, or a linear inequality `Σ a·x ≤ d` over node values. -/
inductive Goal where
  | tw (W : Rat)
  | row (a : List (Nat × Rat)) (d : Rat)
  deriving Inhabited

def stateOffset (t : Nat) : Nat := stateBase + t * stateStride

def stateStep (tb : Tables) (facts : Facts) (hs : List YearHandles) (st : Acc × Rat) (e : Nat × Mults) :
    Option (Acc × Rat) := do
  let s ← onlyState facts e.1
  let sp ← tb.findState e.1 s
  let h ← hs[e.1]?
  walk (stateOffset e.1) (some h.inputs) facts (e.1 + 1) sp.ops 0 e.2 st.1 st.2

def consStep (prog : Program) (st : Acc × Rat) (e : Nat × Rat) : Option (Acc × Rat) := do
  let k ← prog.cons[e.1]?
  addRow st.1 st.2 e.2 ⟨[(k, -1)], 0, false⟩

def floorStep (inp : CaseInput) (facts : Facts) (hs : List YearHandles) (st : Acc × Rat) (e : Nat × Rat) :
    Option (Acc × Rat) := do
  let h ← hs[e.1]?
  let y ← inp.years[e.1]?
  addRow st.1 st.2 e.2 ⟨[(h.spend, -1)], -floorBound inp facts e.1 y, false⟩

def taxStep (tb : Tables) (facts : Facts) (hs : List YearHandles) (st : Acc × Rat) (e : Nat × Rat) :
    Option (Acc × Rat) := do
  let s ← onlyState facts e.1
  let sp ← tb.findState e.1 s
  let h ← hs[e.1]?
  addRow st.1 st.2 e.2 ⟨[(stateOffset e.1 + sp.obj, 1), (h.taxPaid, -1)], 0, false⟩

/-- A proved lemma, by its position in the list of lemmas in scope (most recent first). -/
def lemStep (lems : List Row) (st : Acc × Rat) (e : Nat × Rat) : Option (Acc × Rat) := do
  let r ← lems[e.1]?
  addRow st.1 st.2 e.2 r

/-- Combine all rows named by the certificate. -/
def combine (inp : CaseInput) (tb : Tables) (facts : Facts) (lems : List Row) (prog : Program)
    (hs : List YearHandles) (house : Mults) (states : List (Nat × Mults)) (cons : List (Nat × Rat))
    (floors : List (Nat × Rat)) (taxes : List (Nat × Rat)) (lm : List (Nat × Rat)) : Option (Acc × Rat) := do
  let st ← walk 0 none facts 0 prog.ops 0 house .nil 0
  let st ← states.foldlM (stateStep tb facts hs) st
  let st ← cons.foldlM (consStep prog) st
  let st ← floors.foldlM (floorStep inp facts hs) st
  let st ← taxes.foldlM (taxStep tb facts hs) st
  lm.foldlM (lemStep lems) st

/-- The combination `acc` (with right-hand side `r`) proves the goal: it is `c` times the goal's row, and
`r ≤ bound` (`c = 1`) or `r < 0` (`c = 0`, the rows are contradictory). -/
def goalOk (prog : Program) (c : Rat) (acc : Acc) (r : Rat) : Goal → Bool
  | .tw W => acc.single fuel prog.obj c && ((c == 1 && decide (r ≤ W)) || (c == 0 && decide (r < 0)))
  | .row a d => (a.all fun x => decide (x.1 < 2 ^ fuel)) &&
      (a.foldl (fun t x => Acc.add fuel t x.1 (-c * x.2)) acc).allZero &&
      ((c == 1 && decide (r ≤ d)) || (c == 0 && decide (r < 0)))

def checkLP (inp : CaseInput) (tb : Tables) (g : Goal) (facts : Facts) (lems : List Row) (c : Rat)
    (house : Mults) (states : List (Nat × Mults)) (cons : List (Nat × Rat)) (floors : List (Nat × Rat))
    (taxes : List (Nat × Rat)) (lm : List (Nat × Rat)) : Bool :=
  match workingOf inp facts >>= tb.findHouse with
  | none => false
  | some (prog, hs) =>
    match combine inp tb facts lems prog hs house states cons floors taxes lm with
    | none => false
    | some (acc, r) => goalOk prog c acc r g

def checkLeaf (inp : CaseInput) (tb : Tables) (g : Goal) (facts : Facts) (lems : List Row) : Leaf → Bool
  | .lp c house states cons floors taxes lm => checkLP inp tb g facts lems c house states cons floors taxes lm
  | .empty => (List.range inp.years.length).any fun t => maskOf facts t == 0
  | .moves => decide (inp.maxMoves < ((List.range inp.years.length).filter (forcedMove inp facts)).length)

def checkTree (inp : CaseInput) (tb : Tables) : Goal → Facts → List Row → Tree → Bool
  | g, facts, lems, .leaf l => checkLeaf inp tb g facts lems l
  | g, facts, lems, .split q yes no =>
    checkTree inp tb g ((q, true) :: facts) lems yes && checkTree inp tb g ((q, false) :: facts) lems no
  | g, facts, lems, .lemma a d proof child =>
    checkTree inp tb (.row a d) facts lems proof && checkTree inp tb g facts (⟨a, d, false⟩ :: lems) child

end LeanTax.Cert
