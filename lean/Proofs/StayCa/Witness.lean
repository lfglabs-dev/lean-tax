import Proofs.StayCa.Data
-- sha256 fd19d4934412176d50abf2e1452ef4443b8da23301e7ebb10fe705e1de2602e8  ../../../scenarios/stay_ca/baselines/greedy_rule.json
-- sha256 8dd38c74c72a9d6d357430b7025d73f520ee3bb5f09764af56c1c3ccd9282ded  ../../../scenarios/stay_ca/baselines/greedy_myopic.json
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.StayCa

/-- Witness 0: `greedy_rule.json`, legal and strictly worse than `W`. -/
noncomputable def witness0 : Plan := plan% "../../../scenarios/stay_ca/baselines/greedy_rule.json"
theorem witness0_suboptimal : legal inp witness0 = true ∧ terminalWealth inp witness0 < W := by decide +kernel

/-- Witness 1: `greedy_myopic.json`, legal and strictly worse than `W`. -/
noncomputable def witness1 : Plan := plan% "../../../scenarios/stay_ca/baselines/greedy_myopic.json"
theorem witness1_suboptimal : legal inp witness1 = true ∧ terminalWealth inp witness1 < W := by decide +kernel

end Proofs.StayCa
