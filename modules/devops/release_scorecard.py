"""Release readiness scorecard — one number a release manager can act on.

Blends load-test results, APM signal, log triage and a manual checklist into a
weighted score with an explicit go / no-go recommendation. Entirely rule-based.
"""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

WEIGHTS = {
    "sla_compliance": 30,
    "error_budget": 20,
    "regression": 20,
    "stability": 10,
    "observability": 10,
    "operational_readiness": 10,
}


@dataclass
class Dimension:
    name: str
    score: float          # 0-100
    weight: int
    evidence: str
    status: str           # green | amber | red

    def dict(self):
        return asdict(self)


def _status(score: float) -> str:
    return "green" if score >= 80 else ("amber" if score >= 60 else "red")


def _ratio_score(actual: float, threshold: float, lower_is_better: bool = True) -> float:
    """100 when comfortably inside threshold, 0 when 2x outside it."""
    if threshold <= 0:
        return 100.0
    ratio = actual / threshold if lower_is_better else threshold / max(actual, 1e-9)
    if ratio <= 0.7:
        return 100.0
    if ratio >= 2.0:
        return 0.0
    return round(max(0.0, min(100.0, (2.0 - ratio) / 1.3 * 100)), 1)


def score(analysis: Optional[Dict[str, Any]] = None,
          comparison: Optional[Dict[str, Any]] = None,
          log_report: Optional[Dict[str, Any]] = None,
          apm_ok: bool = False,
          checklist: Optional[Dict[str, bool]] = None) -> Dict[str, Any]:
    dims: List[Dimension] = []
    a = analysis or {}
    sla = a.get("sla", {})

    # 1. SLA compliance
    if a:
        parts = [
            _ratio_score(a.get("p90", 0), sla.get("p90_ms", 2000)),
            _ratio_score(a.get("p95", 0), sla.get("p95_ms", 3000)),
            _ratio_score(a.get("p99", 0), sla.get("p99_ms", 5000)),
        ]
        s = round(sum(parts) / len(parts), 1)
        evidence = (f"p90 {a.get('p90')}ms / p95 {a.get('p95')}ms / p99 {a.get('p99')}ms "
                    f"against {sla.get('p90_ms')}/{sla.get('p95_ms')}/{sla.get('p99_ms')}ms")
    else:
        s, evidence = 0.0, "No load test results supplied."
    dims.append(Dimension("SLA compliance", s, WEIGHTS["sla_compliance"], evidence, _status(s)))

    # 2. Error budget
    if a:
        s = _ratio_score(a.get("error_rate", 0), sla.get("error_rate_pct", 1.0))
        failing = sum(1 for t in a.get("transactions", []) if t.get("verdict") == "FAIL")
        evidence = (f"{a.get('error_rate')}% errors vs {sla.get('error_rate_pct')}% budget; "
                    f"{failing} failing transaction(s)")
    else:
        s, evidence = 0.0, "No error data."
    dims.append(Dimension("Error budget", s, WEIGHTS["error_budget"], evidence, _status(s)))

    # 3. Regression vs baseline
    if comparison:
        count = comparison.get("regression_count", 0)
        s = 100.0 if count == 0 else max(0.0, 100 - count * 20)
        evidence = (f"{count} regression(s) beyond "
                    f"{comparison.get('threshold_pct')}% threshold")
    else:
        s, evidence = 60.0, "No baseline supplied — regression risk unknown."
    dims.append(Dimension("Regression", s, WEIGHTS["regression"], evidence, _status(s)))

    # 4. Stability (variance + known failure patterns)
    if a:
        median = a.get("median") or 1
        tail_ratio = (a.get("p99") or 0) / median
        s = 100.0 if tail_ratio <= 3 else max(0.0, 100 - (tail_ratio - 3) * 15)
        evidence = f"p99/p50 tail ratio {tail_ratio:.1f} (target <= 3)"
    else:
        s, evidence = 50.0, "No stability data."
    if log_report and log_report.get("known_issues"):
        penalty = min(len(log_report["known_issues"]) * 12, 50)
        s = max(0.0, s - penalty)
        evidence += f"; {len(log_report['known_issues'])} known failure pattern(s) in logs"
    dims.append(Dimension("Stability", round(s, 1), WEIGHTS["stability"], evidence, _status(s)))

    # 5. Observability
    s = 100.0 if apm_ok else 40.0
    dims.append(Dimension(
        "Observability", s, WEIGHTS["observability"],
        "APM connected — server-side metrics correlated" if apm_ok
        else "No APM connected: client-side view only, root cause will be guesswork",
        _status(s)))

    # 6. Operational readiness checklist
    checklist = checklist or {}
    if checklist:
        done = sum(1 for v in checklist.values() if v)
        s = round(done / len(checklist) * 100, 1)
        evidence = f"{done}/{len(checklist)} readiness items confirmed"
    else:
        s, evidence = 50.0, "Checklist not completed."
    dims.append(Dimension("Operational readiness", s,
                          WEIGHTS["operational_readiness"], evidence, _status(s)))

    total = round(sum(d.score * d.weight for d in dims) / sum(d.weight for d in dims), 1)
    if total >= 85:
        recommendation, band = "GO", "green"
    elif total >= 70:
        recommendation, band = "GO WITH CONDITIONS", "amber"
    else:
        recommendation, band = "NO GO", "red"

    blockers = [f"{d.name}: {d.evidence}" for d in dims if d.status == "red"]
    return {
        "total_score": total,
        "recommendation": recommendation,
        "band": band,
        "dimensions": [d.dict() for d in dims],
        "blockers": blockers,
        "summary": _summary(total, recommendation, dims, blockers),
    }


DEFAULT_CHECKLIST = {
    "Rollback plan documented and tested": False,
    "Monitoring dashboards and alerts in place": False,
    "Capacity headroom confirmed for peak": False,
    "Database migrations are backward compatible": False,
    "Feature flags allow disabling risky paths": False,
    "On-call rota briefed on the change": False,
    "Load test ran against production-like data volume": False,
    "Third-party rate limits confirmed for peak load": False,
}


def _summary(total, recommendation, dims, blockers) -> str:
    lines = [f"Release readiness: {total}/100 — {recommendation}", ""]
    for d in dims:
        lines.append(f"  [{d.status.upper():5}] {d.name:24} {d.score:5.1f}/100  "
                     f"(weight {d.weight}%)")
        lines.append(f"          {d.evidence}")
    if blockers:
        lines += ["", "Blockers:"] + [f"  - {b}" for b in blockers]
    return "\n".join(lines)
