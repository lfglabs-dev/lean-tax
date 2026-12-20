# Verify the proofs yourself

Everything here runs from a clean checkout. Certificates are stored gzipped in `scenarios/*/certificate.json.gz`.
`make unpack` expands them next to the gzip files, which Lean reads.

## Requirements

- Lean 4.36.0 via [elan](https://github.com/leanprover/elan). `lean/lean-toolchain` pins it. The toolchain also ships
  `leanchecker`, which the replay uses.
- Linux. 8 cores and 16 GB of memory are enough for one scenario. 16 cores and 32 GB are comfortable for all four.
- `bc` and `gzip`.
- Python 3.11+ with the standard library only, for `audit/check_inputs.py` and the fidelity audit.

Memory sets the batch size. One Lean part needs 2 to 5 GB (one part of `MultiMoveCol` needs 11 GB), and each scenario
has 12 parts. The scripts build `LEAN_JOBS` parts at a time (by default one per 5 GB of memory, up to 6, so 3 on a 16 GB
machine). `MultiMoveCol` also fits on 8 cores and 16 GB: it took 2.8 hours there, with a 14 GB peak.

[`scripts/setup_ubuntu.sh`](../scripts/setup_ubuntu.sh) installs everything we used on Ubuntu 24.04. The solvers and the
oracles in it are only for [rerunning the search](REPRODUCING.md) and the oracle comparison.

## One scenario

```bash
make unpack
make verify-one NAME=StayCa      # StayCa | Free1Move | HighGainShock | MultiMoveCol
LEAN_JOBS=2 make verify-one NAME=StayCa   # if memory is short
```

Near the end it prints `'Proofs.StayCa.optimal' depends on axioms: [propext, Classical.choice, Quot.sound]`. Every file is
compiled with `--trust=0` because `lean/lakefile.toml` sets `moreLeanArgs`.

## Everything

```bash
make verify      # rewrites evidence/proof/ with the new run
```

[`audit/proof_integrity.sh`](../audit/proof_integrity.sh) does, in order:

1. builds the model, then each scenario's proof (a clean build; times go to `evidence/proof/build.log`);
2. checks `lean/Statement.lean` and [`audit/Witnesses.lean`](../audit/Witnesses.lean) with `--trust=0` and prints their axioms;
3. scans the sources for escape hatches (`sorry`, `native_decide`, `implemented_by`, `extern`, `unsafe`, new `axiom`);
4. replays every module with `leanchecker`, Lean's own re-checker, in fresh processes;
5. writes `evidence/proof/summary.txt` (`PROOF INTEGRITY: PASS` or `FAIL`) and `inputs.sha256`, the hashes of every
   file it read.

Environment switches: `NAMES="StayCa Free1Move"` limits the scenarios. `LEAN_JOBS` and `CHECK_JOBS` set
the parallelism.

## What we measured

From a clean checkout, with Lean 4.36.0 and no Lean build products. The fidelity step built the model just before the
proofs, so its build time is not in the table. These are the times in [`evidence/proof/`](../evidence/proof/)
(`build.log`, `leanchecker.txt`, `summary.txt`). They vary with the machine and its load.

<!-- gen:verify-times -->
| Step | Time |
|---|---:|
| Kernel check of `Proofs.StayCa` (clean `lake build`) | 404 s |
| Kernel check of `Proofs.Free1Move` (clean `lake build`) | 936 s |
| Kernel check of `Proofs.HighGainShock` (clean `lake build`) | 1,014 s |
| Kernel check of `Proofs.MultiMoveCol` (clean `lake build`) | 4,311 s |
| `leanchecker` over 85 modules | 11,344 s |
| Whole `make verify` (build, then `leanchecker`) | 5.0 h |
<!-- /gen -->

`lean/Statement.lean` imports all four proofs, so it is checked only after they are built. There is no cheaper way.

## Checking the inputs and the model

```bash
make model
make check-inputs     # recompiles scenarios/*/scenario.json from inputs/ and compares with case.json, plans and baselines
make fidelity         # model vs Tax-Calculator and PolicyEngine-US, about a minute plus two mutant builds
```

To look at what a theorem is about, after `make verify-one NAME=StayCa`, save this as `look.lean` and run
`cd lean && lake env lean ../look.lean`:

```lean
import Proofs.StayCa.Main
open LeanTax
#print Proofs.StayCa.inp
example : legal Proofs.StayCa.inp Proofs.StayCa.P = true := by decide +kernel
```

`#eval` does not work on these constants: they are plain data with no compiled code. To see a plan's numbers, use
`lean-tax eval` (README, "Use it").
