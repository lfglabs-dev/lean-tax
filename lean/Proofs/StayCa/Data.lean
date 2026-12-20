import LeanTax
-- sha256 a0657a3288c6a08fc00cca902bb612fd38136b1df61a0d3a427f934d34413192  ../../../scenarios/stay_ca/case.json
-- sha256 83760a46a57358c292832afd78ac3f489fc0b265afd3d6cce45739af3108af3c  ../../../scenarios/stay_ca/certificate.json
-- sha256 fb3fc8bf90c4a116f2c32120dbe49dfd3172c5b245c48dce834b55561bdd150a  ../../../scenarios/stay_ca/plan.json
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
