"""Root-cause analysis: rule findings first, optional AI narrative on top."""
from __future__ import annotations
from typing import Any, Dict, List, Optional

from core import config
from core.llm.prompts import ANALYSIS, RCA
from core.llm.router import get_router
from core.rules.engine import Finding, evaluate, worst
from modules.perf.jtl_analyzer import Analysis

RCA_CHECKLIST = [
    ("Client / load generator", [
        "Was the injector itself saturated (CPU > 80%, no free ports)?",
        "Were think times realistic, or did you accidentally build a stress test?",
        "Did DNS or TLS handshake time dominate (Connect vs Latency columns)?",
    ]),
    ("Network", [
        "Latency floor between injector and target — is the geography realistic?",
        "Any proxy, WAF or rate limiter in the path that production users bypass?",
        "Bandwidth ceiling: total bytes/sec vs link capacity.",
    ]),
    ("Application tier", [
        "Thread/worker pool exhaustion — queueing shows as flat throughput + rising latency.",
        "GC pauses correlating with p99 spikes.",
        "Synchronous external calls without timeouts or circuit breakers.",
        "N+1 query patterns appearing only under concurrency.",
    ]),
    ("Data tier", [
        "Connection pool size vs concurrent users.",
        "Lock waits, deadlocks, or table scans from missing indexes.",
        "Cache hit ratio collapse as the working set grows.",
    ]),
    ("Infrastructure", [
        "CPU throttling / cgroup limits in containers.",
        "Autoscaler lag — does latency recover only after new pods are ready?",
        "Noisy neighbours or burst-credit exhaustion on cloud instances.",
    ]),
    ("Test validity", [
        "Was the data set large and varied enough to avoid unrealistic cache hits?",
        "Did correlation actually work, or are you replaying a stale token?",
        "Were errors counted, or silently asserted away?",
    ]),
]


def findings(analysis: Analysis) -> List[Finding]:
    pack = config.rules("bottleneck_rules")
    return evaluate(pack, analysis.rule_context())


def narrative(analysis: Analysis, apm_context: Optional[str] = None,
              provider: str | None = None, force_rule: bool = False) -> Dict[str, Any]:
    rule_findings = findings(analysis)

    def rule_text() -> str:
        lines = ["## Rule-based analysis", "", analysis.summary_text(), ""]
        if rule_findings:
            lines.append("## Findings")
            for f in rule_findings:
                lines.append(f"\n**[{f.severity.upper()}] {f.title}**  ")
                lines.append(f.message)
                if f.remediation:
                    lines.append("")
                    for step in f.remediation:
                        lines.append(f"- {step}")
        else:
            lines.append("## Findings\n\nNo rule thresholds were breached. "
                         "The run is within the configured SLA profile.")
        lines.append("\n## Where to look next")
        for area, questions in RCA_CHECKLIST:
            lines.append(f"\n**{area}**")
            for q in questions:
                lines.append(f"- {q}")
        return "\n".join(lines)

    user = (
        "Analyse this load test and produce: (1) a two-sentence executive verdict, "
        "(2) the top three bottlenecks ranked by impact with the evidence, "
        "(3) ranked root-cause hypotheses, (4) concrete next actions. "
        "Use only the data below.\n\n"
        f"=== TEST STATISTICS ===\n{analysis.summary_text()}\n\n"
        f"=== SLA PROFILE ===\n{analysis.sla}\n\n"
        f"=== RULE ENGINE FINDINGS ===\n"
        + "\n".join(f"[{f.severity}] {f.title}: {f.message}" for f in rule_findings)
        + (f"\n\n=== APM CONTEXT ===\n{apm_context}" if apm_context else "")
    )
    result = get_router(provider).call(RCA, user, fallback=rule_text,
                                       max_tokens=2500, force_rule=force_rule)
    return {
        "text": result.text,
        "engine": result.engine,
        "provider": result.provider,
        "findings": [f.dict() for f in rule_findings],
        "severity": worst(rule_findings),
        "cost_usd": result.approx_cost_usd,
        "note": result.error,
    }
