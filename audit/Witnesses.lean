import Proofs.StayCa.Witness
import Proofs.Free1Move.Witness
import Proofs.HighGainShock.Witness
import Proofs.MultiMoveCol.Witness
/-! Suboptimal legal witnesses: each is a legal plan whose terminal wealth is strictly below the proved optimum W
   (greedy_rule and greedy_myopic baselines, per scenario). -/
#check @Proofs.StayCa.witness0_suboptimal
#print axioms Proofs.StayCa.witness0_suboptimal
#check @Proofs.StayCa.witness1_suboptimal
#print axioms Proofs.StayCa.witness1_suboptimal
#check @Proofs.Free1Move.witness0_suboptimal
#print axioms Proofs.Free1Move.witness0_suboptimal
#check @Proofs.Free1Move.witness1_suboptimal
#print axioms Proofs.Free1Move.witness1_suboptimal
#check @Proofs.HighGainShock.witness0_suboptimal
#print axioms Proofs.HighGainShock.witness0_suboptimal
#check @Proofs.HighGainShock.witness1_suboptimal
#print axioms Proofs.HighGainShock.witness1_suboptimal
#check @Proofs.MultiMoveCol.witness0_suboptimal
#print axioms Proofs.MultiMoveCol.witness0_suboptimal
#check @Proofs.MultiMoveCol.witness1_suboptimal
#print axioms Proofs.MultiMoveCol.witness1_suboptimal
