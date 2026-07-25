"""Turn business inputs into measurable NFRs, plus a workload model."""
from __future__ import annotations
import math
from dataclasses import dataclass
from typing import Any, Dict, List

from core.llm.prompts import NFR
from core.llm.router import get_router


@dataclass
class WorkloadInput:
    daily_active_users: int
    peak_hour_share_pct: float      # % of daily traffic in the busiest hour
    sessions_per_user: float
    requests_per_session: int
    think_time_s: float
    peak_factor: float = 1.5        # headroom multiplier for the design point


def workload_model(w: WorkloadInput) -> Dict[str, Any]:
    peak_users_hour = w.daily_active_users * (w.peak_hour_share_pct / 100)
    sessions_hour = peak_users_hour * w.sessions_per_user
    requests_hour = sessions_hour * w.requests_per_session
    tps = requests_hour / 3600
    session_duration = max(w.requests_per_session * w.think_time_s, 1)
    # Little's Law: concurrency = arrival rate x residence time
    concurrent = (sessions_hour / 3600) * session_duration
    design_tps = tps * w.peak_factor
    design_vu = math.ceil(concurrent * w.peak_factor)
    return {
        "peak_hour_users": round(peak_users_hour),
        "sessions_per_hour": round(sessions_hour),
        "requests_per_hour": round(requests_hour),
        "steady_tps": round(tps, 2),
        "design_tps": round(design_tps, 2),
        "avg_session_duration_s": round(session_duration, 1),
        "concurrent_users_littles_law": round(concurrent, 1),
        "design_virtual_users": design_vu,
        "explanation": (
            f"Little's Law: {round(sessions_hour/3600,2)} sessions/sec x "
            f"{round(session_duration,1)}s residence = {round(concurrent,1)} concurrent "
            f"sessions. With a {w.peak_factor}x design margin, size the test at "
            f"{design_vu} virtual users and {round(design_tps,2)} TPS."
        ),
    }


DEFAULT_NFRS = [
    ("Response time", "p90 of every business transaction <= 2s under design load"),
    ("Response time", "p95 <= 3s, p99 <= 5s; no transaction exceeds 10s"),
    ("Throughput", "Sustain design TPS for the full steady-state window"),
    ("Error rate", "< 1% functional errors; 0 unhandled 5xx during steady state"),
    ("Concurrency", "Support design virtual users with no queueing collapse"),
    ("Scalability", "Linear-ish throughput growth to 2x design load"),
    ("Stability", "8-hour soak with < 5% memory growth and no connection leaks"),
    ("Resource usage", "CPU < 70%, memory < 75% at design load; no swap"),
    ("Recovery", "Return to baseline latency within 5 minutes of a spike ending"),
    ("Availability", "99.9% during the test window, measured per transaction"),
]


def build(app_name: str, workload: Dict[str, Any], sla: Dict[str, float],
          extra_context: str = "", provider: str | None = None,
          force_rule: bool = False) -> Dict[str, Any]:

    def rule_text() -> str:
        lines = [f"# Non-Functional Requirements — {app_name}", "",
                 "## 1. Workload model", ""]
        for k, v in workload.items():
            if k != "explanation":
                lines.append(f"- **{k.replace('_',' ')}**: {v}")
        lines += ["", f"> {workload.get('explanation','')}", "",
                  "## 2. Measurable requirements", "",
                  "| ID | Category | Requirement | Acceptance criteria |",
                  "|---|---|---|---|"]
        for i, (cat, req) in enumerate(DEFAULT_NFRS, 1):
            lines.append(f"| NFR-{i:02d} | {cat} | {req} | Measured over the steady-state window, "
                         f"excluding ramp-up and ramp-down |")
        lines += ["", "## 3. SLA thresholds in force", "",
                  "| Metric | Threshold |", "|---|---|"]
        for k, v in sla.items():
            lines.append(f"| {k} | {v} |")
        lines += ["", "## 4. Test types required", "",
                  "- Smoke — script validation, 1-2 users",
                  "- Load — design load, steady state",
                  "- Stress — ramp to failure, find the ceiling",
                  "- Spike — sudden surge, verify elasticity and recovery",
                  "- Soak — design load for 8h, find leaks",
                  "- Volume/data-growth — large data set, index behaviour",
                  "", "## 5. Exit criteria", "",
                  "All NFRs met, or every breach has an accepted risk owner, "
                  "documented workaround and a dated remediation plan.",
                  "", "## 6. Assumptions and exclusions", "",
                  "- Test environment sizing ratio vs production must be stated.",
                  "- Third-party dependencies are mocked or rate-limit exempt.",
                  "- Results are only comparable across runs with identical data volume."]
        if extra_context:
            lines += ["", "## 7. Project context", "", extra_context]
        return "\n".join(lines)

    user = (f"Application: {app_name}\nWorkload model: {workload}\n"
            f"SLA thresholds: {sla}\nContext: {extra_context}\n\n"
            "Write a performance NFR document in Markdown with: workload model, "
            "a numbered table of measurable NFRs (each with units and acceptance "
            "criteria), required test types, exit criteria, and assumptions.")
    res = get_router(provider).call(NFR, user, fallback=rule_text,
                                    max_tokens=3000, force_rule=force_rule)
    return {"text": res.text, "engine": res.engine, "provider": res.provider}
