import Proofs.MultiMoveCol.Tb
import Proofs.MultiMoveCol.Attained
import Proofs.MultiMoveCol.Part0
import Proofs.MultiMoveCol.Part1
import Proofs.MultiMoveCol.Part2
import Proofs.MultiMoveCol.Part3
import Proofs.MultiMoveCol.Part4
import Proofs.MultiMoveCol.Part5
import Proofs.MultiMoveCol.Part6
import Proofs.MultiMoveCol.Part7
import Proofs.MultiMoveCol.Part8
import Proofs.MultiMoveCol.Part9
import Proofs.MultiMoveCol.Part10
import Proofs.MultiMoveCol.Part11
import Proofs.MultiMoveCol.Witness
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

namespace Proofs.MultiMoveCol

cert_assemble% Proofs.MultiMoveCol.C Proofs.MultiMoveCol.inp Proofs.MultiMoveCol.tb Proofs.MultiMoveCol.W "../../../scenarios/multi_move_col/certificate.json" Proofs.MultiMoveCol.tree_ok

/-- `P` is legal and reaches `W`, and no legal plan does better. -/
theorem optimal : (legal inp P = true ∧ terminalWealth inp P = W) ∧
    ∀ Q, legal inp Q = true → terminalWealth inp Q ≤ W :=
  ⟨attained, optimal_of_check inp tb W C.tree tb_ok tree_ok⟩

end Proofs.MultiMoveCol

#print axioms Proofs.MultiMoveCol.optimal
