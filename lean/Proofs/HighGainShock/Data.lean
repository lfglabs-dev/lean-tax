import LeanTax
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.HighGainShock

noncomputable def inp : CaseInput := case_input% "../../../scenarios/high_gain_shock/case.json"
noncomputable def tb : Tables :=
  { house := house_table% "../../../scenarios/high_gain_shock/case.json",
    states := state_table% "../../../scenarios/high_gain_shock/case.json" "../../../scenarios/high_gain_shock/certificate.json" }
noncomputable def W : Rat := cert_W% "../../../scenarios/high_gain_shock/certificate.json"
noncomputable def P : Plan := plan% "../../../scenarios/high_gain_shock/plan.json"

cert_data% Proofs.HighGainShock.C "../../../scenarios/high_gain_shock/certificate.json"

end Proofs.HighGainShock
