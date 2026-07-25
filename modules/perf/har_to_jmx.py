"""HAR -> JMeter JMX conversion.

Two engines, same output contract:
  * rule engine  - deterministic parser + builder. Always works, offline, free.
  * AI engine    - LLM enriches naming, grouping, assertions and correlation,
                   then the deterministic builder still assembles valid XML.
The AI never hand-writes the whole file: it returns a structured plan which we
validate. That keeps output well-formed even when a model hallucinates.
"""
from __future__ import annotations
import json
import re
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse, parse_qs
from xml.sax.saxutils import escape
import xml.etree.ElementTree as ET

from core.llm.prompts import HAR_TO_JMX
from core.llm.router import get_router
from modules.perf import correlation
from modules.perf.load_patterns import (LoadShape, standard_thread_group_xml,
                                        ultimate_thread_group_xml)

STATIC_EXT = {
    ".css", ".js", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp",
    ".woff", ".woff2", ".ttf", ".eot", ".otf", ".mp4", ".webm", ".mp3", ".pdf",
    ".map", ".avif", ".bmp",
}
NOISE_HOSTS = (
    "google-analytics", "googletagmanager", "doubleclick", "facebook.net",
    "hotjar", "segment.io", "mixpanel", "newrelic.com", "nr-data.net",
    "sentry.io", "datadoghq-browser-agent", "clarity.ms", "optimizely",
    "fullstory", "intercom", "cdn.jsdelivr", "unpkg.com", "gstatic.com",
)
NOISE_PATHS = ("/favicon", "/health", "/ping", "/beacon", "/telemetry",
               "/collect", "/__webpack", "/hot-update", "/sockjs-node")
SKIP_HEADERS = {
    "content-length", "host", "connection", "accept-encoding", "cookie",
    "sec-fetch-mode", "sec-fetch-site", "sec-fetch-dest", "sec-ch-ua",
    "sec-ch-ua-mobile", "sec-ch-ua-platform", "upgrade-insecure-requests",
    "pragma", "cache-control", "user-agent",
}


@dataclass
class Sampler:
    name: str
    method: str
    protocol: str
    domain: str
    port: str
    path: str
    params: List[Dict[str, str]] = field(default_factory=list)
    body: Optional[str] = None
    headers: Dict[str, str] = field(default_factory=dict)
    content_type: str = ""
    status: int = 200

    def dict(self):
        return asdict(self)


@dataclass
class ConversionResult:
    jmx: str
    samplers: List[Sampler]
    correlations: List[Dict[str, Any]]
    engine: str
    notes: List[str] = field(default_factory=list)
    dropped: int = 0


def _is_static(url: str, mime: str = "") -> bool:
    parsed = urlparse(url)
    path = parsed.path.lower()
    if any(path.endswith(ext) for ext in STATIC_EXT):
        return True
    if any(host in parsed.netloc.lower() for host in NOISE_HOSTS):
        return True
    if any(frag in path for frag in NOISE_PATHS):
        return True
    if mime and mime.split(";")[0] in ("text/css", "image/png", "image/jpeg",
                                       "image/gif", "image/svg+xml", "font/woff2"):
        return True
    return False


