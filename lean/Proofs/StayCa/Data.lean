import LeanTax
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.StayCa

noncomputable def inp : CaseInput := case_input% "../../../scenarios/stay_ca/case.json"
noncomputable def tb : Tables :=
  { house := house_table% "../../../scenarios/stay_ca/case.json",
    states := state_table% "../../../scenarios/stay_ca/case.json" "../../../scenarios/stay_ca/certificate.json" }
noncomputable def W : Rat := cert_W% "../../../scenarios/stay_ca/certificate.json"
noncomputable def P : Plan := plan% "../../../scenarios/stay_ca/plan.json"

cert_data% Proofs.StayCa.C "../../../scenarios/stay_ca/certificate.json"

end Proofs.StayCa
