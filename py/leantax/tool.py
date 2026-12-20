"""lean-tax tool: evaluate a plan exactly, or find the optimal plan and prove it optimal in Lean.

    python3 py/leantax/tool.py eval <scenario.json> <plan.json> [--inputs DIR]
    python3 py/leantax/tool.py optimize <scenario.json> [--inputs DIR] [--background]
    python3 py/leantax/tool.py status <job>

A scenario is a file like scenarios/free_1_move/scenario.json; household, assumptions and law come from inputs/,
or from the copy of that folder given with --inputs.
Everything runs on this machine. `eval` runs the compiled Lean model (`lean-tax eval`). `optimize` compiles and
exports the case, searches (MILP), builds the certificate and checks it with the Lean kernel (`lake build`, --trust=0),
in .work/jobs/<job>/ with the generated Lean files in lean/Proofs/Job<job>/. A job is keyed by the hash of the
compiled case and the model binary, so the same question is answered once. With --background it returns at once;
poll with `status`. Every answer is JSON on stdout. Environment: PY (Python with highspy, pyscipopt, numpy),
SOPLEX (SoPlex binary), THREADS (search threads, default 4), LEAN_JOBS (Lean parts built at once, default: what
memory allows, up to 6).
Needs the search toolchain (docs/REPRODUCING.md) and `lake build lean-tax` done.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEAN = ROOT / "lean/.lake/build/bin/lean-tax"
JOBS = ROOT / ".work/jobs"
STANDARD_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:          # the last line says what is wrong, also when it ends a Python traceback
        sys.exit("error: " + ((r.stderr or r.stdout).strip().splitlines() or [f"{cmd[0]} failed"])[-1])
    return r


def existing(p: str) -> Path:
    if not Path(p).exists():
        sys.exit(f"error: no such file: {p}")
    return Path(p)


def search_tools():
    """(python, soplex) for the search; the same defaults as scripts/env.sh."""
    py = os.environ.get("PY")
    if not py:
        venv = Path.home() / "venvs/search/bin/python"
        py = str(venv) if venv.exists() else sys.executable
    sp = os.environ.get("SOPLEX")
    if not sp:
        local = Path.home() / "opt/soplex/bin/soplex"
        sp = str(local) if local.exists() else (shutil.which("soplex") or "soplex")
    return py, sp


def compile_case(scenario: Path, inputs: Path, out: Path):
    if not LEAN.exists():
        sys.exit("error: build the model first: make model")
    run([sys.executable, "-I", str(ROOT / "py/leantax/compile_case.py"), str(scenario), "-o", str(out),
         "--inputs", str(inputs)])


def cmd_eval(a):
    with tempfile.TemporaryDirectory() as tmp:
        case = Path(tmp) / "case.json"
        compile_case(existing(a.scenario), existing(a.inputs), case)
        r = run([str(LEAN), "eval", str(case), str(existing(a.plan))])
    print(r.stdout.strip())


def job_of(scenario: Path, inputs: Path):
    """Compile into a temporary file, then key the job by the compiled case (exact inputs) and the model."""
    with tempfile.TemporaryDirectory() as tmp:
        compile_case(scenario, inputs, Path(tmp) / "case.json")
        h = hashlib.sha256((Path(tmp) / "case.json").read_bytes())
        h.update(LEAN.read_bytes())
        job = h.hexdigest()[:12]
        d = JOBS / job
        if not d.exists():
            d.mkdir(parents=True)
            shutil.copy(Path(tmp) / "case.json", d / "case.json")
            (d / "case.export.json").write_text(run([str(LEAN), "export", str(d / "case.json")]).stdout)
            (d / "scenario.json").write_text(scenario.read_text())
    return job, d


def status(job):
    d = JOBS / job
    if (d / "result.json").exists():
        return json.loads((d / "result.json").read_text())
    st = (d / "status").read_text().strip() if (d / "status").exists() else "unknown"
    return {"job": job, "status": st}


class Failed(Exception):
    pass


def step(cmd, log: Path, what: str, **kw):
    with open(log, "w") as f:
        if subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, **kw).returncode != 0:
            raise Failed(f"{what} (see {log.name})")


def pipeline(job: str, d: Path):
    """Search, certificate, Lean check, result.json. Writes d/status as it goes; raises Failed."""
    py, soplex = search_tools()
    env = dict(os.environ, PYTHONHASHSEED="0")
    name = f"Job{job}"
    t0 = time.time()

    (d / "status").write_text("searching\n")
    step([py, "-u", "-m", "leantax.search.milp", str(d / "case.export.json"), "--out", str(d), "--soplex", soplex,
          "--threads", os.environ.get("THREADS", "4")], d / "milp.log", "search", cwd=ROOT / "py", env=env)
    if not (d / "best_plan.json").exists():
        raise Failed("search found no plan")
    t1 = time.time()

    (d / "status").write_text("certifying\n")
    step([py, "-u", str(ROOT / "py/leantax/cert/build.py"), str(d / "case.export.json"), str(d / "best_plan.json"),
          "-o", str(d / "cert.json"), "--plan-out", str(d / "plan.json")], d / "cert.log", "certificate", env=env)
    t2 = time.time()

    (d / "status").write_text("checking\n")
    step([py, str(ROOT / "py/leantax/cert/lean_files.py"), name, str(d / "case.json"), str(d / "cert.json"),
          str(d / "plan.json"), "--parts", "12"], d / "lean_files.log", "writing the Lean files")
    step(["bash", str(ROOT / "scripts/prove_one.sh"), name], d / "lean.log", "Lean check")
    axioms = [ln for ln in (d / "lean.log").read_text().splitlines() if f"'Proofs.{name}.optimal' depends on" in ln]
    if not axioms:
        raise Failed("no axioms line in lean.log")
    ax = axioms[0].split("axioms: ")[1].strip("[]").split(", ")
    t3 = time.time()

    c = json.loads((d / "cert.json").read_text())
    (d / "result.json").write_text(json.dumps({
        "status": "proved" if set(ax) <= STANDARD_AXIOMS else "unexpected axioms",
        "W": c["W"], "W_usd": c["W_usd"], "plan": c["plan"], "theorem": f"Proofs.{name}.optimal",
        "statement": "(legal inp P = true ∧ terminalWealth inp P = W) ∧ "
                     "∀ Q, legal inp Q = true → terminalWealth inp Q ≤ W",
        "axioms": ax,
        "seconds": {"search": round(t1 - t0), "certificate": round(t2 - t1), "lean_check": round(t3 - t2)}},
        indent=1))
    (d / "status").write_text("done\n")


def run_job(job: str):
    d = JOBS / job
    try:
        pipeline(job, d)
    except Failed as e:
        (d / "status").write_text(f"failed: {e}\n")
    return status(job)


def cmd_optimize(a):
    job, d = job_of(existing(a.scenario), existing(a.inputs))
    res = status(job)
    st = str(res.get("status", ""))
    if st in ("proved", "unexpected axioms"):
        pass                                              # cached
    elif a.background:
        if st in ("searching", "certifying", "checking", "started"):
            pass                                          # already running
        else:
            subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "run-job", job], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            res = {"job": job, "status": "started"}
            (d / "status").write_text("started\n")
    else:
        res = run_job(job)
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
    o.add_argument("--background", action="store_true", help="return at once; poll with `status <job>`")
    for q in (e, o):
        q.add_argument("--inputs", default=str(ROOT / "inputs"), metavar="DIR",
                       help="an edited copy of inputs/ (household, assumptions, law)")
    s = sp.add_parser("status")
    s.add_argument("job")
    r = sp.add_parser("run-job")           # internal: what --background starts
    r.add_argument("job")
    a = ap.parse_args()
    if a.cmd == "eval":
        cmd_eval(a)
    elif a.cmd == "optimize":
        cmd_optimize(a)
    elif a.cmd == "run-job":
        run_job(a.job)
    else:
        print(json.dumps(status(a.job), indent=1))


if __name__ == "__main__":
    main()
