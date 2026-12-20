import LeanTax.Model
/-!
# One tax year of the model, for the statutory-fidelity audit

`lean-tax year <cases.jsonl>` (see `Main.lean`) evaluates one tax year of the model on arbitrary incomes so the
numbers can be compared with external tax calculators (`audit/fidelity.sh`). Nothing here is a new rule: each case
becomes a one-year `CaseInput` and `Plan`, and the numbers come from the model's own functions —
`program` (→ `buildProgram` → `yearBlock` → `taxableSS`, `federalTax`, `medicarePremiums`), `payroll`,
`stateLiability` (→ `stateProgram` → `stateTax`), `seniorDeduction` and `medicarePremiums`.

How a case's incomes enter the model:

* wages, 401(k) deferrals, HSA contributions and pensions (per person) and Social Security (household total) are
  the year's `YearInput` fields of the same name; ages give `n65` and Medicare enrolment (computed by the caller
  exactly as `py/leantax/compile_case.py` does);
* IRA distributions (per person) and the Roth conversion (Jack's) are the plan's `wiraJack`, `wiraJill`, `conv`;
  the start-of-year IRA balances are set to cover them exactly;
* qualified dividends `d` come from one taxable lot worth `d` with a dividend yield of 1 and no sale (`div = d`);
* the state program reads the Medicare premiums at the lookback MAGI `irmaaMagi` (this year's AGI when absent);
* long-term gains `g` are the year's `shockGain` (`ltcg = g`).

The law (`fed`, `med`, `stateYear`) is compiled from `inputs/law` by the same Python functions that build the
model's case files, for the case's year and ages.
-/
namespace LeanTax.Fidelity
open Lean LeanTax

/-- One tax unit-year to evaluate. -/
structure YearCase where
  id          : String
  state       : Juris
  year        : Nat
  fed         : FedYear
  med         : MedYear
  /-- the law of `state` for this year and these ages -/
  stateYear   : StateYear
  wagesJack   : Rat
  wagesJill   : Rat
  k401Jack    : Rat
  k401Jill    : Rat
  hsaCJack    : Rat
  hsaCJill    : Rat
  pensionJack : Rat
  pensionJill : Rat
  ss          : Rat
  /-- Jack's share of the household's Social Security benefits -/
  ssShareJack : Rat
  wiraJack    : Rat
  wiraJill    : Rat
  conv        : Rat
  qualifiedDividends : Rat
  longTermGains      : Rat
  n65          : Nat
  medicareJack : Bool
  medicareJill : Bool
  /-- MAGI for the Medicare premium (IRMAA) lookup; `none` = this year's AGI. -/
  irmaaMagi    : Option Rat
  deriving FromJson

def YearCase.yearInput (c : YearCase) (st : StateYear) : YearInput :=
  { year := c.year, fed := c.fed, med := c.med
    states := (List.replicate Juris.all.length (default : StateYear)).set c.state.idx st
    wagesJack := c.wagesJack, wagesJill := c.wagesJill, k401Jack := c.k401Jack, k401Jill := c.k401Jill
    hsaCJack := c.hsaCJack, hsaCJill := c.hsaCJill, pensionJack := c.pensionJack, pensionJill := c.pensionJill
    ss := c.ss, ssNoWages := c.ss, mortgage := 0, mortgageInterest := 0, ssShareJack := c.ssShareJack, spending := 0, moveCost := 0, wagesTied := false
    shockProceeds := 0, shockGain := c.longTermGains
    n65 := c.n65, medicareJack := c.medicareJack, medicareJill := c.medicareJill
    gJack := 0, gJill := 0, gJoint := 0, divYield := 1, convCap := c.conv }

/-- A one-year case whose Medicare premiums look back to `magiLag`. -/
def YearCase.caseInput (c : YearCase) (st : StateYear) (magiLag : Rat) : CaseInput :=
  { name := c.id, years := [c.yearInput st]
    lots0 := [{ value := c.qualifiedDividends, basis := c.qualifiedDividends, owner := 2 }]
    iraJack := c.wiraJack + c.conv, iraJill := c.wiraJill, rothJack := 0, rothJill := 0
    hsaJack := 0, hsaJill := 0, heirs := 0, home := c.state, maxMoves := 0
    magiPrior2 := magiLag, magiPrior1 := 0 }

def YearCase.plan (c : YearCase) : Plan :=
  { years := [{ state := c.state, conv := c.conv, wiraJack := c.wiraJack, wiraJill := c.wiraJill
                wrothJack := 0, wrothJill := 0, whsaJack := 0, whsaJill := 0, spending := 0
                stateTaxPaid := 0, sell := [0] }] }

/-- Value of the objective node of a program. -/
def objVal (p : Program) (xs : List Rat) : Rat := getV (p.evalAll xs) p.obj

def labelled (p : Program) (vals : List Rat) (name : String) : Except String Rat :=
  match p.labels.find? (·.1 == name) with
  | some (_, k) => pure (getV vals k)
  | none => throw s!"no node labelled {name}"

/-- Every number of one case, as exact rationals. -/
def evalCase (c : YearCase) : Except String Json := do
  let st := c.stateYear
  let P := c.plan
  let enrolled : Nat := (if c.medicareJack then 1 else 0) + (if c.medicareJill then 1 else 0)
  -- pass 1: the year as the model computes it (income and federal numbers do not depend on the look-back MAGI)
  let inp := c.caseInput st 0
  let (prog, _) := program inp P
  let vals := prog.evalAll P.amounts
  let pre := s!"{c.year}."
  let get := fun n => labelled prog vals (pre ++ n)
  let agi ← get "agi"
  let tss ← get "taxable_ss"
  let ti ← get "fed_taxable_income"
  let fit ← get "fed_income_tax"
  let niit ← get "niit"
  let div ← get "dividends"
  let ltcg ← get "ltcg"
  if div != c.qualifiedDividends || ltcg != c.longTermGains then
    throw s!"{c.id}: income mapping failed (dividends {div}, ltcg {ltcg})"
  let y ← match inp.years with
    | [y] => pure y
    | _ => throw "expected one year"
  -- Medicare premiums (a state input) look back to `magi`, so the state program reads the second pass
  let magi := c.irmaaMagi.getD agi
  let (prog2, hs2) := program (c.caseInput st magi) P
  let vals2 := prog2.evalAll P.amounts
  let h2 ← match hs2 with
    | [h] => pure h
    | _ => throw "expected one year of handles"
  let xs := h2.inputs.map (getV vals2)
  -- state: the model's liability, and the same with the state's payroll tax on wages switched off
  -- (`stateTax` adds that tax last, so the difference is exactly the wage tax)
  let stateTotal := stateLiability y c.state xs
  let stateNoWage := stateLiability (c.yearInput { st with wageTaxRate := 0 }) c.state xs
  -- diagnostics for explaining mismatches: the same `stateTax`, with its later stages switched off
  let only := fun (f : StateYear → StateYear) =>
    stateLiability (c.yearInput (f { st with wageTaxRate := 0 })) c.state xs
  let quiet := fun (s : StateYear) =>
    { s with recaptures := [], credits := 0, creditPhaseThr := none, ltcgSurtax := none, sepLtcgExempt := none,
             sepLtcgBrackets := [] }
  let stBase := only fun s => { quiet s with brackets := [(0, 1)], deduction := 0, stdAmt := 0, stdPhaseThr := none,
                                             itemizeFica := false, premFloorRate := none }
  let stTI := only fun s => { quiet s with brackets := [(0, 1)] }
  let stBracket := only quiet
  let stRecap := only (fun s => { s with credits := 0, creditPhaseThr := none, ltcgSurtax := none,
                                         sepLtcgExempt := none, sepLtcgBrackets := [] }) - stBracket
  let stSep := only fun s => { s with hasIncomeTax := false }
  -- payroll: the model's `payroll`, and the same without the Additional Medicare Tax
  let pay := payroll y.fed c.wagesJack c.wagesJill
  let payNoAddl := payroll { y.fed with addlMedRate := 0 } c.wagesJack c.wagesJill
  let senior := objVal (B.build do let m ← B.var; seniorDeduction y.fed y.n65 m) [agi]
  -- Medicare premiums at a given MAGI: per enrolled person, and for this household through the year program
  let premPerPerson := objVal (B.build do let m ← B.var; medicarePremiums y.med 1 m) [magi]
  let premHousehold ← labelled prog2 vals2 (pre ++ "medicare")
  return Json.mkObj [
    ("id", c.id), ("state", toJson c.state), ("year", c.year),
    ("agi", toJson agi), ("taxable_social_security", toJson tss), ("taxable_income", toJson ti),
    ("federal_income_tax", toJson fit), ("niit", toJson niit),
    ("payroll_tax_employee", toJson payNoAddl), ("additional_medicare_tax", toJson (pay - payNoAddl)),
    ("state_income_tax", toJson stateNoWage), ("state_wage_tax", toJson (stateTotal - stateNoWage)),
    ("state_tax_model_total", toJson stateTotal),
    ("state_base_floored", toJson stBase), ("state_taxable_income", toJson stTI),
    ("state_bracket_tax", toJson stBracket), ("state_recapture", toJson stRecap), ("state_sep_ltcg_tax", toJson stSep),
    ("senior_deduction", toJson senior),
    ("irmaa_magi", toJson magi), ("medicare_premium_per_person", toJson premPerPerson),
    ("medicare_enrolled", toJson enrolled), ("medicare_premiums_household", toJson premHousehold)]

/-- `lean-tax year <cases.jsonl>`: one JSON result per input line, in order. Exit code 1 if any line failed. -/
def yearCmd (path : String) : IO UInt32 := do
  let mut bad := 0
  for line in (← IO.FS.lines path) do
    if line.all Char.isWhitespace then continue
    let r : Except String Json := do
      let j ← Json.parse line
      let c ← fromJson? (α := YearCase) j
      evalCase c
    match r with
    | .ok j => IO.println j.compress
    | .error e =>
      bad := bad + 1
      IO.eprintln s!"error: {e}"
      IO.println (Json.mkObj [("error", e)]).compress
  return if bad == 0 then 0 else 1

end LeanTax.Fidelity
