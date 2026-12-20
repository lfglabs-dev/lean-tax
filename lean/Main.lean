import LeanTax
import LeanTax.Fidelity
/-!
# `lean-tax` command line

* `lean-tax eval <case.json> <plan.json> [--write-plan <out.json>]` — legality, terminal wealth and a per-year
  breakdown, computed by the same Lean functions the optimality theorem is about (compiled, so this is a report,
  not a proof). Missing amounts are `0`; missing `spending` / `stateTaxPaid` are the smallest legal values.
* `lean-tax export <case.json>` — every program of the case (household programs per wage pattern, state-tax
  programs per year and state), as JSON, for the external search and certificate tools.
* `lean-tax year <cases.jsonl>` — one tax year of the model on arbitrary incomes (AGI, taxable Social Security,
  taxable income, federal income tax, NIIT, payroll, state tax, Medicare premiums at a given MAGI), for the
  statutory-fidelity audit against external tax calculators (`LeanTax.Fidelity`, `audit/fidelity.sh`).
-/
open Lean LeanTax

def ratStr (q : Rat) : String := if q.den == 1 then toString q.num else s!"{q.num}/{q.den}"

/-- Decimal rendering, rounded to cents (display only). -/
def ratDec (q : Rat) : String :=
  let c : Int := (q * 100).floor
  let c := if q * 100 - c ≥ 1/2 then c + 1 else c
  let neg := c < 0
  let a := c.natAbs
  let s := s!"{a / 100}.{if a % 100 < 10 then "0" else ""}{a % 100}"
  if neg then "-" ++ s else s

def opJson : Op → Json
  | .var j        => Json.arr #["var", j]
  | .lin c ts     => Json.arr #["lin", ratStr c, Json.arr (ts.toArray.map fun (k, a) => Json.arr #[k, ratStr a])]
  | .relu k b     => Json.arr #["relu", k, ratStr b]
  | .step k b s   => Json.arr #["step", k, ratStr b, s]
  | .gate k b s x => Json.arr #["gate", k, ratStr b, s, x]

