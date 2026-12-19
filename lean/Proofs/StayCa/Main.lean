import Proofs.StayCa.Tb
import Proofs.StayCa.Attained
import Proofs.StayCa.Part0
import Proofs.StayCa.Part1
import Proofs.StayCa.Part2
import Proofs.StayCa.Part3
import Proofs.StayCa.Part4
import Proofs.StayCa.Part5
import Proofs.StayCa.Part6
import Proofs.StayCa.Part7
import Proofs.StayCa.Part8
import Proofs.StayCa.Part9
import Proofs.StayCa.Part10
import Proofs.StayCa.Part11
import Proofs.StayCa.Witness
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.StayCa

cert_assemble% Proofs.StayCa.C Proofs.StayCa.inp Proofs.StayCa.tb Proofs.StayCa.W "../../../scenarios/stay_ca/certificate.json" Proofs.StayCa.tree_ok

/-- `P` is legal and reaches `W`, and no legal plan does better. -/
theorem optimal : (legal inp P = true ∧ terminalWealth inp P = W) ∧
    ∀ Q, legal inp Q = true → terminalWealth inp Q ≤ W :=
  ⟨attained, optimal_of_check inp tb W C.tree tb_ok tree_ok⟩

end Proofs.StayCa

#print axioms Proofs.StayCa.optimal
