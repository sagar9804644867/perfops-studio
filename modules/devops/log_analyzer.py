"""Log triage: cluster errors, spot spikes, surface the signal.

Rule-based clustering (no ML dependency): normalise volatile tokens, then group.
Works on JMeter logs, application logs, Kubernetes logs, nginx access logs.
"""
from __future__ import annotations
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

LEVEL_RE = re.compile(r"\b(TRACE|DEBUG|INFO|WARN(?:ING)?|ERROR|SEVERE|FATAL|CRITICAL)\b", re.I)
TIMESTAMP_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?")
NORMALISE = [
    (re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"), "<UUID>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b"), "<IP>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b"), "<HEX>"),
    (re.compile(r"\b\d{10,}\b"), "<EPOCH>"),
    (re.compile(r"\b\d+(?:\.\d+)?(ms|s|MB|GB|KB)\b"), r"<NUM>\1"),
    (re.compile(r"\b\d+\b"), "<N>"),
    (re.compile(r"'[^']{1,80}'"), "'<STR>'"),
    (re.compile(r'"[^"]{1,80}"'), '"<STR>"'),
    (re.compile(r"/[\w\-./]{6,}"), "<PATH>"),
]

KNOWN_SIGNATURES = [
    ("Connection pool exhausted", r"(pool.*exhaust|no available connection|connection is not available|HikariPool|connection timed out waiting|too many connections)",
     ["Raise max pool size, but first confirm connections are being returned",
      "Look for missing try-with-resources / unclosed sessions",
      "Check whether pool size is below the concurrency you are driving"]),
    ("Out of memory", r"(OutOfMemoryError|java heap space|Cannot allocate memory|OOMKilled)",
     ["Capture a heap dump at the failure point",
      "Check container memory limits vs JVM max heap (-Xmx must sit below the cgroup limit)",
      "Look for unbounded caches or accumulating collections"]),
    ("GC pressure", r"(Full GC|GC overhead limit|pause.*\d{3,}\s?ms)",
     ["Correlate GC pauses against p99 latency spikes",
      "Consider G1/ZGC tuning or a larger young generation"]),
    ("Socket / connection reset", r"(Connection reset|Broken pipe|ECONNRESET|SocketException)",
     ["Check keep-alive settings and idle timeouts on the LB",
      "Verify the injector is not exhausting ephemeral ports"]),
    ("Timeout", r"(timed? ?out|ReadTimeout|SocketTimeout|context deadline exceeded|504)",
     ["Identify which downstream hop is slow, not just where the timeout fired",
      "Check whether the timeout is shorter than the p99 of the dependency"]),
    ("TLS / certificate", r"(SSLHandshake|PKIX|certificate.*(expired|unknown)|handshake_failure)",
     ["Verify the trust store contains the intermediate CA",
      "Check certificate expiry and SNI configuration"]),
    ("Rate limited", r"(429|rate ?limit|too many requests|throttl)",
     ["Confirm whether the limiter is the app, an API gateway or a WAF",
      "Request an allowlist for the load injector, or reduce arrival rate"]),
    ("DNS resolution", r"(UnknownHostException|Name or service not known|EAI_AGAIN|no such host)",
     ["Check DNS TTL and resolver capacity — high VU counts can flood DNS",
      "Consider pre-resolving hosts or using an IP with a Host header"]),
    ("Auth failure", r"(401|403|Unauthorized|Forbidden|invalid.?token|token.*expired)",
     ["Almost always a correlation bug: the token is stale or was never extracted",
      "Verify the extractor matched and the variable is used in later requests"]),
    ("Deadlock / lock wait", r"(deadlock|lock wait timeout|LockTimeout)",
     ["Capture the blocking query and the lock graph at peak",
      "Look for long transactions holding locks across external calls"]),
    ("Disk / IO", r"(No space left|disk.*full|Too many open files|EMFILE)",
     ["Check ulimit -n on the injector and the app host",
      "Rotate or redirect verbose logging away from the hot path"]),
]


@dataclass
class LogCluster:
    signature: str
    count: int
    level: str
    example: str
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None
    matched_issue: Optional[str] = None
    remediation: List[str] = field(default_factory=list)

    def dict(self):
        return asdict(self)


def normalise(line: str) -> str:
    out = TIMESTAMP_RE.sub("<TS>", line)
    for pattern, repl in NORMALISE:
        out = pattern.sub(repl, out)
    return out.strip()[:220]


def analyse(text: str, min_level: str = "WARN",
            max_clusters: int = 30) -> Dict[str, Any]:
    order = {"TRACE": 0, "DEBUG": 1, "INFO": 2, "WARN": 3, "WARNING": 3,
             "ERROR": 4, "SEVERE": 4, "FATAL": 5, "CRITICAL": 5}
    floor = order.get(min_level.upper(), 3)

    lines = [l for l in text.splitlines() if l.strip()]
    level_counts: Counter = Counter()
    buckets: Dict[str, List[str]] = defaultdict(list)
    timestamps: Dict[str, List[str]] = defaultdict(list)
    kept_levels: Dict[str, str] = {}

    for line in lines:
        match = LEVEL_RE.search(line)
        level = (match.group(1).upper() if match else "INFO")
        level = "WARN" if level == "WARNING" else level
        level_counts[level] += 1
        if order.get(level, 2) < floor:
            continue
        sig = normalise(line)
        buckets[sig].append(line)
        kept_levels[sig] = level
        ts = TIMESTAMP_RE.search(line)
        if ts:
            timestamps[sig].append(ts.group(0))

    clusters: List[LogCluster] = []
    for sig, entries in sorted(buckets.items(), key=lambda kv: -len(kv[1]))[:max_clusters]:
        matched, remediation = None, []
        for name, pattern, fixes in KNOWN_SIGNATURES:
            if re.search(pattern, entries[0], re.I):
                matched, remediation = name, fixes
                break
        stamps = sorted(timestamps.get(sig, []))
        clusters.append(LogCluster(
            signature=sig, count=len(entries), level=kept_levels.get(sig, "INFO"),
            example=entries[0][:400],
            first_seen=stamps[0] if stamps else None,
            last_seen=stamps[-1] if stamps else None,
            matched_issue=matched, remediation=remediation))

    identified = [c for c in clusters if c.matched_issue]
    return {
        "total_lines": len(lines),
        "level_counts": dict(level_counts),
        "clusters": [c.dict() for c in clusters],
        "known_issues": [c.dict() for c in identified],
        "noise_ratio": round(len(buckets) / max(len(lines), 1), 4),
        "summary": _summary(len(lines), level_counts, clusters, identified),
    }


def _summary(total, level_counts, clusters, identified) -> str:
    lines = [f"Parsed {total:,} log lines.",
             "Levels: " + ", ".join(f"{k}={v:,}" for k, v in level_counts.most_common()),
             f"Grouped into {len(clusters)} distinct signature(s)."]
    if identified:
        lines.append("")
        lines.append("Recognised failure patterns:")
        for c in identified[:10]:
            lines.append(f"  [{c.count:>5}x] {c.matched_issue}")
            for fix in c.remediation[:2]:
                lines.append(f"          - {fix}")
    elif clusters:
        lines.append("")
        lines.append("No known pattern matched. Highest-volume signatures:")
        for c in clusters[:5]:
            lines.append(f"  [{c.count:>5}x] {c.signature[:110]}")
    return "\n".join(lines)
