"""Concrete APM adapters. Each one degrades to a clear message, never a crash."""
from __future__ import annotations
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple

from modules.apm.base import APMConnector, APMSnapshot, Field, MetricSeries


def _iso(dt: datetime) -> str:
    return dt.replace(tzinfo=timezone.utc).isoformat()


class DatadogConnector(APMConnector):
    vendor = "Datadog"
    docs_url = "https://docs.datadoghq.com/api/latest/"

    @classmethod
    def field_spec(cls) -> List[Field]:
        return [
            Field("api_key", "API Key", secret=True),
            Field("app_key", "Application Key", secret=True),
            Field("site", "Site", required=False, default="datadoghq.com",
                  help="datadoghq.com, datadoghq.eu, us3.datadoghq.com, ap1.datadoghq.com"),
            Field("service", "Service name", required=False,
                  help="Used to scope APM queries"),
        ]

    def _base(self) -> str:
        return f"https://api.{self.creds.get('site') or 'datadoghq.com'}"

    def _headers(self) -> Dict[str, str]:
        return {"DD-API-KEY": self.creds.get("api_key", ""),
                "DD-APPLICATION-KEY": self.creds.get("app_key", ""),
                "Content-Type": "application/json"}

    def test_connection(self) -> Tuple[bool, str]:
        missing = self.missing_fields()
        if missing:
            return False, "Missing: " + ", ".join(missing)
        try:
            resp = self._get(f"{self._base()}/api/v1/validate", self._headers())
        except Exception as exc:
            return False, f"Network error: {exc}"
        if resp.status_code == 200:
            return True, f"Connected to {self.creds.get('site','datadoghq.com')}"
        if resp.status_code == 403:
            # Wrong-site is the single most common Datadog mistake.
            for site in ("datadoghq.com", "datadoghq.eu", "us3.datadoghq.com",
                         "us5.datadoghq.com", "ap1.datadoghq.com"):
                try:
                    probe = self._get(f"https://api.{site}/api/v1/validate", self._headers())
                    if probe.status_code == 200:
                        return False, f"403 on this site — your keys belong to '{site}'."
                except Exception:
                    continue
            return False, "403 Forbidden — check the API and Application keys."
        return False, f"HTTP {resp.status_code}: {resp.text[:180]}"

    def fetch(self, window_minutes: int = 60, service: str = "") -> APMSnapshot:
        ok, message = self.test_connection()
        if not ok:
            return APMSnapshot(self.vendor, False, window_minutes, message=message)
        service = service or self.creds.get("service", "")
        now = int(time.time())
        start = now - window_minutes * 60
        queries = {
            "CPU": ("avg:system.cpu.user{*}", "%"),
            "Memory used": ("avg:system.mem.used{*}", "B"),
            "APM p95 latency": (
                f"p95:trace.http.request.duration{{service:{service}}}" if service
                else "p95:trace.http.request.duration{*}", "s"),
            "APM error rate": (
                f"sum:trace.http.request.errors{{service:{service}}}.as_rate()" if service
                else "sum:trace.http.request.errors{*}.as_rate()", "/s"),
        }
        metrics: List[MetricSeries] = []
        for name, (query, unit) in queries.items():
            try:
                resp = self._get(f"{self._base()}/api/v1/query", self._headers(),
                                 params={"from": start, "to": now, "query": query})
                series = resp.json().get("series") or []
                points = [(datetime.utcfromtimestamp(p[0] / 1000).isoformat(), float(p[1]))
                          for s in series[:1] for p in s.get("pointlist", [])
                          if p[1] is not None]
                if points:
                    metrics.append(MetricSeries(name, unit, points))
            except Exception:
                continue
        problems: List[Dict[str, Any]] = []
        try:
            resp = self._get(f"{self._base()}/api/v1/monitor", self._headers(),
                             params={"group_states": "alert"})
            for mon in (resp.json() or [])[:20]:
                if mon.get("overall_state") in ("Alert", "Warn"):
                    problems.append({"severity": mon.get("overall_state"),
                                     "title": mon.get("name", "")})
        except Exception:
            pass
        return APMSnapshot(self.vendor, True, window_minutes, metrics, problems,
                           message="ok")


