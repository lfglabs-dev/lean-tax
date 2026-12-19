import Proofs.MultiMoveCol.Data
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

cert_check% Proofs.MultiMoveCol.C Proofs.MultiMoveCol.inp Proofs.MultiMoveCol.tb Proofs.MultiMoveCol.W "../../../scenarios/multi_move_col/certificate.json" 11 12
