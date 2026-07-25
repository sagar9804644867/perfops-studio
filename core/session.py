"""Default Streamlit session_state values in one place."""
from __future__ import annotations
from typing import Any, Dict

DEFAULTS: Dict[str, Any] = {
    "page": "Dashboard",
    "engine_mode": "auto",          # auto | ai | rule
    "llm_provider": "auto",
    "sla_profile": "web_api_default",
    "har_payload": None,
    "generated_jmx": None,
    "analysis": None,
    "baseline_analysis": None,
    "apm_creds": {},
    "apm_snapshot": None,
    "mcp_servers": None,
    "devops_output": None,
    "last_run_log": [],
    "notes": "",
}


def init(st) -> None:
    for key, value in DEFAULTS.items():
        st.session_state.setdefault(key, value)
