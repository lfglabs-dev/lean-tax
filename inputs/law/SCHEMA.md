# State law file format (`inputs/law/<year>/states/<XX>.json`)

One file per jurisdiction (50 states + DC), tax year 2026, married filing jointly, both spouses residents all year.
The model (`docs/RULES.md` §7) reads only the fields below. Anything a state does that these fields cannot express
goes in `unmodeled` with a short description and a rough dollar size for a retired couple with $100k–$300k income.

Numbers: dollar amounts as JSON numbers (whole dollars or cents), **rates as decimal strings** (`"0.093"`), so they
stay exact. Every non-trivial value needs a source in `sources` (primary source preferred: the state's 2026 form,
instructions, tax rate schedule or statute; Tax Foundation's 2026 table only as a cross-check).

```jsonc
{
  "code": "XX",
  "name": "Example (placeholder numbers)",
  "year": 2026,
  "has_income_tax": true,              // false for AK, FL, NV, NH, SD, TN, TX, WY; WA = false + separate_ltcg_tax

  "spouses_taxed_separately": false,   // true (DC, MS): the spouses are taxed on the same return each on the full
                                       //   rate schedule, deductions divided freely. The model splits taxable income
                                       //   as evenly as each spouse's own state income allows (no joint-cap exclusions)
  "brackets_doubled_for_combined_return": false,  // true (MO): every bracket bound doubled = 2 x schedule(TI / 2)
  "income_base": {
    "start": "federal_agi",            // only option in v1 (PA etc.: express their base through the fields below)
    "addback_401k_deferrals": false,   // true if the state taxes elective 401(k) deferrals (PA)
    "addback_hsa_contributions": false, // true if the state does not allow the HSA deduction (CA, NJ)
    "social_security": "exempt",       // "exempt" | "taxable_as_federal" | {"exempt_if_agi_at_most": 100000}
                                       // | {"exempt_phaseout": {"agi_threshold": 100000, "reduction_per_dollar": "0.1"}}
                                       //   (exempt amount = max(0, taxable SS − rate × (AGI − threshold)))
    "retirement_exclusions": [         // [] if none; applied per person, in order; each entry only sees the
      {                                // person's income NOT already excluded by that person's earlier entries
        "applies_to": ["pension", "ira_distributions", "roth_conversions"],  // also "investment_income" =
                                       //   the person's half of qualified dividends + long-term gains
        "min_age": 65,                 // person's age at year end must be >= this (59.5 allowed)
        "cap_per_person": 20000,       // null = unlimited
        "joint_cap": false,            // true: cap_per_person is one cap for the couple combined (e.g. MI)
        "cap_phaseout": null,          // or {"agi_threshold": 75000, "reduction_per_dollar": "1"}: cap shrinks
        "agi_limit": null,             // null, or the exclusion is lost entirely when AGI exceeds this (cliff)
        "agi_tiers": [],               // or [[100000, "0.5"], [125000, "0.25"], ...]: share of the exclusion lost
                                       //   once AGI exceeds each threshold (cumulative stepped phase-out)
        "agi_tiers_on_total_income": false, // true (NJ, needs joint_cap): in a tier that keeps the share q, the exclusion
                                       //   is min(income of the eligible spouses, q x income of both spouses), not q x
                                       //   min(income, cap)
        "cap_less_social_security": false,  // true (CO): the cap is reduced by the person's taxable Social Security
                                       //   (floored at 0); several entries of one person share one cumulative cap. Needs a
                                       //   constant cap_per_person
        "note": "short citation-backed description"
      }
    ],
    "ltcg_exclusion_rate": "0",        // share of long-term gains excluded (AR "0.5", ND "0.4", SC "0.44", WI "0.3")
    "federal_income_tax_deduction": null,  // or {"rate": "1", "cap": null} (AL), with cap in dollars if any
    "itemize_fica": false,             // true (AL): deduct employee FICA (+ the year's itemizable mortgage interest,
                                       //   0 unless compile_case says the loan qualifies) when above the standard deduction
    "medicare_premium_deduction": "0", // share of the Medicare premiums not paid from HSAs that is subtracted (WI, ID "1",
                                       //   MO "0.85")
    "medical_expense_floor_rate": null // or "0.02" (NJ): medical expenses (the premiums, incl. HSA-paid) above this share of
                                       //   income after exclusions are deducted
  },

  "deductions": {
    "standard_deduction_mfj": 12000,   // number, or "federal" (federal standard deduction incl. 65+ add-on)
    "personal_exemption_per_person": 0,
    "senior_exemption_per_person": 0,  // extra exemption per person 65+
    "senior_age": 65,
    "standard_deduction_phaseout": null  // or {"agi_threshold": 29040, "reduction_per_dollar": "0.19778"} (standard
                                         // deduction only, not exemptions; floored at 0); add "tested_on": "state_income"
                                         // (WI) to test state income (after exclusions) instead of federal AGI
  },

  "brackets_mfj": [[0, "0.01"], [20000, "0.02"]],   // [lower bound of state taxable income, marginal rate]

  "credits": {                          // nonrefundable, subtracted from tax, tax floored at 0
    "personal_credit_per_person": 0,
    "senior_credit_per_person": 0,
    "senior_age": 65,
    "phaseout": null                    // or {"agi_threshold": 0, "reduction_per_dollar": "0"} on total credits
  },

  "recapture": [],                      // added to tax before credits: min(cap, rate × max(0, AGI − threshold))
                                        // e.g. NY supplemental tax: [{"agi_threshold": 107650, "rate": "0.00666",
                                        // "cap": 333}, ...]
  "recapture_on_state_agi": false,      // true (NY): AGI here is state AGI = income before the standard deduction, floored at 0
  "recapture_taxable_income_test": false, // true (NY): entries after the first apply only when state taxable income exceeds
                                        // the entry's threshold (strict)
  "ltcg_surtax": null,                  // or {"agi_threshold": 350000, "rate": "0.02"}: rate × long-term gains
                                        // when AGI exceeds the threshold (MD)
  "separate_ltcg_tax": null,            // WA: {"exemption": 0, "brackets": [[0,"0.07"],[1000000,"0.099"]]}
  "wage_payroll_tax": null,             // state payroll tax on each person's wages (disability / paid leave / LTC):
                                        // {"rate": "0.013", "wage_cap_per_person": null}

  "indexing": {"brackets": true, "deductions": true, "credits": true},   // indexed for inflation after 2026?

  "by_year": {},                        // scheduled law changes: {"2027": {<top-level keys, replacing the base values
                                        //   from that year on; dicts are merged one level deep>}}. Indexing of a
                                        //   replaced section restarts from the year it was set. Only enacted law.

  "sources": [{"what": "2026 rate schedule", "url": "https://...", "accessed": "2026-12-17"}],
  "unmodeled": ["short description — rough $ impact"]
}
```

Rules of thumb for this household (MFJ, ages 60–68, wages ≤ $185k in 2026–28, then IRA withdrawals / Roth
conversions, a small pension from 2031, Social Security from 2028, qualified dividends and long-term gains):

- Retirement exclusions: say exactly which income types qualify. Roth conversions are IRA distributions for most
  states, but some exclude or tax them differently — check and cite.
- If the state uses federal taxable income as its start (CO, ID, ND, SC, OR…), express it as `federal_agi` with
  `standard_deduction_mfj: "federal"` and note any add-backs.
- Do not consult PolicyEngine or Owl source code or data files. They are the independent judges for this data.
