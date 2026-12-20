import Lean
import LeanTax.Juris
/-!
# Case input

Everything the model needs for one scenario, already expanded per year by `py/leantax/compile_case.py` from the
editable files in `inputs/`. Amounts are exact rationals. The Lean model never hard-codes a dollar amount.
-/
namespace LeanTax
open Lean

/-- Rationals travel through JSON as strings `"n"` or `"n/d"` (never as floats). -/
def parseRat (s : String) : Except String Rat := do
  match s.splitOn "/" with
  | [n] => match n.toInt? with
    | some i => pure (i : Rat)
    | none => throw s!"bad rational {s}"
  | [n, d] => match n.toInt?, d.toNat? with
    | some i, some k => if k == 0 then throw s!"zero denominator {s}" else pure ((i : Rat) / (k : Rat))
    | _, _ => throw s!"bad rational {s}"
  | _ => throw s!"bad rational {s}"

instance : FromJson Rat where
  fromJson? j := match j with
    | .str s => parseRat s
    | .num n => if n.exponent == 0 then pure (n.mantissa : Rat)
                else throw s!"number {n} must be written as a string to stay exact"
    | _ => throw "expected a rational"

instance : ToJson Rat where
  toJson q := .str (if q.den == 1 then toString q.num else s!"{q.num}/{q.den}")

instance : FromJson Juris where
  fromJson? j := do
    let s ← j.getStr?
    match Juris.ofCode? s with
    | some x => pure x
    | none => throw s!"unknown jurisdiction {s}"

instance : ToJson Juris where
  toJson x := .str x.code

/-- Federal parameters for one tax year (MFJ). -/
structure FedYear where
  brackets    : List (Rat × Rat)   -- (lower bound of ordinary taxable income, marginal rate)
  std         : Rat
  add65       : Rat                -- additional standard deduction per person 65+
  seniorAmt   : Rat                -- OBBBA senior deduction per person 65+ (0 when expired)
  seniorStart : Rat
  seniorRate  : Rat
  cg          : List (Rat × Rat)   -- capital-gains schedule on taxable income
  niitRate    : Rat
  niitThr     : Rat
  ssBase1     : Rat
  ssBase2     : Rat
  ssRate      : Rat
  ssWageBase  : Rat
  medRate     : Rat
  addlMedRate : Rat
  addlMedThr  : Rat
  deriving Repr, Inhabited, FromJson, ToJson

/-- Medicare premium table for one year (MFJ thresholds, monthly amounts per person). -/
structure MedYear where
  thresholds : List (Rat × Bool)   -- (threshold, inclusive?)
  partB      : List Rat            -- monthly Part B premium by tier (tiers = thresholds + 1)
  partD      : List Rat            -- monthly Part D IRMAA by tier
  deriving Repr, Inhabited, FromJson, ToJson

/-- A state retirement-income exclusion, already resolved for one year and this household. -/
structure Excl where
  pension  : Bool
  ira      : Bool
  conv     : Bool
  invest   : Bool               -- the person's half of dividends and long-term gains
  eligJack : Bool
  eligJill : Bool
  cap      : Option Rat         -- per person, or for the couple when `jointCap`
  jointCap : Bool
  capRedThr  : Option Rat       -- cap reduced by `capRedRate` per dollar of AGI above this
  capRedRate : Rat
  tiers    : List (Rat × Rat)   -- (AGI above which, share of the exclusion lost), cumulative cliffs
  /-- Social Security reduces the per-person cap: the cap of a person is the (cumulative) cap less that person's
  taxable Social Security, floored at 0 (Colorado, RULES §7). -/
  capLessSS : Bool
  /-- In a tier with kept share `q`, the exclusion is `min(eligible income, q · income of both spouses)` instead of
  `q · min(eligible income, cap)` (New Jersey line 28a, RULES §7). Joint-cap entries only. -/
  tiersOnTotal : Bool
  deriving Repr, Inhabited, FromJson, ToJson

