"""Performance quality gate — the bridge between perf testing and CI/CD.

Reads a JTL, evaluates it against an SLA profile (and optionally a baseline),
and returns an exit code a pipeline can act on. Pure rule logic: no API key,
no network, deterministic. This is what makes the suite usable in CI.
"""
from __future__ import annotations
import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from core import config
from core.rules.engine import evaluate, worst
from modules.perf.comparator import compare
from modules.perf.jtl_analyzer import Analysis, analyse_file

EXIT_PASS = 0
EXIT_SLA_BREACH = 1
EXIT_REGRESSION = 2
EXIT_ERROR = 3


@dataclass
class GateResult:
    passed: bool
    exit_code: int
    verdict: str
    reasons: List[str] = field(default_factory=list)
    analysis: Optional[Dict[str, Any]] = None
    comparison: Optional[Dict[str, Any]] = None
    findings: List[Dict[str, Any]] = field(default_factory=list)

    def dict(self):
        return asdict(self)

    def to_markdown(self) -> str:
        icon = "PASS" if self.passed else "FAIL"
        lines = [f"## Performance gate: **{icon}**", ""]
        a = self.analysis or {}
        if a:
            lines += [
                "| Metric | Value | SLA |", "|---|---|---|",
                f"| p90 | {a.get('p90')} ms | {a.get('sla',{}).get('p90_ms')} ms |",
                f"| p95 | {a.get('p95')} ms | {a.get('sla',{}).get('p95_ms')} ms |",
                f"| p99 | {a.get('p99')} ms | {a.get('sla',{}).get('p99_ms')} ms |",
                f"| Error rate | {a.get('error_rate')}% | {a.get('sla',{}).get('error_rate_pct')}% |",
                f"| Throughput | {a.get('throughput_tps')} TPS | {a.get('sla',{}).get('min_throughput_tps')} TPS |",
                f"| Samples | {a.get('total_samples')} | — |",
                "",
            ]
        if self.reasons:
            lines.append("### Why")
            lines += [f"- {r}" for r in self.reasons]
        if self.comparison and self.comparison.get("regression_count"):
            lines += ["", "### Regressions vs baseline", "```",
                      self.comparison["summary"], "```"]
        return "\n".join(lines)

    def to_junit(self) -> str:
        """JUnit XML so any CI system renders the gate natively."""
        from xml.sax.saxutils import escape
        cases = []
        a = self.analysis or {}
        for txn in a.get("transactions", [])[:100]:
            body = ""
            if txn.get("verdict") == "FAIL":
                body = (f'<failure message="p95 {txn.get("p95")}ms / '
                        f'errors {txn.get("error_rate")}%"/>')
            cases.append(f'<testcase classname="performance" '
                         f'name="{escape(str(txn.get("label","")))}">{body}</testcase>')
        failures = sum(1 for t in a.get("transactions", []) if t.get("verdict") == "FAIL")
        return (f'<?xml version="1.0" encoding="UTF-8"?>\n'
                f'<testsuite name="PerfOps gate" tests="{len(cases)}" '
                f'failures="{failures}">\n  ' + "\n  ".join(cases) + "\n</testsuite>\n")


def sla_profile(name: str = "web_api_default") -> Dict[str, float]:
    profiles = config.settings().get("sla_profiles", {})
    return dict(profiles.get(name, {})) or {}


def run_gate(results_path: str | Path, *, profile: str = "web_api_default",
             sla_overrides: Optional[Dict[str, float]] = None,
             baseline_path: Optional[str | Path] = None,
             regression_threshold_pct: float = 10.0,
             fail_on_regression: bool = True) -> GateResult:
    try:
        sla = {**sla_profile(profile), **(sla_overrides or {})}
        analysis: Analysis = analyse_file(Path(results_path).read_bytes(),
                                          str(results_path), sla=sla)
    except Exception as exc:
        return GateResult(False, EXIT_ERROR, "ERROR", [f"Could not analyse results: {exc}"])

    reasons: List[str] = []
    s = analysis.sla
    checks = [
        (analysis.p90 > s["p90_ms"], f"p90 {analysis.p90} ms exceeds SLA {s['p90_ms']} ms"),
        (analysis.p95 > s["p95_ms"], f"p95 {analysis.p95} ms exceeds SLA {s['p95_ms']} ms"),
        (analysis.p99 > s["p99_ms"], f"p99 {analysis.p99} ms exceeds SLA {s['p99_ms']} ms"),
        (analysis.avg > s["avg_ms"], f"avg {analysis.avg} ms exceeds SLA {s['avg_ms']} ms"),
        (analysis.error_rate > s["error_rate_pct"],
         f"error rate {analysis.error_rate}% exceeds SLA {s['error_rate_pct']}%"),
        (s["min_throughput_tps"] > 0 and analysis.throughput_tps < s["min_throughput_tps"],
         f"throughput {analysis.throughput_tps} TPS below floor {s['min_throughput_tps']} TPS"),
    ]
    reasons += [msg for breached, msg in checks if breached]

    failing = [t.label for t in analysis.transactions if t.verdict == "FAIL"]
    if failing:
        reasons.append(f"{len(failing)} transaction(s) failed: {', '.join(failing[:6])}")

    findings = [f.dict() for f in evaluate(config.rules("bottleneck_rules"),
                                           analysis.rule_context())]

    comparison = None
    exit_code = EXIT_SLA_BREACH if reasons else EXIT_PASS
    if baseline_path and Path(baseline_path).exists():
        try:
            baseline = analyse_file(Path(baseline_path).read_bytes(),
                                    str(baseline_path), sla=sla)
            comparison = compare(baseline, analysis, regression_threshold_pct)
            if comparison["verdict"] == "FAIL" and fail_on_regression:
                reasons.append(f"{comparison['regression_count']} regression(s) vs baseline "
                               f"(threshold {regression_threshold_pct}%)")
                if exit_code == EXIT_PASS:
                    exit_code = EXIT_REGRESSION
        except Exception as exc:
            reasons.append(f"Baseline comparison skipped: {exc}")

    passed = exit_code == EXIT_PASS
    return GateResult(passed=passed, exit_code=exit_code,
                      verdict="PASS" if passed else "FAIL",
                      reasons=reasons or ["All SLA thresholds met."],
                      analysis=analysis.dict(), comparison=comparison,
                      findings=findings)
