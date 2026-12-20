import Proofs.HighGainShock.Data
-- sha256 cea13604e119497fbd8d3dbee1b3d5aa0157d9e403086072c215ec1c60a933fd  ../../../scenarios/high_gain_shock/baselines/greedy_rule.json
-- sha256 119692ea7fc4762c75756a765d18a4edbeefb0b1a9a22e387642419a9ac3b34b  ../../../scenarios/high_gain_shock/baselines/greedy_myopic.json
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.HighGainShock

/-- Witness 0: `greedy_rule.json`, legal and strictly worse than `W`. -/
noncomputable def witness0 : Plan := plan% "../../../scenarios/high_gain_shock/baselines/greedy_rule.json"
theorem witness0_suboptimal : legal inp witness0 = true ∧ terminalWealth inp witness0 < W := by decide +kernel

/-- Witness 1: `greedy_myopic.json`, legal and strictly worse than `W`. -/
noncomputable def witness1 : Plan := plan% "../../../scenarios/high_gain_shock/baselines/greedy_myopic.json"
theorem witness1_suboptimal : legal inp witness1 = true ∧ terminalWealth inp witness1 < W := by decide +kernel

end Proofs.HighGainShock
