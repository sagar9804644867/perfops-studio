"""Multi-provider LLM router with deterministic fallback and cost tracking.

Contract: call(system, user, fallback=callable) never raises. If no provider is
configured, or every provider fails, the fallback runs and the result is tagged
so the UI can show the user which engine actually produced the answer.
"""
from __future__ import annotations
import time
from dataclasses import dataclass
from typing import Callable, List, Optional

from core import config
from core.llm.providers import REGISTRY, ProviderError

PRIORITY = ["anthropic", "openai", "azure_openai", "google", "groq", "ollama"]

# Rough USD per 1k tokens, only used for a "spend so far" indicator.
COST_PER_1K = {
    "anthropic": 0.004, "openai": 0.0006, "azure_openai": 0.0006,
    "google": 0.0003, "groq": 0.0002, "ollama": 0.0,
}


@dataclass
class LLMResult:
    text: str
    engine: str           # "ai:<provider>" or "rule"
    provider: Optional[str] = None
    latency_ms: int = 0
    approx_tokens: int = 0
    approx_cost_usd: float = 0.0
    error: Optional[str] = None

    @property
    def used_ai(self) -> bool:
        return self.engine.startswith("ai:")


class LLMRouter:
    def __init__(self, preferred: str | None = None):
        self.preferred = preferred if preferred and preferred != "auto" else None
        self.history: List[LLMResult] = []

    def providers(self) -> List[str]:
        order = PRIORITY[:]
        if self.preferred and self.preferred in order:
            order.remove(self.preferred)
            order.insert(0, self.preferred)
        out = []
        for name in order:
            try:
                if REGISTRY[name]().available():
                    out.append(name)
            except Exception:
                continue
        return out

    @property
    def ai_available(self) -> bool:
        return bool(self.providers())

    def call(self, system: str, user: str, *,
             fallback: Callable[[], str] | None = None,
             max_tokens: int = 4000, temperature: float = 0.2,
             force_rule: bool = False) -> LLMResult:
        if force_rule or not self.ai_available:
            return self._fallback(fallback, reason=None if force_rule else "no provider configured")

        last_error = None
        for name in self.providers():
            started = time.time()
            try:
                text = REGISTRY[name]().complete(system, user,
                                                 max_tokens=max_tokens,
                                                 temperature=temperature)
                if not text or not text.strip():
                    raise ProviderError("empty response")
                tokens = (len(system) + len(user) + len(text)) // 4
                res = LLMResult(
                    text=text.strip(), engine=f"ai:{name}", provider=name,
                    latency_ms=int((time.time() - started) * 1000),
                    approx_tokens=tokens,
                    approx_cost_usd=round(tokens / 1000 * COST_PER_1K.get(name, 0), 5),
                )
                self.history.append(res)
                return res
            except Exception as exc:            # try the next provider
                last_error = f"{name}: {exc}"
                continue
        return self._fallback(fallback, reason=last_error)

    def _fallback(self, fallback, reason):
        text = ""
        if fallback is not None:
            try:
                text = fallback() or ""
            except Exception as exc:
                text = f"Rule engine error: {exc}"
        res = LLMResult(text=text, engine="rule", error=reason)
        self.history.append(res)
        return res

    def spend(self) -> float:
        return round(sum(r.approx_cost_usd for r in self.history), 4)


_router: LLMRouter | None = None


def get_router(preferred: str | None = None) -> LLMRouter:
    global _router
    if _router is None or (preferred and preferred != _router.preferred):
        _router = LLMRouter(preferred)
    return _router