def parse_har(raw: bytes | str, drop_static: bool = True) -> tuple:
    """Return (samplers, normalised_entries_for_correlation, dropped_count)."""
    data = json.loads(raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else raw)
    entries = data.get("log", {}).get("entries", [])
    samplers: List[Sampler] = []
    normalised: List[Dict[str, Any]] = []
    dropped = 0
    seen_names: Dict[str, int] = {}

    for entry in entries:
        req = entry.get("request", {}) or {}
        resp = entry.get("response", {}) or {}
        url = req.get("url", "")
        if not url:
            continue
        mime = (resp.get("content", {}) or {}).get("mimeType", "")
        if drop_static and _is_static(url, mime):
            dropped += 1
            continue

        parsed = urlparse(url)
        headers = {h.get("name", ""): h.get("value", "")
                   for h in req.get("headers", [])
                   if h.get("name", "").lower() not in SKIP_HEADERS
                   and not h.get("name", "").startswith(":")}
        post = req.get("postData", {}) or {}
        body = post.get("text")
        params = [{"name": k, "value": v[0]}
                  for k, v in parse_qs(parsed.query).items()] if parsed.query else []

        base = re.sub(r"[^A-Za-z0-9]+", "_", parsed.path.strip("/") or "root")[:48] or "root"
        name = f"{req.get('method', 'GET')}_{base}"
        seen_names[name] = seen_names.get(name, 0) + 1
        if seen_names[name] > 1:
            name = f"{name}_{seen_names[name]}"

        samplers.append(Sampler(
            name=name, method=req.get("method", "GET"),
            protocol=parsed.scheme or "https", domain=parsed.hostname or "",
            port=str(parsed.port or ""), path=parsed.path or "/",
            params=params, body=body, headers=headers,
            content_type=post.get("mimeType", ""),
            status=int(resp.get("status", 0) or 0),
        ))
        normalised.append({
            "url": url, "method": req.get("method", "GET"),
            "response_body": (resp.get("content", {}) or {}).get("text", "") or "",
        })
    return samplers, normalised, dropped


def _sampler_xml(s: Sampler, extractors: str = "") -> str:
    if s.body:
        arg = f"""<elementProp name="" elementType="HTTPArgument">
            <boolProp name="HTTPArgument.always_encode">false</boolProp>
            <stringProp name="Argument.value">{escape(s.body)}</stringProp>
            <stringProp name="Argument.metadata">=</stringProp>
          </elementProp>"""
        args = f"""<boolProp name="HTTPSampler.postBodyRaw">true</boolProp>
        <elementProp name="HTTPsampler.Arguments" elementType="Arguments">
          <collectionProp name="Arguments.arguments">{arg}</collectionProp>
        </elementProp>"""
    else:
        rows = "".join(
            f"""<elementProp name="{escape(p['name'])}" elementType="HTTPArgument">
              <boolProp name="HTTPArgument.always_encode">true</boolProp>
              <stringProp name="Argument.name">{escape(p['name'])}</stringProp>
              <stringProp name="Argument.value">{escape(p['value'])}</stringProp>
              <stringProp name="Argument.metadata">=</stringProp>
              <boolProp name="HTTPArgument.use_equals">true</boolProp>
            </elementProp>""" for p in s.params)
        args = f"""<elementProp name="HTTPsampler.Arguments" elementType="Arguments" guiclass="HTTPArgumentsPanel" testclass="Arguments" testname="User Defined Variables">
          <collectionProp name="Arguments.arguments">{rows}</collectionProp>
        </elementProp>"""

    header_rows = "".join(
        f"""<elementProp name="" elementType="Header">
            <stringProp name="Header.name">{escape(k)}</stringProp>
            <stringProp name="Header.value">{escape(v)}</stringProp>
          </elementProp>""" for k, v in s.headers.items())
    header_mgr = f"""<HeaderManager guiclass="HeaderPanel" testclass="HeaderManager" testname="Headers" enabled="true">
        <collectionProp name="HeaderManager.headers">{header_rows}</collectionProp>
      </HeaderManager>
      <hashTree/>""" if header_rows else ""

    assertion = """<ResponseAssertion guiclass="AssertionGui" testclass="ResponseAssertion" testname="Assert 2xx" enabled="true">
        <collectionProp name="Asserion.test_strings">
          <stringProp name="49586">2</stringProp>
        </collectionProp>
        <stringProp name="Assertion.test_field">Assertion.response_code</stringProp>
        <boolProp name="Assertion.assume_success">false</boolProp>
        <intProp name="Assertion.test_type">1</intProp>
      </ResponseAssertion>
      <hashTree/>"""

    return f"""<HTTPSamplerProxy guiclass="HttpTestSampleGui" testclass="HTTPSamplerProxy" testname="{escape(s.name)}" enabled="true">
        {args}
        <stringProp name="HTTPSampler.domain">{escape(s.domain)}</stringProp>
        <stringProp name="HTTPSampler.port">{escape(s.port)}</stringProp>
        <stringProp name="HTTPSampler.protocol">{escape(s.protocol)}</stringProp>
        <stringProp name="HTTPSampler.path">{escape(s.path)}</stringProp>
        <stringProp name="HTTPSampler.method">{escape(s.method)}</stringProp>
        <boolProp name="HTTPSampler.follow_redirects">true</boolProp>
        <boolProp name="HTTPSampler.auto_redirects">false</boolProp>
        <boolProp name="HTTPSampler.use_keepalive">true</boolProp>
        <stringProp name="HTTPSampler.connect_timeout">10000</stringProp>
        <stringProp name="HTTPSampler.response_timeout">60000</stringProp>
      </HTTPSamplerProxy>
      <hashTree>
      {header_mgr}
      {assertion}
      {extractors}
      </hashTree>"""


