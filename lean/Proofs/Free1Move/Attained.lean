import Proofs.Free1Move.Data
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.Free1Move
theorem attained : legal inp P = true ∧ terminalWealth inp P = W := by decide +kernel
end Proofs.Free1Move
