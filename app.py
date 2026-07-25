"""PerfOps Studio — entry point and router."""
from __future__ import annotations
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import config, session  # noqa: E402
from ui.theme import CUSTOM_CSS  # noqa: E402

st.set_page_config(
    page_title=config.get("app.name", "PerfOps Studio"),
    page_icon="⚡", layout="wide", initial_sidebar_state="expanded")

st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
session.init(st)

PAGES = {
    "Dashboard": ("🏠", "ui.pages.dashboard"),
    "Script Studio": ("🧩", "ui.pages.script_studio"),
    "Run Center": ("▶️", "ui.pages.run_center"),
    "Analyzer": ("📊", "ui.pages.analyzer"),
    "Compare Runs": ("🔀", "ui.pages.compare"),
    "APM & Metrics": ("🛰️", "ui.pages.apm"),
    "DevOps Center": ("⚙️", "ui.pages.devops"),
    "MCP Hub": ("🔌", "ui.pages.mcp_hub"),
    "PerfMemory": ("🧠", "ui.pages.memory_page"),
    "Settings": ("🔧", "ui.pages.settings"),
}

GROUPS = {
    "Build": ["Script Studio", "Run Center"],
    "Analyse": ["Analyzer", "Compare Runs", "APM & Metrics"],
    "Operate": ["DevOps Center", "MCP Hub", "PerfMemory"],
}

with st.sidebar:
    st.markdown(f"### ⚡ {config.get('app.name', 'PerfOps Studio')}")
    st.caption(f"v{config.get('app.version', '1.0.0')} · open source")

    if st.button("🏠  Dashboard", use_container_width=True):
        st.session_state["page"] = "Dashboard"

    for group, names in GROUPS.items():
        st.markdown(f"**{group}**")
        for name in names:
            icon = PAGES[name][0]
            if st.button(f"{icon}  {name}", key=f"nav_{name}",
                         use_container_width=True):
                st.session_state["page"] = name

    st.divider()
    if st.button("🔧  Settings", use_container_width=True):
        st.session_state["page"] = "Settings"

    from core import mode  # noqa: E402
    caps = mode.detect()
    engine = "AI + rules" if caps.llm_providers else "Rule engine"
    st.caption(f"Engine: **{engine}**")
    st.caption(f"Mode: **{caps.deployment}**")
    if not caps.llm_providers:
        st.caption("No API key needed — everything here works offline.")

current = st.session_state.get("page", "Dashboard")
module_name = PAGES.get(current, PAGES["Dashboard"])[1]

try:
    import importlib
    module = importlib.import_module(module_name)
    module.render()
except Exception as exc:  # a broken page should never take down the app
    st.error(f"Something went wrong rendering **{current}**: {exc}")
    with st.expander("Details"):
        import traceback
        st.code(traceback.format_exc(), language="python")