"""JTL / CSV results analyser — the core of the suite.

Handles JMeter CSV JTL, Gatling-style exports and generic CSVs with a
label/elapsed/success shape. Produces a normalised Analysis object that every
downstream consumer (reports, quality gate, AI narrative, comparator) uses.
"""
from __future__ import annotations
import io
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

# Column aliases seen across JMeter versions and other tools.
ALIASES = {
    "timeStamp": ["timestamp", "timeStamp", "time", "ts", "start"],
    "elapsed": ["elapsed", "responseTime", "response_time", "duration", "latency_ms"],
    "label": ["label", "name", "request", "transaction", "sampler"],
    "success": ["success", "successful", "ok", "status"],
    "responseCode": ["responseCode", "response_code", "code", "status_code"],
    "Latency": ["Latency", "latency", "firstByte", "ttfb"],
    "Connect": ["Connect", "connect", "connect_time"],
    "bytes": ["bytes", "responseBytes", "size"],
    "allThreads": ["allThreads", "grpThreads", "threads", "vu", "users"],
    "failureMessage": ["failureMessage", "responseMessage", "error", "message"],
}

DEFAULT_SLA = {
    "p90_ms": 2000.0, "p95_ms": 3000.0, "p99_ms": 5000.0,
    "avg_ms": 1500.0, "error_rate_pct": 1.0, "min_throughput_tps": 0.0,
}


@dataclass
class TransactionStat:
    label: str
    samples: int
    errors: int
    error_rate: float
    avg: float
    median: float
    p90: float
    p95: float
    p99: float
    min: float
    max: float
    stddev: float
    throughput_tps: float
    verdict: str = "PASS"

    def dict(self):
        return asdict(self)


@dataclass
class Analysis:
    source: str
    total_samples: int
    total_errors: int
    error_rate: float
    duration_s: float
    throughput_tps: float
    avg: float
    median: float
    p90: float
    p95: float
    p99: float
    max: float
    min: float
    stddev: float
    apdex: float
    peak_users: int
    sla: Dict[str, float]
    verdict: str
    transactions: List[TransactionStat] = field(default_factory=list)
    error_breakdown: List[Dict[str, Any]] = field(default_factory=list)
    timeline: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["transactions"] = [t.dict() if hasattr(t, "dict") else t
                             for t in self.transactions]
        return d

    def rule_context(self) -> Dict[str, float]:
        """Flat dict fed to the rule engine."""
        slowest = max(self.transactions, key=lambda t: t.p95, default=None)
        return {
            "avg": self.avg, "median": self.median, "p90": self.p90,
            "p95": self.p95, "p99": self.p99, "max": self.max, "min": self.min,
            "stddev": self.stddev, "error_rate": self.error_rate,
            "throughput": self.throughput_tps, "samples": float(self.total_samples),
            "duration": self.duration_s, "apdex": self.apdex,
            "peak_users": float(self.peak_users),
            "p99_p50_ratio": (self.p99 / self.median) if self.median else 0.0,
            "max_avg_ratio": (self.max / self.avg) if self.avg else 0.0,
            "slowest_txn_p95": slowest.p95 if slowest else 0.0,
            "failing_txns": float(sum(1 for t in self.transactions if t.verdict == "FAIL")),
            "sla_p90": self.sla["p90_ms"], "sla_p95": self.sla["p95_ms"],
            "sla_p99": self.sla["p99_ms"], "sla_avg": self.sla["avg_ms"],
            "sla_error_rate": self.sla["error_rate_pct"],
            "sla_throughput": self.sla["min_throughput_tps"],
        }

    def summary_text(self) -> str:
        lines = [
            f"Verdict: {self.verdict}",
            f"Samples: {self.total_samples:,} over {self.duration_s:.0f}s "
            f"({self.throughput_tps:.2f} TPS, peak {self.peak_users} users)",
            f"Response time ms - avg {self.avg:.0f} | p50 {self.median:.0f} | "
            f"p90 {self.p90:.0f} | p95 {self.p95:.0f} | p99 {self.p99:.0f} | max {self.max:.0f}",
            f"Errors: {self.total_errors:,} ({self.error_rate:.2f}%)",
            f"Apdex (T={self.sla['p90_ms']/1000:.1f}s): {self.apdex:.3f}",
            "",
            "Per-transaction p95 (slowest first):",
        ]
        for t in sorted(self.transactions, key=lambda x: x.p95, reverse=True)[:15]:
            lines.append(f"  {t.verdict:4} {t.label[:48]:48} n={t.samples:<6} "
                         f"p95={t.p95:7.0f}ms err={t.error_rate:5.2f}%")
        if self.error_breakdown:
            lines.append("")
            lines.append("Top errors:")
            for e in self.error_breakdown[:8]:
                lines.append(f"  {e['count']:>6} x [{e['code']}] {str(e['message'])[:70]}")
        return "\n".join(lines)


