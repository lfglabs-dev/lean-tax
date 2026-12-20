import Proofs.MultiMoveCol.Data
-- sha256 7a7cd258d0704f498da0f8b21cc936a7441284cac554b97542371210f60dce71  ../../../scenarios/multi_move_col/baselines/greedy_rule.json
-- sha256 b147707e164cee08f3a705ad6664f3c64d0549d76c27336101f91612cc24fd8c  ../../../scenarios/multi_move_col/baselines/greedy_myopic.json
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.MultiMoveCol

/-- Witness 0: `greedy_rule.json`, legal and strictly worse than `W`. -/
noncomputable def witness0 : Plan := plan% "../../../scenarios/multi_move_col/baselines/greedy_rule.json"
theorem witness0_suboptimal : legal inp witness0 = true ∧ terminalWealth inp witness0 < W := by decide +kernel

/-- Witness 1: `greedy_myopic.json`, legal and strictly worse than `W`. -/
noncomputable def witness1 : Plan := plan% "../../../scenarios/multi_move_col/baselines/greedy_myopic.json"
theorem witness1_suboptimal : legal inp witness1 = true ∧ terminalWealth inp witness1 < W := by decide +kernel

end Proofs.MultiMoveCol
