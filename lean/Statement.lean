import Proofs.StayCa.Main
import Proofs.Free1Move.Main
import Proofs.HighGainShock.Main
import Proofs.MultiMoveCol.Main
open LeanTax

/-- `P` is legal for `inp`, ends with exactly `W` dollars, and no legal plan ends with more. -/
def IsOptimal (inp : CaseInput) (P : Plan) (W : Rat) : Prop :=
  (legal inp P = true ∧ terminalWealth inp P = W) ∧ ∀ Q, legal inp Q = true → terminalWealth inp Q ≤ W
theorem IsOptimal.of_eq {i P W V} (h : W = V) (o : IsOptimal i P W) : IsOptimal i P V := h ▸ o

theorem stay_ca : IsOptimal Proofs.StayCa.inp Proofs.StayCa.P (14031264942601624766104208679 / 15650000000000000000000) :=
  .of_eq (by decide +kernel) Proofs.StayCa.optimal
theorem free_1_move : IsOptimal Proofs.Free1Move.inp Proofs.Free1Move.P (48324904750829195702793822139 / 49940500000000000000000) :=
  .of_eq (by decide +kernel) Proofs.Free1Move.optimal
theorem high_gain_shock : IsOptimal Proofs.HighGainShock.inp Proofs.HighGainShock.P (122841010358120348287424406532859020894476765291 / 81755401788730377111700000000000000000000) :=
  .of_eq (by decide +kernel) Proofs.HighGainShock.optimal
theorem multi_move_col : IsOptimal Proofs.MultiMoveCol.inp Proofs.MultiMoveCol.P (7164609894646208150042294789044601616371677 / 6958812500000000000000000000000000000) :=
  .of_eq (by decide +kernel) Proofs.MultiMoveCol.optimal

#print axioms stay_ca
#print axioms free_1_move
#print axioms high_gain_shock
#print axioms multi_move_col