class DynatraceConnector(APMConnector):
    vendor = "Dynatrace"
    docs_url = "https://docs.dynatrace.com/docs/dynatrace-api"

    @classmethod
    def field_spec(cls) -> List[Field]:
        return [
            Field("base_url", "Environment URL",
                  help="https://<env>.live.dynatrace.com"),
            Field("api_token", "API Token", secret=True,
                  help="Needs metrics.read and problems.read scopes"),
            Field("entity", "Entity selector", required=False,
                  default="type(HOST)"),
        ]

    def _headers(self):
        return {"Authorization": f"Api-Token {self.creds.get('api_token','')}"}

    def test_connection(self) -> Tuple[bool, str]:
        missing = self.missing_fields()
        if missing:
            return False, "Missing: " + ", ".join(missing)
        url = self.creds["base_url"].rstrip("/") + "/api/v2/metrics"
        try:
            resp = self._get(url, self._headers(), params={"pageSize": 1})
        except Exception as exc:
            return False, f"Network error: {exc}"
        return ((True, "Connected") if resp.status_code == 200
                else (False, f"HTTP {resp.status_code}: {resp.text[:180]}"))

    def fetch(self, window_minutes: int = 60, service: str = "") -> APMSnapshot:
        ok, message = self.test_connection()
        if not ok:
            return APMSnapshot(self.vendor, False, window_minutes, message=message)
        base = self.creds["base_url"].rstrip("/")
        selectors = {
            "CPU": ("builtin:host.cpu.usage", "%"),
            "Memory": ("builtin:host.mem.usage", "%"),
            "Service response time": ("builtin:service.response.time", "µs"),
            "Service failures": ("builtin:service.errors.total.rate", "%"),
        }
        metrics: List[MetricSeries] = []
        for name, (selector, unit) in selectors.items():
            try:
                resp = self._get(f"{base}/api/v2/metrics/query", self._headers(),
                                 params={"metricSelector": selector,
                                         "from": f"now-{window_minutes}m",
                                         "resolution": "1m"})
                for result in resp.json().get("result", [])[:1]:
                    for data in result.get("data", [])[:1]:
                        pts = [(datetime.utcfromtimestamp(t / 1000).isoformat(), float(v))
                               for t, v in zip(data.get("timestamps", []),
                                               data.get("values", [])) if v is not None]
                        if pts:
                            metrics.append(MetricSeries(name, unit, pts))
            except Exception:
                continue
        problems = []
        try:
            resp = self._get(f"{base}/api/v2/problems", self._headers(),
                             params={"from": f"now-{window_minutes}m"})
            for p in resp.json().get("problems", [])[:20]:
                problems.append({"severity": p.get("severityLevel", "?"),
                                 "title": p.get("title", "")})
        except Exception:
            pass
        return APMSnapshot(self.vendor, True, window_minutes, metrics, problems, message="ok")


class NewRelicConnector(APMConnector):
    vendor = "New Relic"
    docs_url = "https://docs.newrelic.com/docs/apis/nerdgraph/"

    @classmethod
    def field_spec(cls) -> List[Field]:
        return [
            Field("api_key", "User API Key", secret=True),
            Field("account_id", "Account ID"),
            Field("region", "Region", required=False, default="US", help="US or EU"),
            Field("app_name", "Application name", required=False),
        ]

    def _endpoint(self) -> str:
        return ("https://api.eu.newrelic.com/graphql"
                if (self.creds.get("region", "US").upper() == "EU")
                else "https://api.newrelic.com/graphql")

    def _nrql(self, query: str):
        gql = {"query": """{ actor { account(id: %s) { nrql(query: "%s") {
                 results } } } }""" % (self.creds.get("account_id", "0"),
                                       query.replace('"', '\\"'))}
        return self._post(self._endpoint(),
                          {"API-Key": self.creds.get("api_key", ""),
                           "Content-Type": "application/json"}, json=gql)

    def test_connection(self) -> Tuple[bool, str]:
        missing = self.missing_fields()
        if missing:
            return False, "Missing: " + ", ".join(missing)
        try:
            resp = self._nrql("SELECT count(*) FROM Transaction SINCE 5 minutes ago")
        except Exception as exc:
            return False, f"Network error: {exc}"
        if resp.status_code != 200:
            return False, f"HTTP {resp.status_code}: {resp.text[:180]}"
        if "errors" in resp.json():
            return False, str(resp.json()["errors"])[:180]
        return True, "Connected"

    def fetch(self, window_minutes: int = 60, service: str = "") -> APMSnapshot:
        ok, message = self.test_connection()
        if not ok:
            return APMSnapshot(self.vendor, False, window_minutes, message=message)
        app = service or self.creds.get("app_name", "")
        where = f"WHERE appName = '{app}'" if app else ""
        metrics, endpoints = [], []
        try:
            resp = self._nrql(
                f"SELECT percentile(duration, 95) FROM Transaction {where} "
                f"SINCE {window_minutes} minutes ago TIMESERIES 1 minute")
            rows = resp.json()["data"]["actor"]["account"]["nrql"]["results"]
            pts = [(datetime.utcfromtimestamp(r["beginTimeSeconds"]).isoformat(),
                    float(list(r["percentile.duration"].values())[0]) * 1000)
                   for r in rows if r.get("percentile.duration")]
            if pts:
                metrics.append(MetricSeries("p95 duration", "ms", pts))
        except Exception:
            pass
        try:
            resp = self._nrql(
                f"SELECT percentile(duration,95) AS p95, count(*) AS n FROM Transaction "
                f"{where} FACET name SINCE {window_minutes} minutes ago LIMIT 10")
            for r in resp.json()["data"]["actor"]["account"]["nrql"]["results"]:
                endpoints.append({"name": r.get("name", "?"),
                                  "p95": round(float(r.get("p95", 0)) * 1000, 1),
                                  "errors": 0})
        except Exception:
            pass
        return APMSnapshot(self.vendor, True, window_minutes, metrics,
                           top_endpoints=endpoints, message="ok")


