/-!
# Jurisdictions

The 50 states and the District of Columbia, in the order used by every per-state table in `CaseInput`.
-/
namespace LeanTax

inductive Juris where
  | AL | AK | AZ | AR | CA | CO | CT | DE | DC | FL | GA | HI | ID | IL | IN | IA | KS
  | KY | LA | ME | MD | MA | MI | MN | MS | MO | MT | NE | NV | NH | NJ | NM | NY | NC
  | ND | OH | OK | OR | PA | RI | SC | SD | TN | TX | UT | VT | VA | WA | WV | WI | WY
  deriving DecidableEq, Repr, Inhabited

namespace Juris

/-- All 51 jurisdictions, in table order. -/
def all : List Juris :=
  [AL, AK, AZ, AR, CA, CO, CT, DE, DC, FL, GA, HI, ID, IL, IN, IA, KS,
   KY, LA, ME, MD, MA, MI, MN, MS, MO, MT, NE, NV, NH, NJ, NM, NY, NC,
   ND, OH, OK, OR, PA, RI, SC, SD, TN, TX, UT, VT, VA, WA, WV, WI, WY]

def code : Juris → String
  | AL => "AL" | AK => "AK" | AZ => "AZ" | AR => "AR" | CA => "CA" | CO => "CO" | CT => "CT"
  | DE => "DE" | DC => "DC" | FL => "FL" | GA => "GA" | HI => "HI" | ID => "ID" | IL => "IL"
  | IN => "IN" | IA => "IA" | KS => "KS" | KY => "KY" | LA => "LA" | ME => "ME" | MD => "MD"
  | MA => "MA" | MI => "MI" | MN => "MN" | MS => "MS" | MO => "MO" | MT => "MT" | NE => "NE"
  | NV => "NV" | NH => "NH" | NJ => "NJ" | NM => "NM" | NY => "NY" | NC => "NC" | ND => "ND"
  | OH => "OH" | OK => "OK" | OR => "OR" | PA => "PA" | RI => "RI" | SC => "SC" | SD => "SD"
  | TN => "TN" | TX => "TX" | UT => "UT" | VT => "VT" | VA => "VA" | WA => "WA" | WV => "WV"
  | WI => "WI" | WY => "WY"

/-- Position in `all` (and in every per-state table). -/
def idx (j : Juris) : Nat := (all.findIdx? (· == j)).getD 0

def ofCode? (s : String) : Option Juris := all.find? (·.code == s)

end Juris
end LeanTax
