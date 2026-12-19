# Verify the proofs yourself

Everything here runs from a clean checkout. Certificates are stored gzipped in `scenarios/*/certificate.json.gz`
(about 42 MB in total, 150 MB unpacked).

## Requirements

- Lean 4.36.0 via [elan](https://github.com/leanprover/elan) (`lean/lean-toolchain` pins it). The toolchain also
  ships `leanchecker`, `leanexport` and `nanoda_bin`, which the replay uses.
- Linux, 16 cores and 32 GB of memory are comfortable. One Lean part needs about 3 GB, and each scenario has 12 parts,
  so the scripts build 6 at a time: plan for about 20 GB free. With less, lower the batch size in
  `scripts/prove_one.sh` and `audit/proof_integrity.sh`. The `nanoda` replays need up to about 5 GB each, run 4 at once
  by default (`NANODA_JOBS`), and take hours.
- `bc` and `gzip` (used by the scripts).
- Python 3.11+ (standard library only) for `audit/check_inputs.py`; the fidelity audit also uses it.

[`scripts/setup_ubuntu.sh`](../scripts/setup_ubuntu.sh) installs everything we used on Ubuntu 24.04, including the
solvers and the oracles, which you only need to rerun the search or the oracle comparison.

## One scenario

```bash
make unpack
make verify-one NAME=StayCa      # StayCa | Free1Move | HighGainShock | MultiMoveCol
```

It ends with `'Proofs.StayCa.optimal' depends on axioms: [propext, Classical.choice, Quot.sound]`. Every file is
compiled with `--trust=0` because `lean/lakefile.toml` sets `moreLeanArgs`.

## Everything

```bash
make verify      # rewrites evidence/proof/ with the new run
```

[`audit/proof_integrity.sh`](../audit/proof_integrity.sh) does, in order:

1. builds the model, then each scenario's proof (a clean build; times are written to `evidence/proof/build.log`);
2. checks `lean/Statement.lean` and [`audit/Witnesses.lean`](../audit/Witnesses.lean) with `--trust=0` and prints their axioms;
3. scans the sources for escape hatches (`sorry`, `native_decide`, `implemented_by`, `extern`, `unsafe`, new `axiom`);
4. replays every module with `leanchecker` and every optimality theorem with `nanoda`, an independent kernel;
5. writes `evidence/proof/summary.txt` (`PROOF INTEGRITY: PASS` or `FAIL`) and `inputs.sha256`, the hashes of every
   file it read.

Environment switches: `NAMES="StayCa Free1Move"` limits the scenarios, `NANODA=0` skips the independent replay (the
summary then says FAIL, on purpose), `NANODA_JOBS` and `CHECK_JOBS` set the parallelism.

## What we measured

16 vCPU / 32 GB virtual machine, Lean 4.36.0, from a clean checkout (no Lean build products existed). The model was
built by the fidelity step just before the proofs, so its build time is not in the table. These are the times in
[`evidence/proof/`](../evidence/proof/) (`build.log`, `leanchecker.txt`, `nanoda.txt`, `summary.txt`):

| Step | Time |
|---|---|
| Kernel check, `stay_ca` / `free_1_move` / `high_gain_shock` / `multi_move_col` | 542 s / 869 s / 613 s / 1,972 s |
| `leanchecker` over all 85 modules | 5,206 s |
| `nanoda` on the four theorems (run in parallel with `leanchecker`) | 1,922 s / 3,351 s / 2,902 s / 9,599 s |
| Whole `make verify` | about 3.8 hours: the build, then the longest replay (`multi_move_col` in `nanoda`, 18,187 declarations) |

Times vary with the machine and its load.

`lean/Statement.lean` imports all four proofs, so it is checked only after they are built; there is no cheaper way to
check it.

## Checking the inputs and the model

```bash
make model
make check-inputs     # recompiles scenarios/*/scenario.json from inputs/ and compares with case.json, plans and baselines
make fidelity         # model vs Tax-Calculator and PolicyEngine-US on 5,668 cases, about a minute (plus two mutant builds)
```

To look at what a theorem is about, in a Lean file that imports `Proofs.StayCa.Main`:

```lean
#print Proofs.StayCa.inp
#eval legal Proofs.StayCa.inp Proofs.StayCa.P
#eval terminalWealth Proofs.StayCa.inp Proofs.StayCa.P
```
