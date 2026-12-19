import Proofs.Free1Move.Data
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.Free1Move
theorem tb_ok : tb.valid inp = true := by decide +kernel
end Proofs.Free1Move
