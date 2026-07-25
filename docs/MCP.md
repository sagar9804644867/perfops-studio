# MCP integration

PerfOps Studio takes the opposite approach to a suite-of-servers: one application, plus a registry that can point at **any** MCP server. Add servers from the MCP Hub page or by editing `config/mcp_servers.yaml`.

## Adding a server

```yaml
servers:
  - name: my-server
    transport: stdio          # or http
    command: npx
    args: ["-y", "@scope/my-mcp-server"]
    env:
      MY_TOKEN: ""            # left blank in the repo; filled locally
    category: devops
    description: What it does
    enabled: true
```

Servers you add through the UI are written to `workspace/mcp_servers.user.yaml`, which is gitignored — so credentials never reach the repository.

## Exporting to an agent host

The **Export config** tab produces a standard block:

```json
{
  "mcpServers": {
    "playwright": { "command": "npx", "args": ["-y", "@playwright/mcp@latest"], "env": {} }
  }
}
```

Paste it into:

| Host | File |
|---|---|
| Claude Desktop | `claude_desktop_config.json` |
| Claude Code | `.mcp.json` in the project root |
| Cursor | `.cursor/mcp.json` |
| VS Code (Copilot) | `.vscode/mcp.json` |

## Probing

The **Probe** button performs a lightweight `tools/list` call — an HTTP JSON-RPC request for `http` servers, or a short-lived subprocess for `stdio` servers. It answers "is this reachable and what does it expose" without pulling in a full async MCP client. Full session handling belongs to the agent host, not to this app.

## Built-in catalogue

`playwright` (recording) · `filesystem` · `git` · `github` · `kubernetes` · `grafana` · `perfops-jmeter`

All start disabled. Enable only what you use.
