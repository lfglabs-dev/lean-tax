import Proofs.HighGainShock.Tb
import Proofs.HighGainShock.Attained
import Proofs.HighGainShock.Part0
import Proofs.HighGainShock.Part1
import Proofs.HighGainShock.Part2
import Proofs.HighGainShock.Part3
import Proofs.HighGainShock.Part4
import Proofs.HighGainShock.Part5
import Proofs.HighGainShock.Part6
import Proofs.HighGainShock.Part7
import Proofs.HighGainShock.Part8
import Proofs.HighGainShock.Part9
import Proofs.HighGainShock.Part10
import Proofs.HighGainShock.Part11
import Proofs.HighGainShock.Witness
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.HighGainShock

cert_assemble% Proofs.HighGainShock.C Proofs.HighGainShock.inp Proofs.HighGainShock.tb Proofs.HighGainShock.W "../../../scenarios/high_gain_shock/certificate.json" Proofs.HighGainShock.tree_ok

/-- `P` is legal and reaches `W`, and no legal plan does better. -/
theorem optimal : (legal inp P = true ∧ terminalWealth inp P = W) ∧
    ∀ Q, legal inp Q = true → terminalWealth inp Q ≤ W :=
  ⟨attained, optimal_of_check inp tb W C.tree tb_ok tree_ok⟩

end Proofs.HighGainShock

#print axioms Proofs.HighGainShock.optimal
