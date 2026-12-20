import LeanTax
-- sha256 977041ae90ee38c10efb9941690ff0b21037add3bb33d1b3cb193ef37c1ed10c  ../../../scenarios/high_gain_shock/case.json
-- sha256 f2d20b17591d549c69e0c15dc19f6b793c4405e6346e33b081fd5d5f940157b2  ../../../scenarios/high_gain_shock/certificate.json
-- sha256 6142d469ebe260c7ed89c831eaf4d8410dceeab1f698b9667cbb708ac91cb7f5  ../../../scenarios/high_gain_shock/plan.json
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
