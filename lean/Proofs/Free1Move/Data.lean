import LeanTax
-- sha256 a730c12111cc504d21d1ca82819413bf2d2363b266cbe36329a3f4b7bec17dc9  ../../../scenarios/free_1_move/case.json
-- sha256 8cfc7042c37ea616f09915107f41e583ec30232dabae0f0ef84814fdfcc0db8a  ../../../scenarios/free_1_move/certificate.json
-- sha256 b0bc924091cf559ff0b8bb5510371c6774047eb8524e34903f6cde92f1ec16fd  ../../../scenarios/free_1_move/plan.json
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
