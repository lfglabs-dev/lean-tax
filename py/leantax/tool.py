"""lean-tax tool: evaluate a plan exactly, or find the optimal plan and prove it optimal in Lean.

    python3 py/leantax/tool.py eval <scenario.json> <plan.json>
    python3 py/leantax/tool.py optimize <scenario.json> [--wait] [--vm ID]
    python3 py/leantax/tool.py status <job>

A scenario is a file like scenarios/free_1_move/scenario.json; household, assumptions and law come from inputs/.
`eval` runs locally (the compiled Lean model, `lean-tax eval`). `optimize` compiles and exports locally, then runs
the search, the certificate builder and the Lean kernel check on a Boat VM; results are cached by the hash of the
compiled case (a proof does not depend on how long ago it was made). Every answer is JSON on stdout.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEAN = ROOT / "lean/.lake/build/bin/lean-tax"
JOBS = ROOT / ".work/jobs"
BOAT = os.environ.get("BOATRUN", "boat")      # the Boat CLI; `optimize` runs the solvers on a Boat VM
VM = os.environ.get("LEANTAX_VM")      # id of a prepared VM (see docs/REPRODUCING.md)


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def compile_case(scenario: Path, out: Path):
    run([sys.executable, "-I", str(ROOT / "py/leantax/compile_case.py"), str(scenario), "-o", str(out)])


def cmd_eval(a):
    with tempfile.TemporaryDirectory() as tmp:
        case = Path(tmp) / "case.json"
        compile_case(Path(a.scenario), case)
        r = run([str(LEAN), "eval", str(case), a.plan])
    print(r.stdout.strip())


def job_of(scenario: Path):
    """Compile into a temporary file, then key the job by the compiled case (exact inputs) and the model."""
    tmp = Path(tempfile.mkdtemp())
    compile_case(scenario, tmp / "case.json")
    h = hashlib.sha256((tmp / "case.json").read_bytes())
    h.update(LEAN.read_bytes())
    job = h.hexdigest()[:12]
    d = JOBS / job
    if not d.exists():
        d.mkdir(parents=True)
        (tmp / "case.json").rename(d / "case.json")
        (d / "case.export.json").write_text(run([str(LEAN), "export", str(d / "case.json")]).stdout)
        (d / "scenario.json").write_text(scenario.read_text())
    return job, d


def remote(cmd, timeout=None):
    args = [BOAT, "exec", VM] + (["--timeout", str(timeout)] if timeout is not None else []) + ["--", "bash", "-lc", cmd]
    r = subprocess.run(args, capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return {"stdout": r.stdout, "stderr": r.stderr, "exitCode": r.returncode}


def status(job):
    d = JOBS / job
    if (d / "result.json").exists():
        return json.loads((d / "result.json").read_text())
    r = remote(f"cat ~/lean-tax/.work/jobs/{job}/status 2>/dev/null || echo unknown")
    st = r.get("stdout", "").strip() or "unknown"
    if st == "done":
        subprocess.run([BOAT, "files", "get", VM, f"/home/user/lean-tax/.work/jobs/{job}/result.json",
                        str(d / "result.json")], capture_output=True)
        for f in ("cert.json", "best_plan.json", "lean.log"):
            subprocess.run([BOAT, "files", "get", VM, f"/home/user/lean-tax/.work/jobs/{job}/{f}", str(d / f)],
                           capture_output=True)
        if (d / "result.json").exists():
            return json.loads((d / "result.json").read_text())
    return {"job": job, "status": st}


def cmd_optimize(a):
    global VM
    VM = a.vm or VM
    if not VM:
        sys.exit("optimize runs on a Boat VM: set LEANTAX_VM=<id> or pass --vm <id> (docs/REPRODUCING.md)")
    job, d = job_of(Path(a.scenario))
    res = status(job)
    if res.get("status") in ("unknown",) or res.get("status", "").startswith("failed"):
        # push the job and the code (push never deletes; ignored build caches stay warm on the VM)
        for sub in ("py", "lean"):
            subprocess.run([BOAT, "push", VM, str(ROOT / sub), "--to", f"/home/user/lean-tax/{sub}"],
                           capture_output=True, check=True)
        subprocess.run([BOAT, "push", VM, str(d), "--to", f"/home/user/lean-tax/.work/jobs/{job}"],
                       capture_output=True, check=True)
        remote(f"echo queued > ~/lean-tax/.work/jobs/{job}/status; rm -f ~/lean-tax/.work/jobs/{job}/result.json; "
               f"nohup bash ~/lean-tax/py/leantax/tool_remote.sh {job} > ~/lean-tax/.work/jobs/{job}/pipeline.log "
               f"2>&1 < /dev/null &")
        res = {"job": job, "status": "started"}
    while a.wait and res.get("status") not in ("proved", "unexpected axioms") and \
            not str(res.get("status", "")).startswith("failed"):
        time.sleep(30)
        res = status(job)
    res.setdefault("job", job)
    print(json.dumps(res, indent=1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    e = sp.add_parser("eval")
    e.add_argument("scenario")
    e.add_argument("plan")
    o = sp.add_parser("optimize")
    o.add_argument("scenario")
    o.add_argument("--wait", action="store_true")
    o.add_argument("--vm")
    s = sp.add_parser("status")
    s.add_argument("job")
    a = ap.parse_args()
    if a.cmd == "eval":
        cmd_eval(a)
    elif a.cmd == "optimize":
        cmd_optimize(a)
    else:
        print(json.dumps(status(a.job), indent=1))


if __name__ == "__main__":
    main()
