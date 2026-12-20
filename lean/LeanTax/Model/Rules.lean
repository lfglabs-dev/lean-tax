import LeanTax.Input
import LeanTax.Dsl.Builder
/-!
# Tax rules

Each function below follows a section of `docs/RULES.md`. Parameters come from `CaseInput`; plan-dependent values
are `Aff` expressions inside the program builder `B`.
-/
namespace LeanTax
open B

/-- RULES §4: taxable Social Security (IRC §86), MFJ.
`min(0.85·SS, 0.85·max(0, PI − base2) + min(0.5·SS, 0.5·min(max(0, PI − base1), base2 − base1)))`. -/
def taxableSS (f : FedYear) (ss : Rat) (other : Aff) : B Aff := do
  if ss == 0 then return .const 0
  let pi := other + Aff.const (ss / 2)
  let e1 ← relu pi f.ssBase1
  let e1c ← minC e1 (f.ssBase2 - f.ssBase1)
  let t1 ← minC ((1 / 2 : Rat) * e1c) (ss / 2)
  let e2 ← relu pi f.ssBase2
  minC (t1 + (17 / 20 : Rat) * e2) (17 / 20 * ss)

/-- RULES §4: OBBBA senior deduction, `Σ_{65+} max(0, amount − rate·max(0, MAGI − start))`. -/
def seniorDeduction (f : FedYear) (n65 : Nat) (magi : Aff) : B Aff := do
  if f.seniorAmt == 0 || n65 == 0 then return .const 0
  let r ← relu magi f.seniorStart
  let m ← minC (f.seniorRate * r) f.seniorAmt
  return (n65 : Rat) * (Aff.const f.seniorAmt - m)

/-- RULES §4: federal income tax and NIIT. The income tax is the smaller of the regular tax on all taxable income
and the tax with the preferential rates (ordinary brackets on the ordinary part + the stacked capital-gains
schedule), IRC §1(h)(1) and the Qualified Dividends and Capital Gain Tax Worksheet.
`q` = qualified dividends + long-term gains. Returns `(income tax, NIIT)`. -/
def federalTax (f : FedYear) (n65 : Nat) (agi q : Aff) : B (Aff × Aff) := do
  let senior ← seniorDeduction f n65 agi
  let ded := Aff.const (f.std + f.add65 * n65) + senior
  let ti ← label "fed_taxable_income" (← relu (agi - ded) 0)
  let pref ← B.min ti q
  let ord := ti - pref
  let ordTax ← schedule f.brackets ord
  let cgAll ← schedule f.cg ti
  let cgOrd ← schedule f.cg ord
  let pref := ordTax + cgAll - cgOrd
  let regular ← schedule f.brackets ti
  let over ← pos (pref - regular)
  let incomeTax ← label "fed_income_tax" (pref - over)
  let excess ← relu agi f.niitThr
  let niitBase ← B.min q excess
  let niit ← label "niit" (f.niitRate * niitBase)
  return (incomeTax, niit)

/-- RULES §4: employee payroll taxes (constant once wages are known). -/
def payroll (f : FedYear) (wJ wL : Rat) : Rat :=
  f.ssRate * Min.min wJ f.ssWageBase + f.ssRate * Min.min wL f.ssWageBase + f.medRate * (wJ + wL)
    + f.addlMedRate * Max.max 0 (wJ + wL - f.addlMedThr)

/-- RULES §7: the same employee payroll taxes as `payroll`, for wages that are program values (Alabama itemizes them). -/
def payrollAff (f : FedYear) (wJ wL : Aff) : B Aff := do
  let cJ ← minC wJ f.ssWageBase
  let cL ← minC wL f.ssWageBase
  let addl ← relu (wJ + wL) f.addlMedThr
  return (f.ssRate * cJ) + (f.ssRate * cL) + (f.medRate * (wJ + wL)) + (f.addlMedRate * addl)

/-- RULES §5: Medicare Part B + D premiums for `enrolled` people, tier set by MAGI two years earlier. -/
def medicarePremiums (m : MedYear) (enrolled : Nat) (magiLag : Aff) : B Aff := do
  if enrolled == 0 then return .const 0
  let k : Rat := 12 * (enrolled : Rat)
  let mut acc : Aff := .const (k * (m.partB.getD 0 0 + m.partD.getD 0 0))
  let mut i := 0
  for (θ, inclusive) in m.thresholds do
    let inc := (m.partB.getD (i + 1) 0 - m.partB.getD i 0) + (m.partD.getD (i + 1) 0 - m.partD.getD i 0)
    let st ← step magiLag θ (!inclusive)
    acc := acc + (k * inc) * st
    i := i + 1
  return acc