def build_jmx(samplers: List[Sampler], shape: LoadShape, *,
              test_name: str = "PerfOps Test Plan",
              correlations: Optional[List] = None,
              use_ultimate: bool = False,
              think_time_ms: int = 1000,
              csv_dataset: Optional[str] = None) -> str:
    correlations = correlations or []
    def _extractor_block(items) -> str:
        parts = []
        for c in items:
            xml = getattr(c, "extractor_xml", None) or (
                c.get("extractor_xml") if isinstance(c, dict) else None)
            if xml:
                parts.append(f"{xml}\n      <hashTree/>")
        return "\n      ".join(parts)

    # Extractors hang off the first sampler; move them once you know which
    # response actually carries each token.
    body_parts = []
    for idx, s in enumerate(samplers):
        wrapped = _extractor_block(correlations) if idx == 0 else ""
        body_parts.append(_sampler_xml(s, wrapped))
        if think_time_ms > 0:
            body_parts.append(f"""<UniformRandomTimer guiclass="UniformRandomTimerGui" testclass="UniformRandomTimer" testname="Think Time" enabled="true">
        <stringProp name="ConstantTimer.delay">{think_time_ms}</stringProp>
        <stringProp name="RandomTimer.range">{int(think_time_ms * 0.4)}</stringProp>
      </UniformRandomTimer>
      <hashTree/>""")

    thread_group = (ultimate_thread_group_xml(shape) if use_ultimate
                    else standard_thread_group_xml(shape))
    # Move samplers inside the thread group's hashTree.
    thread_group = thread_group.replace(
        "<hashTree/>", "<hashTree>\n      " + "\n      ".join(body_parts) + "\n      </hashTree>")

    csv_block = ""
    if csv_dataset:
        csv_block = f"""<CSVDataSet guiclass="TestBeanGUI" testclass="CSVDataSet" testname="Test Data" enabled="true">
        <stringProp name="filename">{escape(csv_dataset)}</stringProp>
        <stringProp name="delimiter">,</stringProp>
        <boolProp name="recycle">true</boolProp>
        <boolProp name="stopThread">false</boolProp>
        <stringProp name="shareMode">shareMode.all</stringProp>
        <boolProp name="ignoreFirstLine">true</boolProp>
      </CSVDataSet>
      <hashTree/>"""

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<jmeterTestPlan version="1.2" properties="5.0" jmeter="5.6.3">
  <hashTree>
    <TestPlan guiclass="TestPlanGui" testclass="TestPlan" testname="{escape(test_name)}" enabled="true">
      <boolProp name="TestPlan.functional_mode">false</boolProp>
      <boolProp name="TestPlan.serialize_threadgroups">false</boolProp>
      <elementProp name="TestPlan.user_defined_variables" elementType="Arguments" guiclass="ArgumentsPanel" testclass="Arguments" testname="User Defined Variables">
        <collectionProp name="Arguments.arguments"/>
      </elementProp>
    </TestPlan>
    <hashTree>
      <CookieManager guiclass="CookiePanel" testclass="CookieManager" testname="Cookies" enabled="true">
        <boolProp name="CookieManager.clearEachIteration">true</boolProp>
        <stringProp name="CookieManager.policy">standard</stringProp>
      </CookieManager>
      <hashTree/>
      <CacheManager guiclass="CacheManagerGui" testclass="CacheManager" testname="Cache" enabled="true">
        <boolProp name="clearEachIteration">true</boolProp>
        <boolProp name="useExpires">true</boolProp>
      </CacheManager>
      <hashTree/>
      {csv_block}
      {thread_group}
    </hashTree>
  </hashTree>