/-- One jurisdiction's tax parameters for one year, resolved for this household. -/
structure StateYear where
  code         : String
  hasIncomeTax : Bool
  addback401k  : Bool
  addbackHsa   : Bool
  ssMode       : Nat            -- 0 exempt, 1 taxable as federal, 2 exempt if AGI ≤ ssLimit,
                                -- 3 exemption reduced by ssRate per dollar of AGI above ssLimit
  ssLimit      : Rat
  ssRate       : Rat
  excls        : List Excl      -- applied per person in order; each sees only income not yet excluded
  ltcgExcl     : Rat
  fedDedRate   : Rat
  fedDedCap    : Option Rat
  deduction    : Rat            -- standard deduction + all exemptions for this household this year
  stdAmt       : Rat            -- the standard-deduction part of `deduction` (subject to `stdPhase…`)
  stdPhaseThr  : Option Rat
  stdPhaseRate : Rat
  brackets     : List (Rat × Rat)
  recaptures   : List (Rat × Rat × Rat)  -- (AGI threshold, rate, cap): adds min(cap, rate·max(0, AGI − thr))
  credits      : Rat            -- total nonrefundable credits this year
  creditPhaseThr  : Option Rat
  creditPhaseRate : Rat
  ltcgSurtax   : Option (Rat × Rat)      -- (AGI threshold, rate): rate × gains when AGI > threshold
  sepLtcgExempt   : Option Rat  -- WA-style separate capital-gains tax
  sepLtcgBrackets : List (Rat × Rat)
  wageTaxRate  : Rat            -- state payroll tax on wages (e.g. disability / paid leave), per person
  wageTaxCap   : Option Rat
  col          : Rat            -- spending multiplier when living here (1 when COL is off)
  itemizeFica  : Bool           -- AL: itemize employee FICA (+ mortgage interest) when larger than `stdAmt`
  splitBrackets : Bool          -- DC, MS: the spouses are taxed separately on the same return (RULES §7)
  premDed      : Rat            -- share of the Medicare premiums not paid from HSAs that is subtracted from income
  premFloorRate : Option Rat    -- NJ: medical expenses (the premiums) above this share of income are deducted
  recapOnStateAgi : Bool        -- NY: the recapture phase-ins are keyed on state AGI instead of federal AGI
  recapTiTest  : Bool           -- NY: recapture entries after the first apply only above their threshold in taxable income
  stdPhaseOnStateIncome : Bool  -- WI: the standard-deduction phase-out is keyed on state income instead of federal AGI
  deriving Repr, Inhabited, FromJson, ToJson

structure YearInput where
  year        : Nat
  fed         : FedYear
  med         : MedYear
  states      : List StateYear   -- 51 entries, in `Juris.all` order
  wagesJack   : Rat
  wagesJill   : Rat
  k401Jack    : Rat
  k401Jill    : Rat
  hsaCJack    : Rat
  hsaCJill    : Rat
  pensionJack : Rat
  pensionJill : Rat
  ss          : Rat              -- household Social Security benefits received this year
  ssNoWages   : Rat              -- benefits when location-tied wages are lost
  mortgage    : Rat
  mortgageInterest : Rat         -- interest of this year's mortgage payments that the state may itemize (0 if none)
  ssShareJack : Rat              -- Jack's share of the year's household benefits (0 when there are none)
  spending    : Rat              -- spending floor this year, before the COL multiplier
  moveCost    : Rat
  wagesTied   : Bool             -- wages (and 401k deferrals) only if living in the home state
  shockProceeds : Rat
  shockGain   : Rat
  n65         : Nat
  medicareJack : Bool
  medicareJill : Bool
  gJack       : Rat              -- total return of Jack's accounts this year
  gJill       : Rat
  gJoint      : Rat
  divYield    : Rat
  convCap     : Rat
  deriving Repr, Inhabited, FromJson, ToJson

structure Lot where
  value : Rat
  basis : Rat
  owner : Nat                    -- 0 Jack, 1 Jill, 2 joint
  deriving Repr, Inhabited, FromJson, ToJson

structure CaseInput where
  name       : String
  years      : List YearInput
  lots0      : List Lot
  iraJack    : Rat
  iraJill    : Rat
  rothJack   : Rat
  rothJill   : Rat
  hsaJack    : Rat
  hsaJill    : Rat
  heirs      : Rat
  home       : Juris
  maxMoves   : Nat
  magiPrior2 : Rat               -- MAGI two years before the first plan year
  magiPrior1 : Rat
  deriving Repr, Inhabited, FromJson, ToJson

end LeanTax