/-- Inputs of the state computation for one year. -/
structure StateArgs where
  agi : Aff
  tss : Aff
  conv : Aff
  wiraJ : Aff
  wiraL : Aff
  ltcg : Aff
  fedIncomeTax : Aff
  k401 : Aff
  div : Aff
  wagesJ : Aff
  wagesL : Aff
  /-- Medicare premiums this year, and the part not paid from HSAs -/
  prem : Aff
  premOop : Aff
  pensionJ : Rat
  pensionL : Rat
  hsaCJ : Rat
  hsaCL : Rat
  /-- share of the year's 401(k) deferrals that are Jack's (the deferrals are zero or the full amounts) -/
  k401ShareJ : Rat
  /-- Jack's share of the household's Social Security benefits -/
  ssShareJ : Rat
  /-- federal payroll-tax parameters and itemizable mortgage interest (Alabama) -/
  fed : FedYear
  mortgageInterest : Rat

/-- `x` if `agi ≤ limit`, else `0` (an income cliff). -/
def keepIfAgiAtMost (agi : Aff) (limit : Rat) (x : Aff) : B Aff := do
  let lost ← gate agi limit true x
  return x - lost

/-- `max 0 (amount − rate · max 0 (agi − thr))` for a constant amount: a linear phase-out. -/
def phaseOut (agi : Aff) (amount : Rat) (thr : Option Rat) (rate : Rat) : B Aff := do
  match thr with
  | none => return .const amount
  | some th =>
    let over ← relu agi th
    let red ← minC (rate * over) amount
    return Aff.const amount - red

