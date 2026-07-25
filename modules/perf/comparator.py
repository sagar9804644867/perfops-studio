"""Baseline vs current comparison — regression detection for CI gates."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Any, Dict, List

from modules.perf.jtl_analyzer import Analysis


@dataclass
class Delta:
    metric: str
    baseline: float
    current: float
    change_pct: float
    direction: str          # improved | degraded | stable
    significant: bool

    def dict(self):
        return asdict(self)


LOWER_IS_BETTER = {"avg", "median", "p90", "p95", "p99", "max", "error_rate", "stddev"}


def _delta(metric: str, base: float, cur: float, threshold_pct: float) -> Delta:
    if base == 0:
        change = 0.0 if cur == 0 else 100.0
    else:
        change = (cur - base) / base * 100
    better_when_lower = metric in LOWER_IS_BETTER
    if abs(change) < threshold_pct:
        direction = "stable"
    elif (change > 0 and better_when_lower) or (change < 0 and not better_when_lower):
        direction = "degraded"
    else:
        direction = "improved"
    return Delta(metric, round(base, 2), round(cur, 2), round(change, 2),
                 direction, abs(change) >= threshold_pct)


def compare(baseline: Analysis, current: Analysis,
            threshold_pct: float = 10.0) -> Dict[str, Any]:
    metrics = ["avg", "median", "p90", "p95", "p99", "max",
               "error_rate", "throughput_tps", "apdex"]
    deltas = [_delta(m, float(getattr(baseline, m)), float(getattr(current, m)),
                     threshold_pct) for m in metrics]

    base_txn = {t.label: t for t in baseline.transactions}
    txn_deltas: List[Dict[str, Any]] = []
    for txn in current.transactions:
        if txn.label not in base_txn:
            txn_deltas.append({"label": txn.label, "status": "new",
                               "baseline_p95": None, "current_p95": txn.p95,
                               "change_pct": None})
            continue
        b = base_txn[txn.label]
        change = ((txn.p95 - b.p95) / b.p95 * 100) if b.p95 else 0.0
        txn_deltas.append({
            "label": txn.label, "status": ("degraded" if change > threshold_pct
                                           else "improved" if change < -threshold_pct else "stable"),
            "baseline_p95": b.p95, "current_p95": txn.p95,
            "change_pct": round(change, 2)})
    for label in base_txn:
        if label not in {t.label for t in current.transactions}:
            txn_deltas.append({"label": label, "status": "missing",
                               "baseline_p95": base_txn[label].p95,
                               "current_p95": None, "change_pct": None})

    regressions = [d for d in deltas if d.direction == "degraded"]
    txn_regressions = [t for t in txn_deltas if t["status"] == "degraded"]
    verdict = "FAIL" if (regressions or len(txn_regressions) > 0) else "PASS"

    return {
        "verdict": verdict,
        "threshold_pct": threshold_pct,
        "deltas": [d.dict() for d in deltas],
        "transactions": sorted(txn_deltas,
                               key=lambda t: -(t["change_pct"] or -999)),
        "regression_count": len(regressions) + len(txn_regressions),
        "summary": _summary(deltas, txn_regressions, verdict),
    }


def _summary(deltas: List[Delta], txn_regressions: List[Dict], verdict: str) -> str:
    lines = [f"Comparison verdict: {verdict}"]
    for d in deltas:
        if d.direction == "stable":
            continue
        arrow = "worse" if d.direction == "degraded" else "better"
        lines.append(f"  {d.metric}: {d.baseline} -> {d.current} "
                     f"({d.change_pct:+.1f}%, {arrow})")
    if txn_regressions:
        lines.append(f"  {len(txn_regressions)} transaction(s) regressed:")
        for t in txn_regressions[:8]:
            lines.append(f"    {t['label']}: p95 {t['baseline_p95']} -> "
                         f"{t['current_p95']} ms ({t['change_pct']:+.1f}%)")
    if len(lines) == 1:
        lines.append("  No significant change against baseline.")
    return "\n".join(lines)
