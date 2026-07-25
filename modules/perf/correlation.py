"""Dynamic-value detection and JMeter extractor generation (rule-based core)."""
from __future__ import annotations
import re
from dataclasses import dataclass, asdict
from typing import Any, Dict, List
from xml.sax.saxutils import escape

from core import config

TOKEN_PATTERNS = [
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]*")),
    ("uuid", re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                        r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")),
    ("hex_token", re.compile(r"\b[0-9a-fA-F]{32,64}\b")),
    ("base64ish", re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}\b")),
]

DYNAMIC_KEYS = [
    "csrf", "xsrf", "_token", "authenticity_token", "viewstate", "eventvalidation",
    "sessionid", "jsessionid", "phpsessid", "asp.net_sessionid", "access_token",
    "refresh_token", "id_token", "nonce", "state", "code_challenge", "code_verifier",
    "requestverificationtoken", "correlationid", "transactionid", "cartid",
    "orderid", "quoteid", "checkoutid", "authorization", "x-api-key",
]


@dataclass
class CorrelationCandidate:
    name: str
    kind: str
    sample: str
    found_in: str
    strategy: str
    extractor_xml: str
    confidence: float

    def dict(self):
        return asdict(self)


def _truncate(value: str, size: int = 60) -> str:
    value = str(value)
    return value if len(value) <= size else value[:size] + "..."


def json_extractor(var: str, json_path: str) -> str:
    return f"""<JSONPostProcessor guiclass="JSONPostProcessorGui" testclass="JSONPostProcessor" testname="Extract {escape(var)}" enabled="true">
  <stringProp name="JSONPostProcessor.referenceNames">{escape(var)}</stringProp>
  <stringProp name="JSONPostProcessor.jsonPathExprs">{escape(json_path)}</stringProp>
  <stringProp name="JSONPostProcessor.match_numbers">1</stringProp>
  <stringProp name="JSONPostProcessor.defaultValues">NOT_FOUND</stringProp>
</JSONPostProcessor>"""


def boundary_extractor(var: str, left: str, right: str) -> str:
    return f"""<BoundaryExtractor guiclass="BoundaryExtractorGui" testclass="BoundaryExtractor" testname="Extract {escape(var)}" enabled="true">
  <stringProp name="BoundaryExtractor.useHeaders">false</stringProp>
  <stringProp name="BoundaryExtractor.refname">{escape(var)}</stringProp>
  <stringProp name="BoundaryExtractor.lboundary">{escape(left)}</stringProp>
  <stringProp name="BoundaryExtractor.rboundary">{escape(right)}</stringProp>
  <stringProp name="BoundaryExtractor.default">NOT_FOUND</stringProp>
  <stringProp name="BoundaryExtractor.match_number">1</stringProp>
</BoundaryExtractor>"""


def regex_extractor(var: str, expr: str, template: str = "$1$") -> str:
    return f"""<RegexExtractor guiclass="RegexExtractorGui" testclass="RegexExtractor" testname="Extract {escape(var)}" enabled="true">
  <stringProp name="RegexExtractor.useHeaders">false</stringProp>
  <stringProp name="RegexExtractor.refname">{escape(var)}</stringProp>
  <stringProp name="RegexExtractor.regex">{escape(expr)}</stringProp>
  <stringProp name="RegexExtractor.template">{escape(template)}</stringProp>
  <stringProp name="RegexExtractor.default">NOT_FOUND</stringProp>
  <stringProp name="RegexExtractor.match_number">1</stringProp>
</RegexExtractor>"""


def _walk_json(obj: Any, prefix: str = "$") -> List[tuple]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}.{k}"
            if isinstance(v, (dict, list)):
                out.extend(_walk_json(v, path))
            else:
                out.append((k, path, v))
    elif isinstance(obj, list) and obj:
        out.extend(_walk_json(obj[0], f"{prefix}[0]"))
    return out


def detect(entries: List[Dict[str, Any]]) -> List[CorrelationCandidate]:
    """entries: normalised HAR entries [{url, method, response_body, headers...}]"""
    import json as _json
    seen: Dict[str, CorrelationCandidate] = {}

    for entry in entries:
        url = entry.get("url", "")
        body = entry.get("response_body") or ""
        if not body:
            continue
        # 1. Structured JSON responses give the highest-confidence extractors.
        try:
            parsed = _json.loads(body)
            for key, path, value in _walk_json(parsed):
                if not isinstance(value, str) or len(value) < 8:
                    continue
                lowered = key.lower()
                hit = any(d in lowered for d in DYNAMIC_KEYS)
                kind = next((n for n, p in TOKEN_PATTERNS if p.fullmatch(value.strip())), None)
                if not (hit or kind):
                    continue
                var = re.sub(r"\W+", "_", key).strip("_") or "dyn_value"
                if var in seen:
                    continue
                seen[var] = CorrelationCandidate(
                    name=var, kind=kind or "named_token", sample=_truncate(value),
                    found_in=url, strategy="json",
                    extractor_xml=json_extractor(var, path),
                    confidence=0.95 if hit else 0.8)
        except Exception:
            pass

        # 2. HTML hidden fields / meta tokens.
        for match in re.finditer(
                r'name=["\']([^"\']*(?:token|viewstate|nonce|state)[^"\']*)["\']'
                r'[^>]*value=["\']([^"\']+)["\']', body, re.I):
            key, value = match.group(1), match.group(2)
            var = re.sub(r"\W+", "_", key).strip("_")
            if var in seen:
                continue
            seen[var] = CorrelationCandidate(
                name=var, kind="html_hidden", sample=_truncate(value), found_in=url,
                strategy="boundary",
                extractor_xml=boundary_extractor(var, f'name="{key}" value="', '"'),
                confidence=0.9)

        # 3. Raw token shapes anywhere in the body.
        for kind, pattern in TOKEN_PATTERNS:
            match = pattern.search(body)
            if not match or kind in seen:
                continue
            value = match.group(0)
            left = body[max(0, match.start() - 22):match.start()]
            left = left[left.rfind('"') + 1:] if '"' in left else left
            if len(left) < 3:
                continue
            seen[kind] = CorrelationCandidate(
                name=kind, kind=kind, sample=_truncate(value), found_in=url,
                strategy="boundary",
                extractor_xml=boundary_extractor(kind, left, '"'),
                confidence=0.6)

    return sorted(seen.values(), key=lambda c: -c.confidence)


def as_markdown(candidates: List[CorrelationCandidate]) -> str:
    if not candidates:
        return "No dynamic values detected. The flow may be stateless, or the HAR did not capture response bodies."
    rows = ["| Variable | Type | Strategy | Confidence | First seen |",
            "|---|---|---|---|---|"]
    for c in candidates:
        rows.append(f"| `${{{c.name}}}` | {c.kind} | {c.strategy} | "
                    f"{c.confidence:.0%} | {_truncate(c.found_in, 50)} |")
    return "\n".join(rows)
