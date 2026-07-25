"""Minimal MCP connectivity checker.

Full MCP session handling belongs to the agent host (Claude Desktop, Cursor,
Claude Code). What this app needs is a fast, dependency-light answer to
"is this server reachable and what does it expose?" so the MCP Hub page can
show green/red without dragging in a full async client.
"""
from __future__ import annotations
import json
import shutil
import subprocess
import urllib.request
from dataclasses import dataclass
from typing import List, Optional

from core.mcp.registry import MCPServer


@dataclass
class ProbeResult:
    ok: bool
    detail: str
    tools: List[str]


def probe(server: MCPServer, timeout: int = 10) -> ProbeResult:
    if server.transport == "http":
        return _probe_http(server, timeout)
    return _probe_stdio(server, timeout)


def _probe_http(server: MCPServer, timeout: int) -> ProbeResult:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
    req = urllib.request.Request(
        server.url, data=body,
        headers={"Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
        for line in raw.splitlines():
            line = line[5:].strip() if line.startswith("data:") else line
            if not line.strip().startswith("{"):
                continue
            payload = json.loads(line)
            tools = [t.get("name", "?") for t in
                     payload.get("result", {}).get("tools", [])]
            if tools:
                return ProbeResult(True, f"{len(tools)} tools", tools)
        return ProbeResult(True, "reachable (no tool list returned)", [])
    except Exception as exc:
        return ProbeResult(False, str(exc), [])


def _probe_stdio(server: MCPServer, timeout: int) -> ProbeResult:
    if not server.command or shutil.which(server.command) is None:
        return ProbeResult(False, f"command '{server.command}' not on PATH", [])
    init = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2024-11-05",
                   "capabilities": {},
                   "clientInfo": {"name": "perfops-studio", "version": "1.0"}},
    })
    listing = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    try:
        proc = subprocess.run(
            [server.command, *server.args],
            input=(init + "\n" + listing + "\n"),
            capture_output=True, text=True, timeout=timeout,
            env={**server.env} or None)
    except subprocess.TimeoutExpired:
        return ProbeResult(False, "timed out (server may be interactive-only)", [])
    except Exception as exc:
        return ProbeResult(False, str(exc), [])
    tools: List[str] = []
    for line in (proc.stdout or "").splitlines():
        if '"tools"' in line:
            try:
                tools = [t["name"] for t in json.loads(line)["result"]["tools"]]
            except Exception:
                pass
    if tools:
        return ProbeResult(True, f"{len(tools)} tools", tools)
    if proc.returncode == 0 or proc.stdout:
        return ProbeResult(True, "process started", [])
    return ProbeResult(False, (proc.stderr or "no output")[:300], [])
