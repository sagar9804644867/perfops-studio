"""Config loader: YAML defaults + .env + Streamlit secrets + UI overrides.

Precedence (low -> high):
    config/settings.yaml  <  environment / .env  <  st.secrets  <  session override
Nothing here ever raises if a key is missing; every consumer degrades gracefully.
"""
from __future__ import annotations
import os
from functools import lru_cache
from typing import Any, Dict

import yaml

from core.paths import CONFIG_DIR, RULES_DIR

try:  # optional
    from dotenv import load_dotenv
    load_dotenv(override=False)
except Exception:  # pragma: no cover
    pass


def _load_yaml(path) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    except Exception:
        return {}


@lru_cache(maxsize=1)
def settings() -> Dict[str, Any]:
    return _load_yaml(CONFIG_DIR / "settings.yaml")


@lru_cache(maxsize=8)
def rules(name: str) -> Dict[str, Any]:
    return _load_yaml(RULES_DIR / f"{name}.yaml")


def _secrets() -> Dict[str, Any]:
    try:
        import streamlit as st
        return dict(st.secrets)
    except Exception:
        return {}


def get(key: str, default: Any = None) -> Any:
    """Fetch a scalar setting. Dotted keys walk settings.yaml."""
    sec = _secrets()
    if key in sec:
        return sec[key]
    if key in os.environ and os.environ[key] != "":
        return os.environ[key]
    node: Any = settings()
    for part in key.lower().split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return default
    return node


_PLACEHOLDERS = {
    "", "none", "null", "changeme", "your-key-here", "sk-xxx", "xxx",
    "your_api_key", "<your-key>", "placeholder", "todo",
}


def api_key(provider: str) -> str | None:
    """Return a usable API key, or None if absent/placeholder."""
    env_names = {
        "anthropic": ["ANTHROPIC_API_KEY"],
        "openai": ["OPENAI_API_KEY"],
        "azure_openai": ["AZURE_OPENAI_API_KEY"],
        "google": ["GOOGLE_API_KEY", "GEMINI_API_KEY"],
        "groq": ["GROQ_API_KEY"],
        "ollama": ["OLLAMA_HOST"],
    }.get(provider, [provider.upper() + "_API_KEY"])
    for name in env_names:
        val = get(name)
        if val and str(val).strip().lower() not in _PLACEHOLDERS:
            return str(val).strip()
    return None
