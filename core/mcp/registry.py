"""User-extensible MCP server registry.

Anyone can add a server from the UI or by editing config/mcp_servers.yaml.
Two transports are supported: 'stdio' (local subprocess) and 'http' (remote URL).
Entries are validated but never auto-executed — connecting is always explicit.
"""
from __future__ import annotations
import json
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional

import yaml

from core.paths import CONFIG_DIR, WORKSPACE

BUILTIN_FILE = CONFIG_DIR / "mcp_servers.yaml"
USER_FILE = WORKSPACE / "mcp_servers.user.yaml"


@dataclass
class MCPServer:
    name: str
    transport: str = "stdio"           # stdio | http
    command: Optional[str] = None
    args: List[str] = field(default_factory=list)
    url: Optional[str] = None
    env: Dict[str, str] = field(default_factory=dict)
    description: str = ""
    category: str = "custom"
    enabled: bool = False
    docs: str = ""

    def validate(self) -> List[str]:
        errs = []
        if not self.name.strip():
            errs.append("name is required")
        if self.transport not in ("stdio", "http"):
            errs.append("transport must be 'stdio' or 'http'")
        if self.transport == "stdio" and not self.command:
            errs.append("stdio servers need a command (e.g. 'npx' or 'python')")
        if self.transport == "http" and not (self.url or "").startswith(("http://", "https://")):
            errs.append("http servers need a valid url")
        return errs

    def dict(self):
        return asdict(self)

    def as_mcp_json(self) -> Dict:
        """Emit the block an IDE / agent host expects in its mcp.json."""
        if self.transport == "http":
            return {self.name: {"type": "http", "url": self.url}}
        return {self.name: {"command": self.command, "args": self.args,
                            "env": self.env}}


def _read(path) -> List[Dict]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return (yaml.safe_load(fh) or {}).get("servers", []) or []
    except Exception:
        return []


def load() -> List[MCPServer]:
    seen, out = set(), []
    for row in _read(BUILTIN_FILE) + _read(USER_FILE):
        try:
            srv = MCPServer(**row)
        except TypeError:
            continue
        if srv.name in seen:
            out = [s for s in out if s.name != srv.name]   # user file wins
        seen.add(srv.name)
        out.append(srv)
    return out


def save_user(servers: List[MCPServer]) -> None:
    payload = {"servers": [s.dict() for s in servers]}
    USER_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(USER_FILE, "w", encoding="utf-8") as fh:
        yaml.safe_dump(payload, fh, sort_keys=False)


def add(server: MCPServer) -> List[str]:
    errs = server.validate()
    if errs:
        return errs
    user = [s for s in _user_servers() if s.name != server.name]
    user.append(server)
    save_user(user)
    return []


def remove(name: str) -> None:
    save_user([s for s in _user_servers() if s.name != name])


def _user_servers() -> List[MCPServer]:
    return [MCPServer(**r) for r in _read(USER_FILE)]


def export_mcp_json(servers: List[MCPServer] | None = None) -> str:
    servers = servers or [s for s in load() if s.enabled]
    block: Dict = {"mcpServers": {}}
    for srv in servers:
        block["mcpServers"].update(srv.as_mcp_json())
    return json.dumps(block, indent=2)
