"""Single source of truth for every path the app touches."""
from __future__ import annotations
import os, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CONFIG_DIR = ROOT / "config"
RULES_DIR = CONFIG_DIR / "rules"
TEMPLATES_DIR = ROOT / "templates"
SAMPLES_DIR = ROOT / "samples"


def _writable_base() -> Path:
    """Streamlit Cloud gives a read-only-ish repo; fall back to tmp."""
    candidate = ROOT / "workspace"
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        probe = candidate / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return candidate
    except Exception:
        base = Path(tempfile.gettempdir()) / "perfops-studio"
        base.mkdir(parents=True, exist_ok=True)
        return base


WORKSPACE = Path(os.getenv("PERFOPS_WORKSPACE") or _writable_base())
UPLOADS_DIR = WORKSPACE / "uploads"
SCRIPTS_DIR = WORKSPACE / "scripts"
RESULTS_DIR = WORKSPACE / "results"
REPORTS_DIR = WORKSPACE / "reports"
ARTIFACTS_DIR = WORKSPACE / "artifacts"
MEMORY_DB = WORKSPACE / "perfmemory.db"

for _d in (UPLOADS_DIR, SCRIPTS_DIR, RESULTS_DIR, REPORTS_DIR, ARTIFACTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)
