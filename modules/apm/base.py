"""Vendor-neutral APM connector contract.

Every connector implements the same three methods so the analysis layer never
learns a vendor's name. Adding New Relic, Splunk or anything else means writing
one adapter — nothing downstream changes.
"""
from __future__ import annotations
import os
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class Field:
    key: str
    label: str
    secret: bool = False
    required: bool = True
    default: str = ""
    help: str = ""


@dataclass
class MetricSeries:
    name: str
    unit: str
    points: List[Tuple[str, float]] = field(default_factory=list)

    @property
    def avg(self) -> float:
        vals = [v for _, v in self.points if v is not None]
        return round(sum(vals) / len(vals), 2) if vals else 0.0

    @property
    def peak(self) -> float:
        vals = [v for _, v in self.points if v is not None]
        return round(max(vals), 2) if vals else 0.0


@dataclass
class APMSnapshot:
    vendor: str
    ok: bool
    window_minutes: int
    metrics: List[MetricSeries] = field(default_factory=list)
    problems: List[Dict[str, Any]] = field(default_factory=list)
    top_endpoints: List[Dict[str, Any]] = field(default_factory=list)
    message: str = ""

    def dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["metrics"] = [{"name": m.name, "unit": m.unit, "avg": m.avg,
                         "peak": m.peak, "points": len(m.points)} for m in self.metrics]
        return d

    def as_context(self) -> str:
        """Compact text handed to the AI or rule engine alongside test results."""
        if not self.ok:
            return f"{self.vendor}: unavailable ({self.message})"
        lines = [f"{self.vendor} — last {self.window_minutes} min"]
        for m in self.metrics:
            lines.append(f"  {m.name}: avg {m.avg}{m.unit}, peak {m.peak}{m.unit}")
        for p in self.problems[:8]:
            lines.append(f"  PROBLEM [{p.get('severity','?')}] {p.get('title','')}")
        for e in self.top_endpoints[:8]:
            lines.append(f"  ENDPOINT {e.get('name','')}: p95 {e.get('p95','?')}ms, "
                         f"{e.get('errors','?')} errors")
        return "\n".join(lines)


def resolve_ssl_verify() -> Any:
    """Honour a corporate CA bundle if one is configured; never hard-fail on TLS."""
    for var in ("REQUESTS_CA_BUNDLE", "SSL_CERT_FILE", "CURL_CA_BUNDLE"):
        path = os.getenv(var)
        if path and os.path.exists(path):
            return path
    if os.getenv("APM_INSECURE_SSL") == "1":
        return False
    return True


class APMConnector:
    vendor = "generic"
    docs_url = ""

    def __init__(self, creds: Optional[Dict[str, str]] = None):
        self.creds = creds or {}

    @classmethod
    def field_spec(cls) -> List[Field]:
        raise NotImplementedError

    def test_connection(self) -> Tuple[bool, str]:
        raise NotImplementedError

    def fetch(self, window_minutes: int = 60,
              service: str = "") -> APMSnapshot:
        raise NotImplementedError

    # -- shared helpers -------------------------------------------------
    def _requests(self):
        try:
            import requests
        except ImportError as exc:
            raise RuntimeError("pip install requests") from exc
        return requests

    def _get(self, url: str, headers: Dict[str, str], params=None, timeout=30):
        requests = self._requests()
        return requests.get(url, headers=headers, params=params, timeout=timeout,
                            verify=resolve_ssl_verify())

    def _post(self, url: str, headers: Dict[str, str], json=None, timeout=30):
        requests = self._requests()
        return requests.post(url, headers=headers, json=json, timeout=timeout,
                             verify=resolve_ssl_verify())

    def missing_fields(self) -> List[str]:
        return [f.label for f in self.field_spec()
                if f.required and not self.creds.get(f.key)]
