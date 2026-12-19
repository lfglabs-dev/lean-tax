import Proofs.MultiMoveCol.Data
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.MultiMoveCol
theorem attained : legal inp P = true ∧ terminalWealth inp P = W := by decide +kernel
end Proofs.MultiMoveCol