class PrometheusConnector(APMConnector):
    """Open-source path — no vendor account needed. Works with Grafana Mimir/Thanos."""
    vendor = "Prometheus"
    docs_url = "https://prometheus.io/docs/prometheus/latest/querying/api/"

    @classmethod
    def field_spec(cls) -> List[Field]:
        return [
            Field("base_url", "Prometheus URL", default="http://localhost:9090"),
            Field("bearer_token", "Bearer token", secret=True, required=False),
            Field("cpu_query", "CPU query", required=False,
                  default='100 - (avg by(instance)(rate(node_cpu_seconds_total{mode="idle"}[1m])) * 100)'),
            Field("mem_query", "Memory query", required=False,
                  default='100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)'),
        ]

    def _headers(self):
        token = self.creds.get("bearer_token")
        return {"Authorization": f"Bearer {token}"} if token else {}

    def test_connection(self) -> Tuple[bool, str]:
        if not self.creds.get("base_url"):
            return False, "Missing: Prometheus URL"
        try:
            resp = self._get(self.creds["base_url"].rstrip("/") + "/-/healthy",
                             self._headers(), timeout=10)
            if resp.status_code < 400:
                return True, "Connected"
            resp = self._get(self.creds["base_url"].rstrip("/") + "/api/v1/status/config",
                             self._headers(), timeout=10)
            return ((True, "Connected") if resp.status_code == 200
                    else (False, f"HTTP {resp.status_code}"))
        except Exception as exc:
            return False, f"Network error: {exc}"

    def fetch(self, window_minutes: int = 60, service: str = "") -> APMSnapshot:
        ok, message = self.test_connection()
        if not ok:
            return APMSnapshot(self.vendor, False, window_minutes, message=message)
        base = self.creds["base_url"].rstrip("/")
        end = int(time.time())
        start = end - window_minutes * 60
        wanted = {"CPU": (self.creds.get("cpu_query"), "%"),
                  "Memory": (self.creds.get("mem_query"), "%")}
        metrics = []
        for name, (query, unit) in wanted.items():
            if not query:
                continue
            try:
                resp = self._get(f"{base}/api/v1/query_range", self._headers(),
                                 params={"query": query, "start": start,
                                         "end": end, "step": "60s"})
                for series in resp.json().get("data", {}).get("result", [])[:1]:
                    pts = [(datetime.utcfromtimestamp(float(t)).isoformat(), float(v))
                           for t, v in series.get("values", [])]
                    if pts:
                        metrics.append(MetricSeries(name, unit, pts))
            except Exception:
                continue
        return APMSnapshot(self.vendor, True, window_minutes, metrics, message="ok")


