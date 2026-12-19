# Evidence

These are the outputs of the scripts in [`audit/`](../audit/), as written when we ran them. Nothing here is an
input to the proofs; each folder says which command regenerates it.

| Folder | Produced by | Shows |
|---|---|---|
| [`proof/`](proof/) | `bash audit/proof_integrity.sh` (`make verify`) | `summary.txt` has the verdict. `build.log`, `statement.txt`, `witnesses.txt` (the axioms), `scan.txt`, `leanchecker.txt`, `nanoda.txt`; `inputs.sha256` lists the hash of every file checked. |
| [`fidelity/`](fidelity/) | `bash audit/fidelity.sh` | The model against Tax-Calculator and PolicyEngine-US, cliff probes, mutant tests. `README.md` explains the files. The large per-quantity CSVs are in `data.tar.gz`. |
| [`baselines/`](baselines/) | `python3 audit/nontrivial.py` | Optimum vs greedy baselines and Owl, with search, certificate and kernel-check times. |
| [`owl/`](owl/) | `python3 audit/owl/translate.py` | Owl's plans for `free_1_move`, translated and scored by the model. Owl's raw output is in `owl_out.tar.gz`. |
| [`timing/`](timing/) | recorded by hand from the certificate builder logs | Wall time of the certificate builder per scenario. |

`bash audit/run_audit.sh` regenerates all of it and writes `evidence/summary.txt`.
