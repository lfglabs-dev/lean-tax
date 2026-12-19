# Reproducing the search and the certificates

You do not need this to verify the proofs ([VERIFY.md](VERIFY.md)). It is for regenerating `scenarios/` from
`inputs/`, for example after changing the household or the law.

The search and the certificate builder are heavy. We ran them on [Boat](https://boat.dev) virtual machines (16 vCPU,
32 GB) and used SoPlex 8.0.2 in exact mode for the certificate duals.
[`scripts/setup_ubuntu.sh`](../scripts/setup_ubuntu.sh) installs the pinned toolchain, solvers and oracles on a fresh Ubuntu
24.04 machine. The Python pins are in [`py/requirements.txt`](../py/requirements.txt).

## Pipeline

```text
inputs/ + scenarios/<sc>/scenario.json
   │  py/leantax/compile_case.py            .work/search/<sc>/case.json   (compact exact case)
   │  lean-tax export                       .work/search/<sc>/case.export.json
   ▼
py/leantax/search/run_all.sh                MILP (HiGHS, SCIP cross-check, SoPlex polish), greedy baselines
   │                                        -> .work/search/<sc>/{best_plan,greedy_*,eval,summary}.json
   ▼
py/leantax/cert/{cutcert,multicert}.py      certificate -> .work/certs/<sc>.cut.json, <sc>.plan.json
   │   (see reproducing-certificates.md for the multi_move_col builder settings)
   ▼
py/leantax/publish.py                       scenarios/<sc>/{case,plan,certificate,baselines,search,result}
                                            and lean/Proofs/<Name>/*.lean
```

`py/leantax/search/run_all.sh --local` runs the solver step on your machine (`PY`, `SOPLEX` and `THREADS`
select the interpreter, the SoPlex binary and the thread count; `setup_ubuntu.sh` puts the interpreter in
`~/venvs/search/bin/python`); without `--local` it uses the Boat VM in `SEARCH_VM`.
`python3 py/leantax/tool.py optimize <scenario.json> --wait` runs the whole pipeline, including the Lean check, on the
VM in `LEANTAX_VM` and caches the result by the hash of the compiled case. `BOATRUN` names the Boat CLI (default `boat`).

After any change, `python3 -I audit/check_inputs.py` and `make verify` tell you whether the new files hold together.
