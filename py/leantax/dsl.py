"""Exact evaluator for programs exported by `lean-tax export` (stdlib only).

Mirrors `LeanTax.Dsl.Basic` (`Op.eval`, `evalOps`) and `LeanTax.Model` (`legal`, `terminalWealth`,
`spendingFloor`, `stateLiability`) so the search and the certificate builder read the same
programs the Lean theorem is about. The Lean CLI (`lean-tax eval`) stays the reference; `crosscheck.py`
compares the two on random plans.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from fractions import Fraction as Q


def rat(s) -> Q:
    if isinstance(s, Q):
        return s
    if isinstance(s, int):
        return Q(s)
    if isinstance(s, str):
        return Q(s)
    raise TypeError(f"expected a rational string, got {s!r}")


def rat_str(q: Q) -> str:
    return str(q.numerator) if q.denominator == 1 else f"{q.numerator}/{q.denominator}"


@dataclass
class Program:
    ops: list          # [("var", j) | ("lin", c, [(k, a)]) | ("relu", k, b) | ("step", k, b, strict) | ("gate", k, b, strict, x)]
    obj: int
    cons: list
    nvars: int
    labels: list

    @staticmethod
    def from_json(d) -> "Program":
        ops = []
        for o in d["ops"]:
            t = o[0]
            if t == "var":
                ops.append(("var", o[1]))
            elif t == "lin":
                ops.append(("lin", rat(o[1]), [(k, rat(a)) for k, a in o[2]]))
            elif t == "relu":
                ops.append(("relu", o[1], rat(o[2])))
            elif t == "step":
                ops.append(("step", o[1], rat(o[2]), bool(o[3])))
            elif t == "gate":
                ops.append(("gate", o[1], rat(o[2]), bool(o[3]), o[4]))
            else:
                raise ValueError(t)
        return Program(ops, d["obj"], list(d["cons"]), d["nvars"], [tuple(x) for x in d["labels"]])

    def eval(self, amounts) -> list:
        vals: list = []
        get = lambda k: vals[k] if 0 <= k < len(vals) else Q(0)
        for op in self.ops:
            t = op[0]
            if t == "var":
                v = amounts[op[1]] if op[1] < len(amounts) else Q(0)
            elif t == "lin":
                v = op[1] + sum((a * get(k) for k, a in op[2]), Q(0))
            elif t == "relu":
                v = max(Q(0), get(op[1]) - op[2])
            elif t == "step":
                x, b, strict = get(op[1]), op[2], op[3]
                v = Q(1) if (b < x if strict else b <= x) else Q(0)
            else:
                x, b, strict, xx = get(op[1]), op[2], op[3], op[4]
                v = get(xx) if (b < x if strict else b <= x) else Q(0)
            vals.append(v)
        return vals


VAR_ORDER = ["conv", "wiraJack", "wiraJill", "wrothJack", "wrothJill", "whsaJack", "whsaJill", "spending",
             "stateTaxPaid"]


class Case:
    """Everything `lean-tax export` wrote for one case."""

    def __init__(self, export: dict):
        self.name = export["name"]
        self.home = export["home"]
        self.max_moves = export["max_moves"]
        self.lots0 = export["lots0"]
        self.households = {tuple(h["working"]): (Program.from_json(h["program"]), h["handles"])
                           for h in export["households"]}
        self.years = []
        for y in export["years"]:
            states = {s["state"]: {"col": rat(s["col"]), "has_income_tax": s["has_income_tax"],
                                   "program": Program.from_json(s["program"])} for s in y["states"]}
            self.years.append({"year": y["year"], "spending": rat(y["spending"]), "move_cost": rat(y["move_cost"]),
                               "wages_tied": y["wages_tied"], "states": states})
        self.states = list(self.years[0]["states"].keys())

    @staticmethod
    def load(path) -> "Case":
        with open(path) as f:
            return Case(json.load(f))

    # --- model functions (LeanTax.Model) ---
    def working(self, path):
        return tuple(not (y["wages_tied"] and s != self.home) for y, s in zip(self.years, path))

    def spending_floor(self, t, prev, s) -> Q:
        y = self.years[t]
        return y["spending"] * y["states"][s]["col"] + (y["move_cost"] if s != prev else Q(0))

    def liability(self, t, s, xs) -> Q:
        p = self.years[t]["states"][s]["program"]
        return p.eval(xs)[p.obj]

    def count_moves(self, path) -> int:
        prev, n = self.home, 0
        for s in path:
            n += s != prev
            prev = s
        return n

    def lot_count(self, t) -> int:
        return self.lots0 + t

    @staticmethod
    def amounts(plan) -> list:
        out = []
        for y in plan["years"]:
            out += [y[k] for k in VAR_ORDER] + list(y["sell"])
        return out

    def complete(self, plan_in) -> dict:
        """Same defaults as `complete` in lean/Main.lean."""
        years = []
        prev = self.home
        for t, y in enumerate(plan_in["years"]):
            d = {"state": y["state"]}
            for k in VAR_ORDER[:7]:
                d[k] = rat(y[k]) if k in y else Q(0)
            d["sell"] = [rat(x) for x in y["sell"]] if "sell" in y else [Q(0)] * self.lot_count(t)
            d["spending"] = rat(y["spending"]) if "spending" in y else self.spending_floor(t, prev, y["state"])
            d["stateTaxPaid"] = Q(0)
            years.append(d)
            prev = y["state"]
        plan = {"years": years}
        for t, y in enumerate(plan_in["years"]):
            if "stateTaxPaid" in y:
                years[t]["stateTaxPaid"] = rat(y["stateTaxPaid"])
            else:
                prog, hs = self.households[self.working([z["state"] for z in years])]
                vals = prog.eval(self.amounts(plan))
                h = hs[t]
                years[t]["stateTaxPaid"] = self.liability(t, y["state"], [vals[k] for k in h["inputs"]])
        return plan

    def evaluate(self, plan) -> dict:
        """`legal` and `terminalWealth` of LeanTax.Model, plus the reasons a plan is illegal."""
        path = [y["state"] for y in plan["years"]]
        why = []
        if len(plan["years"]) != len(self.years) or any(
                len(y["sell"]) != self.lot_count(t) for t, y in enumerate(plan["years"])):
            why.append("shape")
            return {"legal": False, "why": why, "terminal_wealth": None}
        if self.count_moves(path) > self.max_moves:
            why.append(f"moves {self.count_moves(path)} > {self.max_moves}")
        amts = self.amounts(plan)
        if any(a < 0 for a in amts):
            why.append("negative amount")
        prog, hs = self.households[self.working(path)]
        vals = prog.eval(amts)
        for c in prog.cons:
            if vals[c] < 0:
                why.append(f"requirement node {c} = {float(vals[c]):.2f}")
        prev = self.home
        for t, (s, h) in enumerate(zip(path, hs)):
            if vals[h["spend"]] < self.spending_floor(t, prev, s):
                why.append(f"{self.years[t]['year']} spending below floor")
            if vals[h["tax_paid"]] < self.liability(t, s, [vals[k] for k in h["inputs"]]):
                why.append(f"{self.years[t]['year']} state tax underpaid")
            prev = s
        return {"legal": not why, "why": why, "terminal_wealth": vals[prog.obj], "values": vals,
                "labels": prog.labels}


def plan_to_json(plan) -> dict:
    return {"years": [{k: (rat_str(v) if isinstance(v, Q) else [rat_str(x) for x in v] if k == "sell" else v)
                       for k, v in y.items()} for y in plan["years"]]}
