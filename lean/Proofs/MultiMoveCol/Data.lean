import LeanTax
-- sha256 11c1cdd74cebca3123aa17be947d9f5599b3f6ffd605b7f133c17cd1d4371027  ../../../scenarios/multi_move_col/case.json
-- sha256 925424a0c8dd6a80de0b64e76c737f3ab62625949eddb5e336a7c792090d0645  ../../../scenarios/multi_move_col/certificate.json
-- sha256 0164fd5659620947b239a9946ccb0a286a11e4fe0fac79d021cbc7c9c7bcf2e8  ../../../scenarios/multi_move_col/plan.json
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
