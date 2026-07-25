"""Engine mode resolution + runtime capability detection.

Two engine modes, by design:
  * RULE  - deterministic, offline, zero-cost. Always available.
  * AI    - LLM-assisted, needs a key. Falls back to RULE on any failure.

The whole app is written so that RULE mode is a first-class citizen, never a
degraded stub. AI makes output smarter; it is never mandatory.
"""
from __future__ import annotations
import shutil
import subprocess
from dataclasses import dataclass, field, asdict
from typing import Dict, List

from core import config

RULE = "rule"
AI = "ai"


@dataclass
class Capabilities:
    java: bool = False
    jmeter: bool = False
    node: bool = False
    playwright: bool = False
    docker: bool = False
    kubectl: bool = False
    git: bool = False
    llm_providers: List[str] = field(default_factory=list)

    @property
    def can_execute_tests(self) -> bool:
        return self.java and self.jmeter

    @property
    def can_record(self) -> bool:
        return self.node and self.playwright

    @property
    def deployment(self) -> str:
        return "full" if self.can_execute_tests else "studio"

    def as_dict(self) -> Dict:
        d = asdict(self)
        d["deployment"] = self.deployment
        return d


def _which(binary: str) -> bool:
    return shutil.which(binary) is not None


def _jmeter_present() -> bool:
    if _which("jmeter") or _which("jmeter.bat"):
        return True
    home = config.get("JMETER_HOME")
    if not home:
        return False
    from pathlib import Path
    p = Path(home) / "bin"
    return (p / "jmeter").exists() or (p / "jmeter.bat").exists()


def _playwright_present() -> bool:
    try:
        subprocess.run(["npx", "--no-install", "playwright", "--version"],
                       capture_output=True, timeout=15)
        return True
    except Exception:
        return False


def available_llm_providers() -> List[str]:
    out = []
    for p in ("anthropic", "openai", "azure_openai", "google", "groq", "ollama"):
        if config.api_key(p):
            out.append(p)
    return out


def detect(deep: bool = False) -> Capabilities:
    caps = Capabilities(
        java=_which("java"),
        jmeter=_jmeter_present(),
        node=_which("node"),
        docker=_which("docker"),
        kubectl=_which("kubectl"),
        git=_which("git"),
        llm_providers=available_llm_providers(),
    )
    caps.playwright = _playwright_present() if (deep and caps.node) else caps.node
    return caps


def resolve(requested: str | None = None) -> str:
    """Return the engine mode we will actually run in."""
    if requested == RULE:
        return RULE
    if available_llm_providers():
        return AI
    return RULE
