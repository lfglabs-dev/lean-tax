import LeanTax.Model.Rules
/-!
# The six-year program

`buildProgram inp working` writes the whole 2026–2031 computation except state income tax, which is a separate small program per
state and year (`stateProgram`), and the state-dependent floors on spending (RULES §2–§8). The program's
decision amounts, in order, are for each year:
`conv, wiraJack, wiraJill, wrothJack, wrothJill, whsaJack, whsaJill, spending, stateTaxPaid, sell₀, …, sell_{L+t−1}`
(`L` = initial taxable lots; one new lot is created from each year's deposit).
-/
namespace LeanTax
open B

/-- Start-of-year balances. Lot basis ratios `rho` are known constants (RULES §3). -/
structure Balances where
  iraJ  : Aff
  iraL  : Aff
  rothJ : Aff
  rothL : Aff
  hsaJ  : Aff
  hsaL  : Aff
  lots  : List Aff
  rho   : List Rat
  owner : List Nat

def YearInput.ownerReturn (y : YearInput) : Nat → Rat
  | 0 => y.gJack
  | 1 => y.gJill
  | _ => y.gJoint

def YearInput.stateOf (y : YearInput) (s : Juris) : StateYear := y.states.getD s.idx default

/-- Program nodes one year hands to the state-tax program and to the state-dependent requirements. -/
structure YearHandles where
  /-- node of the `spending` decision -/
  spend   : Nat
  /-- node of the `state_tax_paid` decision -/
  taxPaid : Nat
  /-- nodes read by the state-tax program, in `stateProgram` input order -/
  inputs  : List Nat
  deriving Repr, Inhabited, DecidableEq

/-- One plan year, for a household that does (`working`) or does not keep its wages this year.
Everything here is the same whatever the state of residence: the state enters only through the `spending` and
`state_tax_paid` decisions, whose lower bounds are checked by `legal` (RULES §6–§7).
Returns next year's balances, this year's AGI (= MAGI) and the handles. -/
def yearBlock (y : YearInput) (working : Bool) (bal : Balances) (magiLag : Aff) :
    B (Balances × Aff × YearHandles) := do
  setPrefix s!"{y.year}."
  -- decisions (RULES §2)
  let conv ← var
  let wiraJ ← var
  let wiraL ← var
  let wrothJ ← var
  let wrothL ← var
  let whsaJ ← var
  let whsaL ← var
  let spend ← var
  let taxPaid ← var
  let sells ← bal.lots.mapM fun _ => var
  -- income that is fixed once `working` is known
  let ss := if working then y.ss else y.ssNoWages
  let wJ := if working then y.wagesJack else 0
  let wL := if working then y.wagesJill else 0
  let k401J := if working then y.k401Jack else 0
  let k401L := if working then y.k401Jill else 0
  let k401 := k401J + k401L
  let hsaC := y.hsaCJack + y.hsaCJill
  let pension := y.pensionJack + y.pensionJill
  -- start-of-year withdrawals (RULES §3)
  let iraJ' := bal.iraJ - wiraJ - conv
  let iraL' := bal.iraL - wiraL
  let rothJ' := bal.rothJ - wrothJ + conv
  let rothL' := bal.rothL - wrothL
  let hsaJ' := bal.hsaJ - whsaJ
  let hsaL' := bal.hsaL - whsaL
  require iraJ'
  require iraL'
  require rothJ'
  require rothL'
  require hsaJ'
  require hsaL'
  require (Aff.const y.convCap - conv)
  let lots' := (bal.lots.zip sells).map fun (v, x) => v - x
  for l in lots' do require l
  -- dividends and gains
  let div ← label "dividends" (y.divYield * Aff.sum lots')
  let ltcg ← label "ltcg" (Aff.sum ((bal.rho.zip sells).map fun (r, x) => (1 - r) * x) + Aff.const y.shockGain)
  let iraDist := wiraJ + wiraL + conv
  let other := Aff.const (wJ + wL - k401 - hsaC + pension) + iraDist + div + ltcg
  -- federal (RULES §4)
  let tss ← label "taxable_ss" (← taxableSS y.fed ss other)
  let agi ← label "agi" (other + tss)
  let (incomeTax, niit) ← federalTax y.fed y.n65 agi (div + ltcg)
  let fica := payroll y.fed wJ wL
  -- Medicare (RULES §5)
  let enrolled := (if y.medicareJack then 1 else 0) + (if y.medicareJill then 1 else 0)
  let prem ← label "medicare" (← medicarePremiums y.med enrolled magiLag)
  require (prem - whsaJ - whsaL)
  -- IRC §223(d)(2)(C)(iv): the HSA owner must have attained age 65.
  -- This household enrolls in Medicare at 65. Withdrawals are nonnegative.
  if !y.medicareJack then require (Aff.const 0 - whsaJ)
  if !y.medicareJill then require (Aff.const 0 - whsaL)
  -- cash flow (RULES §6); state tax and spending are the plan's `state_tax_paid` and `spending`
  let cashIn := Aff.const (wJ + wL + pension + ss + y.shockProceeds)
    + wiraJ + wiraL + wrothJ + wrothL + whsaJ + whsaL + Aff.sum sells + div
  let cashOut := Aff.const (fica + y.mortgage + k401 + hsaC) + spend + taxPaid + incomeTax + niit + prem
  let dep ← label "deposit" (cashIn - cashOut)
  require dep
  -- what the state-tax program reads (RULES §7)
  let inputs ← [agi, tss, conv, wiraJ, wiraL, ltcg, incomeTax, Aff.const k401, div, Aff.const wJ,
    Aff.const wL, prem, prem - whsaJ - whsaL].mapM mat
  let h : YearHandles := { spend := ← mat spend, taxPaid := ← mat taxPaid, inputs }
  -- growth to next year (RULES §3)
  let lotG := bal.owner.map fun o => y.ownerReturn o - y.divYield
  let next : Balances :=
    { iraJ := (1 + y.gJack) * iraJ' + Aff.const k401J
      iraL := (1 + y.gJill) * iraL' + Aff.const k401L
      rothJ := (1 + y.gJack) * rothJ'
      rothL := (1 + y.gJill) * rothL'
      hsaJ := (1 + y.gJack) * hsaJ' + Aff.const y.hsaCJack
      hsaL := (1 + y.gJill) * hsaL' + Aff.const y.hsaCJill
      lots := ((lots'.zip lotG).map fun (v, g) => (1 + g) * v) ++ [dep]
      rho := ((bal.rho.zip lotG).map fun (r, g) => r / (1 + g)) ++ [1]
      owner := bal.owner ++ [2] }
  return (next, agi, h)

/-- RULES §7: the state income tax owed in state `s` for one year, as a program whose 13 inputs are
`agi, taxable_ss, conv, wira_jack, wira_jill, ltcg, federal_income_tax, k401, dividends, wages_jack, wages_jill,
prem, prem_oop` (see `YearHandles.inputs`); `prem` is the year's Medicare premiums and `prem_oop` the part not paid
from HSAs (`prem − whsa_jack − whsa_jill`, which `legal` keeps `≥ 0`). -/
def stateProgram (y : YearInput) (s : Juris) : Program := B.build do
  let agi ← var
  let tss ← var
  let conv ← var
  let wiraJ ← var
  let wiraL ← var
  let ltcg ← var
  let fedIncomeTax ← var
  let k401 ← var
  let div ← var
  let wagesJ ← var
  let wagesL ← var
  let prem ← var
  let premOop ← var
  let k401Tot := y.k401Jack + y.k401Jill
  stateTax (y.stateOf s)
    { agi, tss, conv, wiraJ, wiraL, ltcg, fedIncomeTax, k401, div, wagesJ, wagesL, prem, premOop,
      pensionJ := y.pensionJack, pensionL := y.pensionJill, hsaCJ := y.hsaCJack, hsaCL := y.hsaCJill,
      k401ShareJ := if k401Tot == 0 then 0 else y.k401Jack / k401Tot, ssShareJ := y.ssShareJack,
      fed := y.fed, mortgageInterest := y.mortgageInterest }

def initialBalances (inp : CaseInput) : Balances :=
  { iraJ := .const inp.iraJack, iraL := .const inp.iraJill
    rothJ := .const inp.rothJack, rothL := .const inp.rothJill
    hsaJ := .const inp.hsaJack, hsaL := .const inp.hsaJill
    lots := inp.lots0.map fun l => .const l.value
    rho := inp.lots0.map fun l => if l.value == 0 then 1 else l.basis / l.value
    owner := inp.lots0.map (·.owner) }

/-- MAGI two years before plan year `t`. -/
def magiLagFor (inp : CaseInput) (agis : List Aff) (t : Nat) : Aff :=
  if t == 0 then .const inp.magiPrior2
  else if t == 1 then .const inp.magiPrior1
  else agis.getD (t - 2) (.const 0)

/-- RULES §8: terminal wealth. -/
def terminal (inp : CaseInput) (b : Balances) : Aff :=
  Aff.sum b.lots + b.rothJ + b.rothL + (1 - inp.heirs) * (b.iraJ + b.iraL + b.hsaJ + b.hsaL)

/-- The program for one pattern of years with / without wages (`working`, one entry per plan year). It does not
depend on the states lived in otherwise. Returns the program and each year's handles. -/
def buildProgram (inp : CaseInput) (working : List Bool) : Program × List YearHandles :=
  let (prog, hs) := B.buildWith do
    let mut bal := initialBalances inp
    let mut agis : List Aff := []
    let mut hs : List YearHandles := []
    let mut t := 0
    for y in inp.years do
      let (bal', agi, h) ← yearBlock y (working.getD t true) bal (magiLagFor inp agis t)
      bal := bal'
      agis := agis ++ [agi]
      hs := hs ++ [h]
      t := t + 1
    setPrefix ""
    let w ← label "terminal_wealth" (terminal inp bal)
    return (w, hs)
  (prog, hs)

/-- Number of moves along a path, starting from `home`. -/
def countMoves (home : Juris) : List Juris → Nat
  | [] => 0
  | s :: rest => (if s == home then 0 else 1) + countMoves s rest

end LeanTax
