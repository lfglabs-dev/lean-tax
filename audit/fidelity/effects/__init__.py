"""Known reasons why our model's one-year numbers differ from an oracle's (statutory-fidelity audit).

Each effect is a function of one case (`fidelity.harness.Ctx`) returning how the oracle's treatment (or the exact
statute) changes our number, or None when it does not apply:

    {"tax": d}     add d to our number (federal quantities: the only key)
    {"ti": d}      state only: change our state taxable income by d and recompute the state tax with the model's
                   brackets (per spouse for `splitBrackets` states), recapture and credits (so effects on the base combine correctly with each other)
    {"recap": d}   state only: add d to the recapture/supplemental amounts (before credits and the 0 floor)
    {"credit": d}  state only: add d to the nonrefundable credits (before the 0 floor)

`kind` says who is "wrong":
    simplification  a documented model simplification: docs/RULES.md, or the state file's `unmodeled` list
    param_estimate  a 2026 amount not yet published; model and oracle use different (defensible) estimates
    oracle_quirk    the oracle departs from the statute, or computes something outside oracles/INTERFACE.md
    model_bug       the model departs from the statute and the departure is not documented (or understated);
                    none is known now (every earlier one was fixed in the model)

Effects must be computed from the law and the case (never fitted to the oracle's number) and must cite the
legal basis in `text`. `fidelity.harness.explain` looks for the smallest set of effects (up to 3; Missouri up to 5, see
`harness.MAX_EFFECTS_BY_STATE`) that turns our
number into the oracle's within $1 plus the effects' `tol` (for oracle rounding, e.g. whole-dollar tax tables).
A mismatch no set explains is reported as `unexplained` (a candidate model bug).

Every module in this package is loaded; each registers effects with `@effect(...)`.
"""
from __future__ import annotations

import importlib
import pkgutil
from dataclasses import dataclass
from fractions import Fraction as F
from typing import Callable, Optional

KINDS = ("simplification", "param_estimate", "oracle_quirk", "model_bug")


@dataclass
class Effect:
    id: str
    scope: str              # a state code, or "federal"
    quantity: str           # "state_income_tax" or a federal quantity name
    oracle: str             # "pe", "tc" or "any"
    kind: str
    text: str
    fn: Callable
    tol: F = F(0)

    def matches(self, state: str, quantity: str, oracle: str) -> bool:
        if self.quantity != quantity or self.oracle not in ("any", oracle):
            return False
        return self.scope == "federal" or self.scope == state


EFFECTS: list[Effect] = []


def effect(scope: str, id: str, kind: str, text: str, quantity: str = "state_income_tax", oracle: str = "pe",
           tol=0):
    if kind not in KINDS:
        raise ValueError(f"{id}: unknown kind {kind}")

    def reg(fn):
        if any(e.id == id for e in EFFECTS):
            raise ValueError(f"duplicate effect id {id}")
        EFFECTS.append(Effect(id, scope, quantity, oracle, kind, " ".join(text.split()), fn, F(tol)))
        return fn
    return reg


def by_id(id: str) -> Optional[Effect]:
    return next((e for e in EFFECTS if e.id == id), None)


LOAD_ERRORS: list[str] = []
for _m in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
    try:
        importlib.import_module(f"{__name__}.{_m.name}")
    except Exception as _e:  # one broken module must not hide the others' results; `report` refuses to run
        import sys
        LOAD_ERRORS.append(f"{_m.name}: {type(_e).__name__}: {_e}")
        print(f"WARNING: fidelity.effects.{_m.name} failed to load: {_e}", file=sys.stderr)
