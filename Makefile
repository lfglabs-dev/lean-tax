# Verification entry points. Heavy steps: see docs/VERIFY.md for memory and time.
#   make unpack | model | verify-one NAME=StayCa | verify | fidelity | check-inputs | audit
#   make solve SC=free_1_move | docs | check-docs
SHELL := /bin/bash

unpack:
	bash scripts/unpack_certificates.sh

model:
	cd lean && lake build LeanTax lean-tax

# One scenario (StayCa, Free1Move, HighGainShock or MultiMoveCol), compiled with --trust=0.
verify-one: unpack
	bash scripts/prove_one.sh $(NAME)

# Everything: the four proofs, Statement.lean, witnesses, source scan, then a second pass with leanchecker.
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

# Search, certificate and publish for scenarios in scenarios/ (docs/REPRODUCING.md), all on this machine.
solve: model
	bash scripts/solve.sh $(SC)

# Fill the generated tables in README.md and docs/ from scenarios/, evidence/ and the sources.
docs:
	python3 scripts/gen_docs.py

check-docs:
	python3 scripts/gen_docs.py --check
	python3 scripts/check_links.py

.PHONY: unpack model verify-one verify fidelity check-inputs audit solve docs check-docs
