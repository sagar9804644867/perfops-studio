"""Shared Streamlit widgets."""
from __future__ import annotations
from typing import Any, Dict, List

import streamlit as st

from ui.theme import badge


def engine_badge(engine: str) -> str:
    if engine.startswith("ai:"):
        return badge(f"AI · {engine.split(':', 1)[1]}", "ai")
    return badge("Rule engine", "rule")


def verdict_badge(verdict: str) -> str:
    return badge(verdict, "pass" if verdict == "PASS" else "fail")


def show_findings(findings: List[Dict[str, Any]]) -> None:
    if not findings:
        st.success("No rule thresholds breached.")
        return
    for f in findings:
        remediation = "".join(f"<li>{r}</li>" for r in f.get("remediation", []))
        st.markdown(
            f'<div class="po-finding {f.get("severity","info")}">'
            f'<b>[{f.get("severity","info").upper()}] {f.get("title","")}</b>'
            f'{f.get("message","")}'
            + (f"<ul>{remediation}</ul>" if remediation else "")
            + "</div>", unsafe_allow_html=True)


def metric_row(analysis: Dict[str, Any]) -> None:
    sla = analysis.get("sla", {})
    cols = st.columns(6)
    cols[0].metric("Samples", f"{analysis.get('total_samples', 0):,}")
    cols[1].metric("Throughput", f"{analysis.get('throughput_tps', 0):,.2f}", "TPS")
    cols[2].metric("p90", f"{analysis.get('p90', 0):,.0f} ms",
                   f"SLA {sla.get('p90_ms', '-')}", delta_color="off")
    cols[3].metric("p95", f"{analysis.get('p95', 0):,.0f} ms",
                   f"SLA {sla.get('p95_ms', '-')}", delta_color="off")
    cols[4].metric("Errors", f"{analysis.get('error_rate', 0):.2f}%",
                   f"SLA {sla.get('error_rate_pct', '-')}%", delta_color="off")
    cols[5].metric("Apdex", f"{analysis.get('apdex', 0):.3f}")


def sla_editor(profile_name: str, current: Dict[str, float]) -> Dict[str, float]:
    st.caption(f"SLA profile: **{profile_name}** — edit for this session only.")
    cols = st.columns(3)
    out = dict(current)
    fields = [("p90_ms", "p90 (ms)"), ("p95_ms", "p95 (ms)"), ("p99_ms", "p99 (ms)"),
              ("avg_ms", "avg (ms)"), ("error_rate_pct", "Error rate (%)"),
              ("min_throughput_tps", "Min TPS")]
    for i, (key, label) in enumerate(fields):
        out[key] = cols[i % 3].number_input(label, value=float(current.get(key, 0)),
                                            min_value=0.0, step=10.0, key=f"sla_{key}")
    return out


def download_row(items: List[tuple]) -> None:
    """items: [(label, data, filename, mime)]"""
    cols = st.columns(len(items))
    for col, (label, data, filename, mime) in zip(cols, items):
        col.download_button(label, data=data, file_name=filename,
                            mime=mime, use_container_width=True)


def capability_notice(caps) -> None:
    if caps.deployment == "studio":
        st.info(
            "**Studio mode** — this host has no Java/JMeter, so test execution is "
            "disabled. Everything else works: script generation, results analysis, "
            "reporting, DevOps artefacts and the quality gate. Run locally with "
            "Java + JMeter installed to unlock execution.", icon="ℹ️")


def empty_state(title: str, body: str, icon: str = "📄") -> None:
    st.markdown(
        f'<div class="po-card" style="text-align:center;padding:38px 20px">'
        f'<div style="font-size:34px">{icon}</div>'
        f'<h4 style="margin-top:10px">{title}</h4><p>{body}</p></div>',
        unsafe_allow_html=True)
