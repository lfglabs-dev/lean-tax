"""MCP server (stdio, JSON-RPC 2.0) exposing the lean-tax tool: `eval`, `optimize`, `optimize_status`.

    {"mcpServers": {"lean-tax": {"command": "python3", "args": ["py/leantax/mcp_server.py"]}}}

Each tool runs `py/leantax/tool.py` and returns its JSON. Standard library only.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = [sys.executable, str(ROOT / "py/leantax/tool.py")]

SCENARIO = {
    "type": "object",
    "description": "Scenario, as in scenarios/*/scenario.json: name, max_moves, col_enabled, wages_tied_to_home "
                   "(list of years), shock (null or {year, proceeds, basis}). Household, assumptions and law come "
                   "from inputs/.",
}
TOOLS = [
    {"name": "eval",
     "description": "Evaluate a plan exactly with the Lean model: legality (and why not), terminal wealth (exact "
                    "rational and USD), per-year taxes. Plan: {\"years\": [{\"state\", \"conv\", \"wiraJack\", "
                    "\"wiraJill\", \"wrothJack\", \"wrothJill\", \"whsaJack\", \"whsaJill\", \"spending\", "
                    "\"stateTaxPaid\", \"sell\": [...]}, ...]} (missing amounts default as in lean-tax eval).",
     "inputSchema": {"type": "object", "properties": {"scenario": SCENARIO, "plan": {"type": "object"}},
                     "required": ["scenario", "plan"]}},
    {"name": "optimize",
     "description": "Find the plan maximizing terminal wealth and prove in Lean (kernel-checked, axioms reported) "
                    "that no legal plan does better. Runs on the machine that serves this tool and takes minutes to hours: "
                    "returns a job id unless the result is cached; poll with optimize_status.",
     "inputSchema": {"type": "object", "properties": {"scenario": SCENARIO}, "required": ["scenario"]}},
    {"name": "optimize_status",
     "description": "Status or result of an optimize job: {status: started|searching|certifying|checking|proved|"
                    "failed: ...}; when proved: W (exact), W_usd, plan, theorem, axioms, seconds.",
     "inputSchema": {"type": "object", "properties": {"job": {"type": "string"}}, "required": ["job"]}},
]


def call(name, args):
    with tempfile.TemporaryDirectory() as tmp:
        if name in ("eval", "optimize"):
            sc = Path(tmp) / "scenario.json"
            sc.write_text(json.dumps(args["scenario"]))
        if name == "eval":
            pl = Path(tmp) / "plan.json"
            pl.write_text(json.dumps(args["plan"]))
            cmd = TOOL + ["eval", str(sc), str(pl)]
        elif name == "optimize":
            cmd = TOOL + ["optimize", str(sc), "--background"]
        elif name == "optimize_status":
            cmd = TOOL + ["status", str(args["job"])]
        else:
            raise ValueError(f"unknown tool {name}")
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    if r.returncode != 0:
        return True, (r.stderr or r.stdout)[-4000:]
    return False, r.stdout


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        mid, method = msg.get("id"), msg.get("method")
        if mid is None:
            continue                    # notification
        if method == "initialize":
            res = {"protocolVersion": msg.get("params", {}).get("protocolVersion", "2025-06-18"),
                   "capabilities": {"tools": {}}, "serverInfo": {"name": "lean-tax", "version": "0.1.0"}}
        elif method == "tools/list":
            res = {"tools": TOOLS}
        elif method == "tools/call":
            p = msg.get("params", {})
            try:
                err, text = call(p.get("name"), p.get("arguments", {}))
            except Exception as e:  # noqa: BLE001
                err, text = True, f"{type(e).__name__}: {e}"
            res = {"content": [{"type": "text", "text": text}], "isError": err}
        elif method == "ping":
            res = {}
        else:
            out = {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}}
            print(json.dumps(out), flush=True)
            continue
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": res}), flush=True)


if __name__ == "__main__":
    main()