def _resolve_columns(df: pd.DataFrame) -> Dict[str, str]:
    lower = {c.lower().strip(): c for c in df.columns}
    found = {}
    for canonical, options in ALIASES.items():
        for opt in options:
            if opt.lower() in lower:
                found[canonical] = lower[opt.lower()]
                break
    return found


def _to_bool_success(series: pd.Series) -> pd.Series:
    if series.dtype == bool:
        return series
    s = series.astype(str).str.strip().str.lower()
    return s.isin(["true", "1", "yes", "ok", "pass", "success", "200"])


def load_dataframe(data, filename: str = "results.jtl") -> pd.DataFrame:
    """Accepts a path, bytes, or file-like object."""
    if isinstance(data, (bytes, bytearray)):
        buf: Any = io.BytesIO(data)
    else:
        buf = data
    if str(filename).lower().endswith(".xml"):
        raise ValueError(
            "XML JTL is not supported — rerun JMeter with CSV output "
            "(jmeter.save.saveservice.output_format=csv). CSV is smaller and faster."
        )
    df = pd.read_csv(buf, low_memory=False, on_bad_lines="skip")
    if df.empty:
        raise ValueError("The results file contains no rows.")
    return df


def analyse(df: pd.DataFrame, sla: Optional[Dict[str, float]] = None,
            source: str = "results.jtl") -> Analysis:
    sla = {**DEFAULT_SLA, **(sla or {})}
    cols = _resolve_columns(df)
    warnings: List[str] = []

    if "elapsed" not in cols:
        raise ValueError(
            "Could not find a response-time column. Expected one of: "
            + ", ".join(ALIASES["elapsed"])
        )

    elapsed = pd.to_numeric(df[cols["elapsed"]], errors="coerce")
    keep = elapsed.notna()
    if (~keep).any():
        warnings.append(f"Dropped {int((~keep).sum())} rows with non-numeric response time.")
    df = df[keep].copy()
    elapsed = elapsed[keep]
    df["_elapsed"] = elapsed.astype(float)

    df["_label"] = (df[cols["label"]].astype(str) if "label" in cols
                    else pd.Series(["All requests"] * len(df), index=df.index))

    if "success" in cols:
        df["_success"] = _to_bool_success(df[cols["success"]])
    elif "responseCode" in cols:
        df["_success"] = df[cols["responseCode"]].astype(str).str.startswith(("2", "3"))
        warnings.append("No success column; inferred from response codes.")
    else:
        df["_success"] = True
        warnings.append("No success/response-code column; assuming all samples passed.")

    if "timeStamp" in cols:
        ts = pd.to_numeric(df[cols["timeStamp"]], errors="coerce")
        if ts.notna().sum() and ts.max() > 1e12:          # epoch millis
            df["_ts"] = pd.to_datetime(ts, unit="ms", errors="coerce")
        elif ts.notna().sum():
            df["_ts"] = pd.to_datetime(ts, unit="s", errors="coerce")
        else:
            df["_ts"] = pd.to_datetime(df[cols["timeStamp"]], errors="coerce")
    else:
        df["_ts"] = pd.NaT
        warnings.append("No timestamp column; throughput is approximate.")

    total = len(df)
    errors = int((~df["_success"]).sum())
    error_rate = (errors / total * 100) if total else 0.0

    if df["_ts"].notna().any():
        duration = max((df["_ts"].max() - df["_ts"].min()).total_seconds(), 1.0)
    else:
        duration = max(df["_elapsed"].sum() / 1000.0, 1.0)
    throughput = total / duration

    q = df["_elapsed"].quantile
    peak_users = 1
    if "allThreads" in cols:
        peak_users = int(pd.to_numeric(df[cols["allThreads"]],
                                       errors="coerce").fillna(0).max() or 1)

    # Apdex with T = p90 SLA, F = 4T (industry convention)
    t_ms = sla["p90_ms"]
    satisfied = int((df["_elapsed"] <= t_ms).sum())
    tolerating = int(((df["_elapsed"] > t_ms) & (df["_elapsed"] <= 4 * t_ms)).sum())
    apdex = (satisfied + tolerating / 2) / total if total else 0.0

    transactions: List[TransactionStat] = []
    for label, grp in df.groupby("_label"):
        n = len(grp)
        err = int((~grp["_success"]).sum())
        if grp["_ts"].notna().any():
            gdur = max((grp["_ts"].max() - grp["_ts"].min()).total_seconds(), 1.0)
        else:
            gdur = duration
        stat = TransactionStat(
            label=str(label), samples=n, errors=err,
            error_rate=round(err / n * 100, 3) if n else 0.0,
            avg=round(float(grp["_elapsed"].mean()), 1),
            median=round(float(grp["_elapsed"].median()), 1),
            p90=round(float(grp["_elapsed"].quantile(0.90)), 1),
            p95=round(float(grp["_elapsed"].quantile(0.95)), 1),
            p99=round(float(grp["_elapsed"].quantile(0.99)), 1),
            min=round(float(grp["_elapsed"].min()), 1),
            max=round(float(grp["_elapsed"].max()), 1),
            stddev=round(float(grp["_elapsed"].std(ddof=0) or 0), 1),
            throughput_tps=round(n / gdur, 3),
        )
        stat.verdict = "FAIL" if (stat.p95 > sla["p95_ms"]
                                  or stat.error_rate > sla["error_rate_pct"]) else "PASS"
        transactions.append(stat)
    transactions.sort(key=lambda t: t.p95, reverse=True)

    error_breakdown: List[Dict[str, Any]] = []
    fails = df[~df["_success"]]
    if len(fails):
        code_col = cols.get("responseCode")
        msg_col = cols.get("failureMessage")
        tmp = pd.DataFrame({
            "code": fails[code_col].astype(str) if code_col else "n/a",
            "message": fails[msg_col].astype(str).str.slice(0, 160) if msg_col else "unspecified",
            "label": fails["_label"],
        })
        grouped = (tmp.groupby(["code", "message"]).size()
                   .reset_index(name="count").sort_values("count", ascending=False))
        error_breakdown = grouped.head(25).to_dict("records")

    timeline: List[Dict[str, Any]] = []
    if df["_ts"].notna().any():
        tl = df.set_index("_ts").sort_index()
        bucket = "5s" if duration < 300 else ("30s" if duration < 3600 else "5min")
        agg = tl.resample(bucket).agg(
            samples=("_elapsed", "size"),
            avg=("_elapsed", "mean"),
            p95=("_elapsed", lambda s: s.quantile(0.95) if len(s) else np.nan),
            errors=("_success", lambda s: int((~s).sum())),
        ).dropna(subset=["avg"])
        secs = pd.to_timedelta(bucket).total_seconds()
        for idx, row in agg.iterrows():
            timeline.append({
                "t": idx.isoformat(),
                "samples": int(row["samples"]),
                "tps": round(row["samples"] / secs, 3),
                "avg": round(float(row["avg"]), 1),
                "p95": round(float(row["p95"]), 1),
                "errors": int(row["errors"]),
            })

    analysis = Analysis(
        source=source,
        total_samples=total, total_errors=errors, error_rate=round(error_rate, 3),
        duration_s=round(duration, 1), throughput_tps=round(throughput, 3),
        avg=round(float(df["_elapsed"].mean()), 1),
        median=round(float(q(0.5)), 1), p90=round(float(q(0.9)), 1),
        p95=round(float(q(0.95)), 1), p99=round(float(q(0.99)), 1),
        max=round(float(df["_elapsed"].max()), 1),
        min=round(float(df["_elapsed"].min()), 1),
        stddev=round(float(df["_elapsed"].std(ddof=0) or 0), 1),
        apdex=round(apdex, 3), peak_users=peak_users, sla=sla,
        verdict="PASS", transactions=transactions,
        error_breakdown=error_breakdown, timeline=timeline, warnings=warnings,
    )

    breaches = [
        analysis.p90 > sla["p90_ms"], analysis.p95 > sla["p95_ms"],
        analysis.p99 > sla["p99_ms"], analysis.avg > sla["avg_ms"],
        analysis.error_rate > sla["error_rate_pct"],
        (sla["min_throughput_tps"] > 0 and analysis.throughput_tps < sla["min_throughput_tps"]),
    ]
    analysis.verdict = "FAIL" if any(breaches) else "PASS"
    return analysis


def analyse_file(path_or_bytes, filename: str = "results.jtl",
                 sla: Optional[Dict[str, float]] = None) -> Analysis:
    df = load_dataframe(path_or_bytes, filename)
    return analyse(df, sla=sla, source=filename)