def programJson (p : Program) : Json :=
  Json.mkObj [("ops", Json.arr (p.ops.toArray.map opJson)), ("obj", p.obj),
    ("cons", Json.arr (p.cons.toArray.map toJson)), ("nvars", p.nvars),
    ("labels", Json.arr (p.labels.toArray.map fun (n, k) => Json.arr #[n, k]))]

def readJson (path : String) : IO Json := do
  match Json.parse (← IO.FS.readFile path) with
  | .ok j => pure j
  | .error e => throw <| IO.userError s!"{path}: {e}"

def decode (α) [FromJson α] (path : String) : IO α := do
  match fromJson? (← readJson path) with
  | .ok v => pure v
  | .error e => throw <| IO.userError s!"{path}: {e}"

/-- A plan as written by a person or a solver: amounts default to `0`; `spending` and `stateTaxPaid` default to
the smallest legal values (the floor, and the tax owed). -/
structure YearPlanIn where
  state        : Juris
  conv         : Option Rat
  wiraJack     : Option Rat
  wiraJill     : Option Rat
  wrothJack    : Option Rat
  wrothJill    : Option Rat
  whsaJack     : Option Rat
  whsaJill     : Option Rat
  spending     : Option Rat
  stateTaxPaid : Option Rat
  sell         : Option (List Rat)
  deriving FromJson

structure PlanIn where
  years : List YearPlanIn
  deriving FromJson

/-- Fill defaults. State tax owed in year `t` depends only on earlier years' payments, so fill year by year. -/
def complete (inp : CaseInput) (pin : PlanIn) : Plan := Id.run do
  let z := fun (o : Option Rat) => o.getD 0
  let mut P : Plan := { years := pin.years.zipIdx.map fun (y, t) =>
    { state := y.state, conv := z y.conv, wiraJack := z y.wiraJack, wiraJill := z y.wiraJill,
      wrothJack := z y.wrothJack, wrothJill := z y.wrothJill, whsaJack := z y.whsaJack, whsaJill := z y.whsaJill,
      spending := 0, stateTaxPaid := 0, sell := y.sell.getD (List.replicate (inp.lots0.length + t) 0) } }
  let st := stays inp P
  P := { years := (P.years.zip (pin.years.zip st)).map fun (y, yi, (yr, s, prev)) =>
    { y with spending := yi.spending.getD (spendingFloor yr prev s) } }
  for t in [0:P.years.length] do
    match (pin.years[t]?.bind (·.stateTaxPaid)) with
    | some v => P := { years := P.years.modify t fun y => { y with stateTaxPaid := v } }
    | none =>
      let (prog, hs) := program inp P
      let vals := prog.evalAll P.amounts
      match hs[t]?, st[t]? with
      | some h, some (yr, s, _) =>
        let owed := stateLiability yr s (h.inputs.map (getV vals))
        P := { years := P.years.modify t fun y => { y with stateTaxPaid := owed } }
      | _, _ => pure ()
  return P

def evalCmd (casePath planPath : String) (planOut : Option String) : IO Unit := do
  let inp ← decode CaseInput casePath
  let pin ← decode PlanIn planPath
  unless pin.years.length == inp.years.length do
    throw <| .userError s!"{planPath}: {pin.years.length} years, the case has {inp.years.length}"
  let P := complete inp pin
  if let some o := planOut then IO.FS.writeFile o (toJson P).pretty
  let (prog, hs) := program inp P
  let vals := prog.evalAll P.amounts
  let failed := prog.cons.filter fun c => getV vals c < 0
  let negAmounts := (P.amounts.zipIdx.filter fun (a, _) => a < 0).map (·.2)
  let yearRows := ((stays inp P).zip (hs.zip P.years)).map fun ((y, s, prev), h, yp) =>
    let owed := stateLiability y s (h.inputs.map (getV vals))
    Json.mkObj [("year", y.year), ("state", toJson s),
      ("spending_floor", ratDec (spendingFloor y prev s)), ("spending", ratDec yp.spending),
      ("state_tax_owed", ratDec owed), ("state_tax_paid", ratDec yp.stateTaxPaid),
      ("spending_ok", decide (spendingFloor y prev s ≤ yp.spending)),
      ("state_tax_ok", decide (owed ≤ yp.stateTaxPaid))]
  let report := Json.mkObj [
    ("legal", legal inp P),
    ("shape_ok", P.shapeOk inp),
    ("moves", countMoves inp.home P.path),
    ("max_moves", inp.maxMoves),
    ("terminal_wealth", ratStr (terminalWealth inp P)),
    ("terminal_wealth_usd", ratDec (terminalWealth inp P)),
    ("failed_requirements", Json.arr (failed.toArray.map fun (c : Nat) => Json.mkObj [("node", toJson c),
        ("value_usd", toJson (ratDec (getV vals c)))])),
    ("negative_amounts", toJson negAmounts),
    ("years", Json.arr yearRows.toArray),
    ("labels", Json.arr (prog.labels.toArray.map fun ((n, k) : String × Nat) =>
        Json.arr #[toJson n, toJson k, toJson (ratDec (getV vals k))]))]
  IO.println report.pretty

def handlesJson (h : YearHandles) : Json :=
  Json.mkObj [("spend", h.spend), ("tax_paid", h.taxPaid), ("inputs", toJson h.inputs)]

/-- Every program the search and the certificates need, for one case. -/
def exportCmd (casePath : String) : IO Unit := do
  let inp ← decode CaseInput casePath
  let tied := (inp.years.zipIdx.filter (·.1.wagesTied)).map (·.2)
  let patterns : List (List Bool) := (List.range (2 ^ tied.length)).map fun m =>
    (List.range inp.years.length).map fun t =>
      match tied.idxOf? t with
      | some i => (m >>> i) % 2 == 0
      | none => true
  let households := patterns.map fun w =>
    let (prog, hs) := buildProgram inp w
    Json.mkObj [("working", toJson w), ("program", programJson prog),
      ("handles", Json.arr (hs.toArray.map handlesJson))]
  let years := inp.years.map fun y =>
    Json.mkObj [("year", y.year), ("spending", ratStr y.spending), ("move_cost", ratStr y.moveCost),
      ("wages_tied", y.wagesTied),
      ("states", Json.arr (Juris.all.toArray.map fun s =>
        Json.mkObj [("state", toJson s), ("col", ratStr (y.stateOf s).col),
          ("has_income_tax", (y.stateOf s).hasIncomeTax),
          ("program", programJson (stateProgram y s))]))]
  IO.println (Json.mkObj [("name", inp.name), ("home", toJson inp.home), ("max_moves", inp.maxMoves),
    ("lots0", inp.lots0.length), ("households", Json.arr households.toArray),
    ("years", Json.arr years.toArray)]).compress

def main (args : List String) : IO UInt32 := do
  match args with
  | ["eval", c, p] => evalCmd c p none; pure 0
  | ["eval", c, p, "--write-plan", o] => evalCmd c p (some o); pure 0
  | ["export", c] => exportCmd c; pure 0
  | ["year", f] => LeanTax.Fidelity.yearCmd f
  | _ =>
    IO.eprintln ("usage: lean-tax eval <case.json> <plan.json> [--write-plan <out.json>] | lean-tax export <case.json>"
      ++ " | lean-tax year <cases.jsonl>")
    pure 2