class AppDynamicsConnector(APMConnector):
    vendor = "AppDynamics"
    docs_url = "https://docs.appdynamics.com/appd/latest/en/extend-appdynamics/appdynamics-apis"

    @classmethod
    def field_spec(cls) -> List[Field]:
        return [
            Field("controller_url", "Controller URL",
                  help="https://<account>.saas.appdynamics.com"),
            Field("account", "Account name"),
            Field("username", "API user"),
            Field("password", "Password", secret=True),
            Field("application", "Application name"),
        ]

    def test_connection(self) -> Tuple[bool, str]:
        missing = self.missing_fields()
        if missing:
            return False, "Missing: " + ", ".join(missing)
        try:
            requests = self._requests()
            from modules.apm.base import resolve_ssl_verify
            url = self.creds["controller_url"].rstrip("/") + \
                "/controller/rest/applications?output=JSON"
            resp = requests.get(url, timeout=30, verify=resolve_ssl_verify(),
                                auth=(f"{self.creds['username']}@{self.creds['account']}",
                                      self.creds["password"]))
        except Exception as exc:
            return False, f"Network error: {exc}"
        return ((True, "Connected") if resp.status_code == 200
                else (False, f"HTTP {resp.status_code}: {resp.text[:180]}"))

    def fetch(self, window_minutes: int = 60, service: str = "") -> APMSnapshot:
        ok, message = self.test_connection()
        if not ok:
            return APMSnapshot(self.vendor, False, window_minutes, message=message)
        requests = self._requests()
        from modules.apm.base import resolve_ssl_verify
        app = service or self.creds.get("application", "")
        base = self.creds["controller_url"].rstrip("/")
        auth = (f"{self.creds['username']}@{self.creds['account']}", self.creds["password"])
        metrics = []
        wanted = {
            "Average response time": (
                "Overall Application Performance|Average Response Time (ms)", "ms"),
            "Calls per minute": ("Overall Application Performance|Calls per Minute", "/min"),
            "Errors per minute": ("Overall Application Performance|Errors per Minute", "/min"),
        }
        for name, (path, unit) in wanted.items():
            try:
                resp = requests.get(
                    f"{base}/controller/rest/applications/{app}/metric-data",
                    params={"metric-path": path, "time-range-type": "BEFORE_NOW",
                            "duration-in-mins": window_minutes,
                            "rollup": "false", "output": "JSON"},
                    auth=auth, timeout=30, verify=resolve_ssl_verify())
                for block in resp.json()[:1]:
                    pts = [(datetime.utcfromtimestamp(v["startTimeInMillis"] / 1000).isoformat(),
                            float(v["value"])) for v in block.get("metricValues", [])]
                    if pts:
                        metrics.append(MetricSeries(name, unit, pts))
            except Exception:
                continue
        return APMSnapshot(self.vendor, True, window_minutes, metrics, message="ok")


class GrafanaCSVConnector(APMConnector):
    """Offline path: paste an exported Grafana/InfluxDB CSV, no credentials at all."""
    vendor = "Grafana CSV"

    @classmethod
    def field_spec(cls) -> List[Field]:
        return [Field("csv_text", "Exported CSV", required=False,
                      help="Paste a Grafana panel CSV export")]

    def test_connection(self) -> Tuple[bool, str]:
        return (True, "Offline mode — paste a CSV export")

    def fetch(self, window_minutes: int = 60, service: str = "") -> APMSnapshot:
        import io
        import pandas as pd
        text = self.creds.get("csv_text", "")
        if not text.strip():
            return APMSnapshot(self.vendor, False, window_minutes, message="No CSV supplied")
        try:
            df = pd.read_csv(io.StringIO(text))
        except Exception as exc:
            return APMSnapshot(self.vendor, False, window_minutes, message=f"Parse error: {exc}")
        time_col = next((c for c in df.columns
                         if c.lower() in ("time", "timestamp", "_time", "date")), df.columns[0])
        metrics = []
        for col in df.columns:
            if col == time_col:
                continue
            values = pd.to_numeric(df[col], errors="coerce")
            pts = [(str(t), float(v)) for t, v in zip(df[time_col], values)
                   if v == v]
            if pts:
                metrics.append(MetricSeries(col, "", pts))
        return APMSnapshot(self.vendor, True, window_minutes, metrics, message="ok")


REGISTRY = {
    "datadog": DatadogConnector,
    "dynatrace": DynatraceConnector,
    "newrelic": NewRelicConnector,
    "appdynamics": AppDynamicsConnector,
    "prometheus": PrometheusConnector,
    "grafana_csv": GrafanaCSVConnector,
}


def get(vendor: str, creds: Dict[str, str]) -> APMConnector:
    cls = REGISTRY.get(vendor)
    if cls is None:
        raise ValueError(f"Unknown APM vendor '{vendor}'. "
                         f"Available: {', '.join(REGISTRY)}")
    return cls(creds)
