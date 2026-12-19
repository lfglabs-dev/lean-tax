# Verification entry points. Heavy steps: see docs/VERIFY.md for memory and time.
#   make unpack | model | verify-one NAME=StayCa | verify | fidelity | check-inputs | audit
SHELL := /bin/bash

unpack:
	bash scripts/unpack_certificates.sh

model:
	cd lean && lake build LeanTax lean-tax

# One scenario (StayCa, Free1Move, HighGainShock or MultiMoveCol), compiled with --trust=0.
verify-one: unpack
	bash scripts/prove_one.sh $(NAME)

# Everything: the four proofs, Statement.lean, witnesses, source scan, then leanchecker and nanoda replays.
verify: unpack
	bash audit/proof_integrity.sh

fidelity:
	bash audit/fidelity.sh

check-inputs: model
	python3 -I audit/check_inputs.py

# All checks, including the hours-long proof run. `bash audit/run_audit.sh --no-proof` reuses evidence/proof/
# (run `make unpack` first: its file hashes cover the unpacked certificates).
audit: unpack
	bash audit/run_audit.sh

.PHONY: unpack model verify-one verify fidelity check-inputs audit
