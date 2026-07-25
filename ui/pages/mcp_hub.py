import json

import streamlit as st

from core.mcp import client as mcp_client
from core.mcp import registry
from ui.components import empty_state


def render():
    st.header("🔌 MCP Hub")
    st.caption("Register any MCP server, check it responds, and export a config "
               "block for Claude Desktop, Claude Code, Cursor or any agent host. "
               "Adding a server needs no code change.")

    servers = registry.load()
    tab_catalog, tab_add, tab_export = st.tabs(
        ["Catalogue", "Add a server", "Export config"])

    with tab_catalog:
        if not servers:
            empty_state("No servers registered", "Add one in the next tab.", "🔌")
        for srv in servers:
            with st.container(border=True):
                col1, col2, col3 = st.columns([4, 1, 1])
                col1.markdown(f"**{srv.name}** · `{srv.transport}` · {srv.category}")
                col1.caption(srv.description or "—")
                if srv.transport == "stdio":
                    col1.code(f"{srv.command} {' '.join(srv.args)}", language="bash")
                else:
                    col1.code(srv.url or "", language="text")
                if srv.docs:
                    col1.caption(f"Docs: {srv.docs}")

                if col2.button("Probe", key=f"probe_{srv.name}",
                               use_container_width=True):
                    with st.spinner("Contacting..."):
                        result = mcp_client.probe(srv)
                    if result.ok:
                        st.success(f"{srv.name}: {result.detail}")
                        if result.tools:
                            st.caption("Tools: " + ", ".join(result.tools[:25]))
                    else:
                        st.error(f"{srv.name}: {result.detail}")

                enabled = col3.checkbox("Enable", value=srv.enabled,
                                        key=f"en_{srv.name}")
                if enabled != srv.enabled:
                    srv.enabled = enabled
                    registry.add(srv)
                    st.rerun()

    with tab_add:
        st.markdown("Anything that speaks MCP works here — the suite is not limited "
                    "to the built-in catalogue.")
        col1, col2 = st.columns(2)
        name = col1.text_input("Name", placeholder="my-mcp-server")
        transport = col2.selectbox("Transport", ["stdio", "http"])
        description = st.text_input("Description", placeholder="What does it do?")

        command = args_raw = url = ""
        if transport == "stdio":
            col3, col4 = st.columns([1, 3])
            command = col3.text_input("Command", "npx")
            args_raw = col4.text_input("Arguments (space separated)",
                                       "-y @modelcontextprotocol/server-everything")
        else:
            url = st.text_input("URL", placeholder="https://example.com/mcp")

        col5, col6 = st.columns(2)
        category = col5.selectbox("Category", ["performance", "devops", "monitoring",
                                               "recording", "utility", "custom"])
        docs = col6.text_input("Docs link (optional)")
        env_raw = st.text_area(
            "Environment variables (KEY=value per line)", height=80,
            help="Kept in your local workspace file, never committed.")

        if st.button("Add server", type="primary", disabled=not name.strip()):
            env = {}
            for line in env_raw.splitlines():
                if "=" in line:
                    key, _, value = line.partition("=")
                    env[key.strip()] = value.strip()
            server = registry.MCPServer(
                name=name.strip(), transport=transport, command=command or None,
                args=args_raw.split() if args_raw else [], url=url or None,
                env=env, description=description, category=category, docs=docs,
                enabled=True)
            errors = registry.add(server)
            if errors:
                for err in errors:
                    st.error(err)
            else:
                st.success(f"Added {name}. Probe it in the Catalogue tab.")
                st.rerun()

        st.divider()
        removable = [s.name for s in servers]
        if removable:
            col7, col8 = st.columns([3, 1])
            target = col7.selectbox("Remove a server", removable)
            if col8.button("Remove", use_container_width=True):
                registry.remove(target)
                st.rerun()

    with tab_export:
        enabled = [s for s in servers if s.enabled]
        if not enabled:
            st.info("Enable at least one server in the Catalogue tab.")
        block = registry.export_mcp_json(enabled or servers)
        st.code(block, language="json")
        st.download_button("Download mcp.json", block, "mcp.json", "application/json")
        st.markdown("""
**Where this goes**

- **Claude Desktop** — `claude_desktop_config.json`
- **Claude Code** — `.mcp.json` in the project root
- **Cursor** — `.cursor/mcp.json`
- **VS Code (Copilot)** — `.vscode/mcp.json`

Secrets live in the `env` block. Keep them out of version control.
""")
