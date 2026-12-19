import LeanTax
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.Free1Move

noncomputable def inp : CaseInput := case_input% "../../../scenarios/free_1_move/case.json"
noncomputable def tb : Tables :=
  { house := house_table% "../../../scenarios/free_1_move/case.json",
    states := state_table% "../../../scenarios/free_1_move/case.json" "../../../scenarios/free_1_move/certificate.json" }
noncomputable def W : Rat := cert_W% "../../../scenarios/free_1_move/certificate.json"
noncomputable def P : Plan := plan% "../../../scenarios/free_1_move/plan.json"

cert_data% Proofs.Free1Move.C "../../../scenarios/free_1_move/certificate.json"

end Proofs.Free1Move