/-- One retirement exclusion for one person (or for the couple when `jointCap`): income not yet excluded, capped,
then reduced by AGI tiers. With `total = some t` (New Jersey, `tiersOnTotal`) a tier that keeps the share `q` of the
exclusion allows `min(income, q · t)` where `t` is the income of both spouses, instead of `q` times the capped
amount; the tiers are then nested gates: `kept = v₀ − Σₖ [agi > θₖ] (vₖ₋₁ − vₖ)`. -/
def exclusionPart (agi inc used : Aff) (cap : Option Aff) (tiers : List (Rat × Rat))
    (total : Option Aff := none) : B Aff := do
  let avail ← pos (inc - used)
  let capped ← match cap with
    | none => pure avail
    | some c => B.min avail c
  let mut kept := capped
  match total with
  | none =>
    for (thr, share) in tiers do
      let lost ← gate agi thr true (share * capped)
      kept := kept - lost
  | some tot =>
    let tot' ← pos (tot - used)
    let mut prev := capped
    let mut keep : Rat := 1
    for (thr, share) in tiers do
      keep := keep - share
      let v ← if keep ≤ 0 then pure (Aff.const 0) else B.min avail (keep * tot')
      let lost ← gate agi thr true (prev - v)
      kept := kept - lost
      prev := v
  return kept

/-- RULES §7: one state's income tax for one year (never negative), plus any separate capital-gains tax,
capital-gains surtax and state payroll tax on wages. -/
def stateTax (st : StateYear) (a : StateArgs) : B Aff := do
  let sep ← match st.sepLtcgExempt with
    | none => pure (Aff.const 0)
    | some ex => do
      let z ← relu a.ltcg ex
      schedule st.sepLtcgBrackets z
  let wageTax ← if st.wageTaxRate == 0 then pure (Aff.const 0) else do
    let mut acc : Aff := .const 0
    for w in [a.wagesJ, a.wagesL] do
      let capped ← match st.wageTaxCap with
        | none => pure w
        | some c => minC w c
      acc := acc + st.wageTaxRate * capped
    pure acc
  if !st.hasIncomeTax then return sep + wageTax
  let ssSub ← match st.ssMode with
    | 0 => pure a.tss
    | 1 => pure (Aff.const 0)
    | 2 => keepIfAgiAtMost a.agi st.ssLimit a.tss
    | _ => do
      let over ← relu a.agi st.ssLimit
      let red ← B.min (st.ssRate * over) a.tss
      pure (a.tss - red)
  let halfInvest : Aff := (1 / 2 : Rat) * (a.div + a.ltcg)
  let tssJ : Aff := a.ssShareJ * a.tss
  let tssL : Aff := a.tss - tssJ
  let mut excl : Aff := .const 0
  let mut usedJ : Aff := .const 0
  let mut usedL : Aff := .const 0
  -- `capLessSS`: cumulative cap and its value net of the person's taxable Social Security, per person
  let mut cumJ : Rat := 0
  let mut cumL : Rat := 0
  let mut netJ : Aff := .const 0
  let mut netL : Aff := .const 0
  for e in st.excls do
    let mut cap : Option Aff := none
    let mut capJ : Option Aff := none
    let mut capL : Option Aff := none
    match e.cap with
    | none => pure ()
    | some c =>
      if e.capLessSS then
        if e.eligJack then
          cumJ := cumJ + c
          let now ← pos (Aff.const cumJ - tssJ)
          capJ := some (now - netJ)
          netJ := now
        if e.eligJill then
          cumL := cumL + c
          let now ← pos (Aff.const cumL - tssL)
          capL := some (now - netL)
          netL := now
      else
        cap := some (← phaseOut a.agi c e.capRedThr e.capRedRate)
        capJ := cap
        capL := cap
    let incOf (pension : Rat) (ira : Aff) (conv : Aff) : Aff :=
      Aff.const (if e.pension then pension else 0) + (if e.ira then ira else .const 0)
        + (if e.conv then conv else .const 0) + (if e.invest then halfInvest else .const 0)
    let incJ := if e.eligJack then incOf a.pensionJ a.wiraJ a.conv else .const 0
    let incL := if e.eligJill then incOf a.pensionL a.wiraL (.const 0) else .const 0
    if e.jointCap then
      let total := if e.tiersOnTotal then
          some (incOf a.pensionJ a.wiraJ a.conv + incOf a.pensionL a.wiraL (.const 0)) else none
      let k ← exclusionPart a.agi (incJ + incL) (usedJ + usedL) cap e.tiers total
      excl := excl + k
    else
      if e.eligJack then
        let k ← exclusionPart a.agi incJ usedJ capJ e.tiers
        excl := excl + k
        usedJ := usedJ + k
      if e.eligJill then
        let k ← exclusionPart a.agi incL usedL capL e.tiers
        excl := excl + k
        usedL := usedL + k
  let fedDed ← if st.fedDedRate == 0 then pure (Aff.const 0) else
    match st.fedDedCap with
    | none => pure (st.fedDedRate * a.fedIncomeTax)
    | some c => minC (st.fedDedRate * a.fedIncomeTax) c
  let mut base := a.agi + (if st.addback401k then a.k401 else .const 0)
    + Aff.const (if st.addbackHsa then a.hsaCJ + a.hsaCL else 0)
    - ssSub - excl - st.ltcgExcl * a.ltcg - fedDed
    - (if st.premDed == 0 then Aff.const 0 else st.premDed * a.premOop)
  -- New Jersey: medical expenses (the premiums) above a share of income
  match st.premFloorRate with
  | none => pure ()
  | some r =>
    let med ← pos (a.prem - r * base)
    base := base - med
  -- Alabama: itemized deductions (employee FICA, mortgage interest) when they exceed the standard deduction
  let itemExtra ← if !st.itemizeFica then pure (Aff.const 0) else do
    let fica ← payrollAff a.fed a.wagesJ a.wagesL
    relu (fica + Aff.const a.mortgageInterest) st.stdAmt
  let stdKept ← phaseOut (if st.stdPhaseOnStateIncome then base else a.agi) st.stdAmt st.stdPhaseThr st.stdPhaseRate
  let ded := Aff.const (st.deduction - st.stdAmt) + stdKept + itemExtra
  let ti ← relu (base - ded) 0
  let gross ← if !st.splitBrackets then schedule st.brackets ti else do
    -- the spouses are taxed separately on the same return, deductions divided freely: `a` is the split of the
    -- taxable income closest to half with `a ≤ incJ`, `ti − a ≤ incL`, `0 ≤ a ≤ ti`
    let k401J : Aff := a.k401ShareJ * a.k401
    let k401L : Aff := a.k401 - k401J
    let ssKept := a.tss - ssSub
    let invest : Aff := (1 / 2 : Rat) * (a.div + a.ltcg - st.ltcgExcl * a.ltcg)
    let earnJ := a.wagesJ - (if st.addback401k then Aff.const 0 else k401J)
      - Aff.const (if st.addbackHsa then 0 else a.hsaCJ)
    let earnL := a.wagesL - (if st.addback401k then Aff.const 0 else k401L)
      - Aff.const (if st.addbackHsa then 0 else a.hsaCL)
    let incJ ← pos (earnJ + Aff.const a.pensionJ + a.wiraJ + a.conv - usedJ + invest + a.ssShareJ * ssKept)
    let incL ← pos (earnL + Aff.const a.pensionL + a.wiraL - usedL + invest + (ssKept - a.ssShareJ * ssKept))
    let hi ← B.min incJ ti
    let lo ← pos (ti - incL)
    let up ← relu ((1 / 2 : Rat) * ti - lo) 0
    let x ← B.min (lo + up) hi
    let t1 ← schedule st.brackets x
    let t2 ← schedule st.brackets (ti - x)
    pure (t1 + t2)
  let mut recap : Aff := .const 0
  -- New York: the phase-ins test state AGI (income before the standard deduction) and, after the first entry,
  -- state taxable income
  let stateAgi ← if st.recapOnStateAgi then pos base else pure a.agi
  let mut firstEntry := true
  for (thr, rate, cap) in st.recaptures do
    let over ← relu stateAgi thr
    let r ← minC (rate * over) cap
    let r' ← if st.recapTiTest && !firstEntry then gate ti thr true r else pure r
    firstEntry := false
    recap := recap + r'
  let credits ← phaseOut a.agi st.credits st.creditPhaseThr st.creditPhaseRate
  let net ← relu (gross + recap - credits) 0
  let surtax ← match st.ltcgSurtax with
    | none => pure (Aff.const 0)
    | some (thr, rate) => do
      let g ← gate a.agi thr true a.ltcg
      pure (rate * g)
  return net + sep + surtax + wageTax

end LeanTax
