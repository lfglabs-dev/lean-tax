import LeanTax.Model.Build
/-!
# Plans, legality and terminal wealth

The two functions the optimality theorem is about. Both evaluate the exact programs of `LeanTax.Model.Build`:
the household program (federal tax, Medicare, accounts, cash flow) and, for each year, the state-tax program of
the state lived in.
-/
namespace LeanTax

/-- One year of decisions (RULES §2). `sell` has one entry per taxable lot held at the start of the year.
`spending` must cover the cost-of-living-adjusted floor plus any move cost, and `stateTaxPaid` must cover the
state income tax owed (both checked by `legal`); paying more is allowed but never helps. -/
structure YearPlan where
  state        : Juris
  conv         : Rat
  wiraJack     : Rat
  wiraJill     : Rat
  wrothJack    : Rat
  wrothJill    : Rat
  whsaJack     : Rat
  whsaJill     : Rat
  spending     : Rat
  stateTaxPaid : Rat
  sell         : List Rat
  deriving Repr, Inhabited, Lean.FromJson, Lean.ToJson

structure Plan where
  years : List YearPlan
  deriving Repr, Inhabited, Lean.FromJson, Lean.ToJson

def Plan.path (P : Plan) : List Juris := P.years.map (·.state)

/-- Decision amounts in program-variable order. -/
def Plan.amounts (P : Plan) : List Rat :=
  P.years.flatMap fun y =>
    [y.conv, y.wiraJack, y.wiraJill, y.wrothJack, y.wrothJill, y.whsaJack, y.whsaJill, y.spending,
      y.stateTaxPaid] ++ y.sell

/-- The plan has one entry per year and one sale amount per lot held that year. -/
def Plan.shapeOk (inp : CaseInput) (P : Plan) : Bool :=
  P.years.length == inp.years.length &&
  P.years.zipIdx.all fun (y, t) => y.sell.length == inp.lots0.length + t

/-- Whether the household keeps its wages each year: always, except in years where wages are tied to living in
the home state. -/
def workingFlags (inp : CaseInput) (path : List Juris) : List Bool :=
  (inp.years.zip path).map fun (y, s) => !(y.wagesTied && s != inp.home)

/-- RULES §6: spending required in a year lived in `s` after living in `prev`. -/
def spendingFloor (y : YearInput) (prev s : Juris) : Rat :=
  y.spending * (y.stateOf s).col + (if s != prev then y.moveCost else 0)

/-- RULES §7: state income tax owed, from the 13 inputs listed at `stateProgram`. -/
def stateLiability (y : YearInput) (s : Juris) (xs : List Rat) : Rat :=
  let p := stateProgram y s
  getV (p.evalAll xs) p.obj

def program (inp : CaseInput) (P : Plan) : Program × List YearHandles :=
  buildProgram inp (workingFlags inp P.path)

/-- `(year inputs, state, previous state)` for each plan year. -/
def stays (inp : CaseInput) (P : Plan) : List (YearInput × Juris × Juris) :=
  inp.years.zip (P.path.zip (inp.home :: P.path))

/-- A plan is legal when it has the right shape, respects the move limit, every amount is `≥ 0`, every
requirement of the household program holds (no negative balance, caps, HSA use, deposit `≥ 0`, …), and each year
spends at least the required floor and pays at least the state tax owed. -/
def legal (inp : CaseInput) (P : Plan) : Bool :=
  P.shapeOk inp && decide (countMoves inp.home P.path ≤ inp.maxMoves) &&
  P.amounts.all (fun a => decide (0 ≤ a)) &&
  (let (prog, hs) := program inp P
   let vals := prog.evalAll P.amounts
   (prog.cons.all fun c => decide (0 ≤ getV vals c)) &&
   ((stays inp P).zip hs).all fun ((y, s, prev), h) =>
     decide (spendingFloor y prev s ≤ getV vals h.spend) &&
     decide (stateLiability y s (h.inputs.map (getV vals)) ≤ getV vals h.taxPaid))

/-- Terminal wealth at the end of the last plan year (RULES §8). -/
def terminalWealth (inp : CaseInput) (P : Plan) : Rat :=
  let prog := (program inp P).1
  getV (prog.evalAll P.amounts) prog.obj

end LeanTax
