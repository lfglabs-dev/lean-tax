import Proofs.Free1Move.Data
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

cert_check% Proofs.Free1Move.C Proofs.Free1Move.inp Proofs.Free1Move.tb Proofs.Free1Move.W "../../../scenarios/free_1_move/certificate.json" 11 12
