import LeanTax
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.MultiMoveCol

noncomputable def inp : CaseInput := case_input% "../../../scenarios/multi_move_col/case.json"
noncomputable def tb : Tables :=
  { house := house_table% "../../../scenarios/multi_move_col/case.json",
    states := state_table% "../../../scenarios/multi_move_col/case.json" "../../../scenarios/multi_move_col/certificate.json" }
noncomputable def W : Rat := cert_W% "../../../scenarios/multi_move_col/certificate.json"
noncomputable def P : Plan := plan% "../../../scenarios/multi_move_col/plan.json"

cert_data% Proofs.MultiMoveCol.C "../../../scenarios/multi_move_col/certificate.json"

end Proofs.MultiMoveCol
