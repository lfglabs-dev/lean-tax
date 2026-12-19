import Proofs.Free1Move.Data
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.Free1Move

/-- Witness 0: `greedy_rule.json`, legal and strictly worse than `W`. -/
noncomputable def witness0 : Plan := plan% "../../../scenarios/free_1_move/baselines/greedy_rule.json"
theorem witness0_suboptimal : legal inp witness0 = true ∧ terminalWealth inp witness0 < W := by decide +kernel

/-- Witness 1: `greedy_myopic.json`, legal and strictly worse than `W`. -/
noncomputable def witness1 : Plan := plan% "../../../scenarios/free_1_move/baselines/greedy_myopic.json"
theorem witness1_suboptimal : legal inp witness1 = true ∧ terminalWealth inp witness1 < W := by decide +kernel

end Proofs.Free1Move