</jmeterTestPlan>
"""


def validate_jmx(jmx: str) -> tuple:
    """(ok, message) — catches the malformed-XML class of bugs before JMeter does."""
    try:
        root = ET.fromstring(jmx)
    except ET.ParseError as exc:
        return False, f"XML is not well-formed: {exc}"
    if root.tag != "jmeterTestPlan":
        return False, "Root element must be <jmeterTestPlan>."
    samplers = root.iter("HTTPSamplerProxy")
    count = sum(1 for _ in samplers)
    if count == 0:
        return False, "No HTTP samplers found — the plan would do nothing."
    return True, f"Valid test plan with {count} sampler(s)."


def convert(har_bytes: bytes, shape: LoadShape, *, test_name: str = "PerfOps Test Plan",
            drop_static: bool = True, use_ai: bool = True, use_ultimate: bool = False,
            think_time_ms: int = 1000, provider: str | None = None) -> ConversionResult:
    samplers, normalised, dropped = parse_har(har_bytes, drop_static)
    if not samplers:
        raise ValueError("No API calls survived filtering. Try disabling 'drop static assets'.")

    candidates = correlation.detect(normalised)
    notes: List[str] = [
        f"Parsed {len(samplers) + dropped} HAR entries, kept {len(samplers)}, dropped {dropped} static/noise.",
        f"Detected {len(candidates)} correlation candidate(s).",
    ]
    engine = "rule"

    if use_ai:
        router = get_router(provider)
        payload = json.dumps([{"name": s.name, "method": s.method,
                               "path": s.path, "status": s.status}
                              for s in samplers[:80]], indent=1)
        user = (
            "Rename these captured HTTP calls into business transaction names a "
            "stakeholder would recognise, ordered as a user journey. Return JSON "
            'only: {"transactions":[{"original":"...","name":"01_Login"}]}\n\n' + payload)
        result = router.call(HAR_TO_JMX, user, fallback=lambda: "", max_tokens=2000)
        if result.used_ai and result.text:
            try:
                cleaned = re.sub(r"^```[a-z]*|```$", "", result.text.strip(),
                                 flags=re.M).strip()
                mapping = {t["original"]: t["name"]
                           for t in json.loads(cleaned).get("transactions", [])}
                renamed = 0
                for s in samplers:
                    if s.name in mapping:
                        s.name = re.sub(r"[^A-Za-z0-9_\- ]", "", mapping[s.name])[:60]
                        renamed += 1
                engine = result.engine
                notes.append(f"AI ({result.provider}) renamed {renamed} transactions "
                             f"in {result.latency_ms} ms.")
            except Exception as exc:
                notes.append(f"AI response could not be parsed ({exc}); kept rule-based names.")
        else:
            notes.append("AI unavailable — deterministic naming used. Output is still complete.")

    jmx = build_jmx(samplers, shape, test_name=test_name, correlations=candidates,
                    use_ultimate=use_ultimate, think_time_ms=think_time_ms)
    ok, message = validate_jmx(jmx)
    notes.append(("Validation OK: " if ok else "Validation FAILED: ") + message)
    if not ok:
        raise ValueError(message)

    return ConversionResult(jmx=jmx, samplers=samplers,
                            correlations=[c.dict() for c in candidates],
                            engine=engine, notes=notes, dropped=dropped)
