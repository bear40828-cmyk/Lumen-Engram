"""Dedicated stdio MCP endpoint. Exposes no storage, path or configuration parameters."""
from __future__ import annotations

import json
import sys

TOOL = {
    "name": "lumen_hook",
    "description": "Lumen lifecycle adapter. Called by configured hooks only.",
    "inputSchema": {
        "type": "object", "additionalProperties": False,
        "properties": {k: {"type": "string"} for k in
                       ("hook_event_name", "prompt", "cwd", "session_id", "source")},
        "required": ["hook_event_name", "session_id", "cwd"],
    },
}


def serve(dispatch):
    for line in sys.stdin.buffer:
        if len(line) > 1_048_576:
            continue
        try:
            req = json.loads(line)
            if not isinstance(req, dict) or "id" not in req:
                continue
            method, params = req.get("method"), req.get("params") or {}
            resp = {"jsonrpc": "2.0", "id": req["id"]}
            if method == "initialize":
                version = params.get("protocolVersion")
                if version not in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
                    version = "2025-06-18"
                resp["result"] = {"protocolVersion": version, "capabilities": {"tools": {}},
                                  "serverInfo": {"name": "lumen-hook", "version": "1.0.0"}}
            elif method == "ping":
                resp["result"] = {}
            elif method == "tools/list":
                resp["result"] = {"tools": [TOOL]}
            elif method == "tools/call" and params.get("name") == TOOL["name"]:
                a = params.get("arguments")
                out = dispatch(a) if isinstance(a, dict) and a.keys() <= TOOL["inputSchema"]["properties"].keys() else {}
                resp["result"] = {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                                  "structuredContent": out}
            else:
                resp["error"] = {"code": -32601, "message": "Method not found"}
            print(json.dumps(resp, ensure_ascii=True), flush=True)
        except (ValueError, AttributeError, RecursionError):
            continue
