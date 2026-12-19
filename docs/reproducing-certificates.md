# Reproducing the multi-move certificate search (builder settings)

The recorded 2,401.80 seconds (`evidence/timing/timing.json`) cover the successful builder process on one Boat VM. Earlier searches overlapped and are excluded. Verification uses the saved certificate and requires no search changes.

To reproduce the search in a scratch directory with the search environment activated, run the following from the repository root. The changes limit the time spent finding cuts and branch earlier near the target. They affect the untrusted builder only. Scheduling and solver timeouts can change the resulting tree.

```bash
set -eu
scratch=$(mktemp -d)
cp -R py "$scratch/"
export PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export CUT_WORKERS=3 BC_PROCS=4 CUT_DEADLINE=45
python - "$scratch" <<'PY'
from pathlib import Path
import sys
base = Path(sys.argv[1]) / "py/leantax/cert"
for name, old, new in [
    ("cutcert.py", "        h.changeColsCost(nv, np.arange(nv, dtype=np.int32), cost)",
     '        h.setOptionValue("time_limit", 25.0)\n        h.changeColsCost(nv, np.arange(nv, dtype=np.int32), cost)'),
    ("multicert.py", "        ys_sg = [(t, singles_for(ctx, t)) for t in open_years(ctx)]",
     """        pending = open_years(ctx)
        if on and pending and lp.value - Wf < 1000:
            break
        ys_sg = [(t, singles_for(ctx, t)) for t in pending]"""),
]:
    path = base / name
    s = path.read_text()
    assert s.count(old) == 1
    path.write_text(s.replace(old, new))
PY
d=.work/search/multi_move_col
python -u "$scratch/py/leantax/cert/multicert.py" "$d/case.export.json" "$d/best_plan.json" \
    -o "$scratch/multi_move_col.cut.json" --mode bc --rounds 6
```
