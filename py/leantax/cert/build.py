"""Build the optimality certificate for one search result, choosing the builder and its settings from the case.

    python3 py/leantax/cert/build.py <case.export.json> <best_plan.json> -o <cert.cut.json> [--plan-out <plan.json>]

Selection (nothing here depends on a scenario's name):
* max_moves = 0 (no move allowed):       cutcert.py;
* moves allowed, no wage tied to home:   multicert.py --mode leave-home, 4 subtrees at a time;
* moves allowed, some wage tied to home: multicert.py --mode bc with the "tied" profile below: 6 rounds per node,
  branching as soon as the bound is within $1,000 of W* on the optimal path, a 25 s limit on each cut-separation LP,
  and many subtrees at a time.
Worker counts follow the number of cores.

Every profile setting is an environment variable the builder reads (CUT_WORKERS, BC_PROCS, CUT_DEADLINE,
CUT_LP_TIME_LIMIT), so you can override it; the defaults here are only filled in when unset. Scheduling and solver
time limits can change the resulting tree, not its correctness: the Lean kernel checks whatever is built.

multicert.py saves finished parts in <cert>.ckpt/: if a build stops, the same command resumes it. It can also find a
plan slightly better than the search's (the search rounds at bracket edges, the certificate does not). That plan then
replaces <best_plan.json> and the build goes on with it. Last, shrink.py drops unused lemmas and shortens the
multipliers (3 to 4 times smaller).
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

CORES = os.cpu_count() or 1
ONE = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}
STAY_ENV = {"CUT_WORKERS": str(max(1, CORES * 3 // 4)), **ONE}
LEAVE_ENV = {"BC_PROCS": "4", "CUT_WORKERS": str(max(1, CORES * 3 // 4)), **ONE}
TIED_ENV = {"BC_PROCS": str(max(2, CORES - 2)), "CUT_WORKERS": "2", "CUT_DEADLINE": "45", "CUT_LP_TIME_LIMIT": "25", **ONE}
TIED_ARGS = ["--mode", "bc", "--rounds", "6", "--branch-within", "1000"]


def command(export: dict, case_path: str, plan_path: str, out: str):
    """(argv, extra environment) for this case."""
    if export["max_moves"] == 0:
        return [sys.executable, "-u", str(HERE / "cutcert.py"), case_path, plan_path, "-o", out], STAY_ENV
    script = [sys.executable, "-u", str(HERE / "multicert.py"), case_path, plan_path, "-o", out,
              "--checkpoint", out + ".ckpt"]
    if any(y["wages_tied"] for y in export["years"]):
        return script + TIED_ARGS, TIED_ENV
    return script + ["--mode", "leave-home"], LEAVE_ENV


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export")
    ap.add_argument("plan")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--plan-out", help="also write the plan inside the certificate here")
    a = ap.parse_args()
    export = json.loads(Path(a.export).read_text())
    argv, extra = command(export, a.export, a.plan, a.out)
    env = dict(os.environ, PYTHONHASHSEED="0")
    for k, v in extra.items():
        env.setdefault(k, v)
    print("+", " ".join(argv[2:]), {k: env[k] for k in extra}, flush=True)
    better = Path(a.out + ".better.json")
    better.unlink(missing_ok=True)
    for _ in range(10):
        p = subprocess.Popen(argv, env=env, start_new_session=True)
        rc = p.wait()
        if rc == 0:
            break
        try:
            os.killpg(p.pid, signal.SIGKILL)     # subtree processes it had forked
        except ProcessLookupError:
            pass
        if not better.exists():
            sys.exit(f"the certificate builder failed (exit {rc})")
        print("restarting with the better plan", flush=True)
        os.replace(better, a.plan)
    else:
        sys.exit("still finding better plans after 10 restarts")
    subprocess.run([sys.executable, str(HERE / "shrink.py"), a.export, a.out], check=True)
    if a.plan_out:
        Path(a.plan_out).write_text(json.dumps(json.loads(Path(a.out).read_text())["plan"]))


if __name__ == "__main__":
    main()
