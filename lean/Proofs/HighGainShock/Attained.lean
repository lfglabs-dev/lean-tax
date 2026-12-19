import Proofs.HighGainShock.Data
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.HighGainShock
theorem attained : legal inp P = true ∧ terminalWealth inp P = W := by decide +kernel
end Proofs.HighGainShock
