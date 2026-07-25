"""Thin, dependency-optional adapters for each LLM provider.

Every adapter exposes: available() -> bool  and  complete(system, user, **kw) -> str
Imports are lazy so the app runs with zero AI SDKs installed.
"""
from __future__ import annotations
import json
import urllib.request
from typing import Optional

from core import config

TIMEOUT = 90


class ProviderError(RuntimeError):
    pass


class BaseProvider:
    name = "base"
    default_model = ""

    def __init__(self, model: Optional[str] = None):
        self.model = model or config.get(f"{self.name.upper()}_MODEL", self.default_model)

    def available(self) -> bool:
        return bool(config.api_key(self.name))

    def complete(self, system: str, user: str, max_tokens: int = 4000,
                 temperature: float = 0.2) -> str:  # pragma: no cover
        raise NotImplementedError


class AnthropicProvider(BaseProvider):
    name = "anthropic"
    default_model = "claude-sonnet-4-5"

    def complete(self, system, user, max_tokens=4000, temperature=0.2):
        try:
            import anthropic
        except ImportError as exc:
            raise ProviderError("pip install anthropic") from exc
        client = anthropic.Anthropic(api_key=config.api_key("anthropic"))
        resp = client.messages.create(
            model=self.model, max_tokens=max_tokens, temperature=temperature,
            system=system, messages=[{"role": "user", "content": user}],
        )
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


class OpenAIProvider(BaseProvider):
    name = "openai"
    default_model = "gpt-4o-mini"

    def complete(self, system, user, max_tokens=4000, temperature=0.2):
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise ProviderError("pip install openai") from exc
        client = OpenAI(api_key=config.api_key("openai"),
                        base_url=config.get("OPENAI_BASE_URL") or None)
        resp = client.chat.completions.create(
            model=self.model, max_tokens=max_tokens, temperature=temperature,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
        )
        return resp.choices[0].message.content or ""


class AzureOpenAIProvider(BaseProvider):
    """Works with any OpenAI-compatible enterprise gateway too."""
    name = "azure_openai"
    default_model = "gpt-4o-mini"

    def complete(self, system, user, max_tokens=4000, temperature=0.2):
        try:
            from openai import AzureOpenAI
        except ImportError as exc:
            raise ProviderError("pip install openai") from exc
        client = AzureOpenAI(
            api_key=config.api_key("azure_openai"),
            azure_endpoint=config.get("AZURE_OPENAI_ENDPOINT", ""),
            api_version=config.get("AZURE_OPENAI_API_VERSION", "2024-10-21"),
        )
        resp = client.chat.completions.create(
            model=config.get("AZURE_OPENAI_DEPLOYMENT", self.model),
            max_tokens=max_tokens, temperature=temperature,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
        )
        return resp.choices[0].message.content or ""


class GoogleProvider(BaseProvider):
    name = "google"
    default_model = "gemini-2.0-flash"

    def complete(self, system, user, max_tokens=4000, temperature=0.2):
        key = config.api_key("google")
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{self.model}:generateContent?key={key}")
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": temperature,
                                 "maxOutputTokens": max_tokens},
        }
        req = urllib.request.Request(
            url, data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = json.loads(r.read())
        return data["candidates"][0]["content"]["parts"][0]["text"]


class GroqProvider(OpenAIProvider):
    name = "groq"
    default_model = "llama-3.3-70b-versatile"

    def complete(self, system, user, max_tokens=4000, temperature=0.2):
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise ProviderError("pip install openai") from exc
        client = OpenAI(api_key=config.api_key("groq"),
                        base_url="https://api.groq.com/openai/v1")
        resp = client.chat.completions.create(
            model=self.model, max_tokens=max_tokens, temperature=temperature,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}])
        return resp.choices[0].message.content or ""


class OllamaProvider(BaseProvider):
    """Fully local, free. The 'AI mode without a credit card' option."""
    name = "ollama"
    default_model = "llama3.1"

    def available(self) -> bool:
        host = config.get("OLLAMA_HOST", "http://localhost:11434")
        try:
            with urllib.request.urlopen(f"{host}/api/tags", timeout=3):
                return True
        except Exception:
            return False

    def complete(self, system, user, max_tokens=4000, temperature=0.2):
        host = config.get("OLLAMA_HOST", "http://localhost:11434")
        body = {"model": self.model, "stream": False,
                "options": {"temperature": temperature, "num_predict": max_tokens},
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": user}]}
        req = urllib.request.Request(f"{host}/api/chat",
                                     data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read())["message"]["content"]


REGISTRY = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
    "azure_openai": AzureOpenAIProvider,
    "google": GoogleProvider,
    "groq": GroqProvider,
    "ollama": OllamaProvider,
}
