import Proofs.StayCa.Data
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

cert_check% Proofs.StayCa.C Proofs.StayCa.inp Proofs.StayCa.tb Proofs.StayCa.W "../../../scenarios/stay_ca/certificate.json" 10 12
