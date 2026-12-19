import Proofs.StayCa.Data
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.StayCa
theorem attained : legal inp P = true ∧ terminalWealth inp P = W := by decide +kernel
end Proofs.StayCa
