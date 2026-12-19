"""Fallback for `py/leantax/compile_case.py` while its `q()` refuses Fractions it produced itself.

`compile_case.state_year` calls `r(lim, kd)` with `lim` already a Fraction (from `ss_mode`), and `q` raises on
anything that is not an int or a string. A Fraction is exact, so accepting it changes no value. The driver
(`run_all.sh`) uses the official compiler first and only falls back to this when it fails; the fallback is
logged in each scenario's summary.json.
"""
from __future__ import annotations

import sys
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from leantax import compile_case as cc  # noqa: E402

_q = cc.q


def q(x):
    if isinstance(x, Fraction):
        return x
    return _q(x)


cc.q = q

if __name__ == "__main__":
    cc.main()
