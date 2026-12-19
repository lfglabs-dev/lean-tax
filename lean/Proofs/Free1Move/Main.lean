import Proofs.Free1Move.Tb
import Proofs.Free1Move.Attained
import Proofs.Free1Move.Part0
import Proofs.Free1Move.Part1
import Proofs.Free1Move.Part2
import Proofs.Free1Move.Part3
import Proofs.Free1Move.Part4
import Proofs.Free1Move.Part5
import Proofs.Free1Move.Part6
import Proofs.Free1Move.Part7
import Proofs.Free1Move.Part8
import Proofs.Free1Move.Part9
import Proofs.Free1Move.Part10
import Proofs.Free1Move.Part11
import Proofs.Free1Move.Witness
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.Free1Move

cert_assemble% Proofs.Free1Move.C Proofs.Free1Move.inp Proofs.Free1Move.tb Proofs.Free1Move.W "../../../scenarios/free_1_move/certificate.json" Proofs.Free1Move.tree_ok

/-- `P` is legal and reaches `W`, and no legal plan does better. -/
theorem optimal : (legal inp P = true ∧ terminalWealth inp P = W) ∧
    ∀ Q, legal inp Q = true → terminalWealth inp Q ≤ W :=
  ⟨attained, optimal_of_check inp tb W C.tree tb_ok tree_ok⟩

end Proofs.Free1Move

#print axioms Proofs.Free1Move.optimal
