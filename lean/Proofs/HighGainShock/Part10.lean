import Proofs.HighGainShock.Data
open LeanTax Cert
set_option maxRecDepth 1000000
set_option maxHeartbeats 0

cert_check% Proofs.HighGainShock.C Proofs.HighGainShock.inp Proofs.HighGainShock.tb Proofs.HighGainShock.W 10 12
