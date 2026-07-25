import json

import streamlit as st

from core import config, mode
from modules.devops.quality_gate import sla_profile
from modules.perf import rca
from modules.perf.jtl_analyzer import analyse_file
from modules.reporting.report import html_report, markdown_report
from ui.components import (download_row, engine_badge, metric_row, show_findings,
                           sla_editor, verdict_badge, empty_state)


def render():
    st.header("📊 Results Analyzer")
    st.caption("Upload a JMeter JTL (CSV format) or any results CSV with a "
               "response-time column.")

    col1, col2 = st.columns([2, 1])
    uploaded = col1.file_uploader("Results file", type=["jtl", "csv", "txt"],
                                  key="jtl_upload")
    profiles = list(config.settings().get("sla_profiles", {}))
    profile = col2.selectbox("SLA profile", profiles,
                             index=profiles.index(st.session_state.get("sla_profile"))
                             if st.session_state.get("sla_profile") in profiles else 0)

    with st.expander("Adjust SLA thresholds"):
        sla = sla_editor(profile, sla_profile(profile))

    if st.button("Analyse", type="primary", disabled=uploaded is None):
        try:
            with st.spinner("Crunching percentiles..."):
                analysis = analyse_file(uploaded.getvalue(), uploaded.name, sla=sla)
        except Exception as exc:
            st.error(f"Could not analyse this file: {exc}")
            return
        st.session_state["analysis"] = analysis
        st.session_state["rca_result"] = None

    analysis = st.session_state.get("analysis")
    if analysis is None:
        empty_state("No results loaded",
                    "Upload a JTL to see percentiles, per-transaction verdicts, "
                    "rule findings and a downloadable report.", "📈")
        st.caption("Tip: run JMeter with CSV output — "
                   "`jmeter.save.saveservice.output_format=csv`. XML JTLs are huge "
                   "and slow to parse.")
        return

    data = analysis.dict()
    st.markdown(f"### Verdict {verdict_badge(analysis.verdict)}",
                unsafe_allow_html=True)
    metric_row(data)

    for warning in analysis.warnings:
        st.caption(f"⚠️ {warning}")

    tabs = st.tabs(["Transactions", "Timeline", "Errors", "Findings",
                    "AI analysis", "Report"])

    with tabs[0]:
        st.dataframe(
            [{"Transaction": t.label, "Samples": t.samples, "Avg": t.avg,
              "p90": t.p90, "p95": t.p95, "p99": t.p99, "Max": t.max,
              "Errors %": t.error_rate, "TPS": t.throughput_tps,
              "Verdict": t.verdict} for t in analysis.transactions],
            use_container_width=True, hide_index=True)

    with tabs[1]:
        if analysis.timeline:
            st.line_chart(
                {"p95 (ms)": [p["p95"] for p in analysis.timeline],
                 "avg (ms)": [p["avg"] for p in analysis.timeline]}, height=260)
            st.line_chart({"TPS": [p["tps"] for p in analysis.timeline],
                           "Errors": [p["errors"] for p in analysis.timeline]},
                          height=200)
            st.caption("Latency rising while throughput stays flat is the signature "
                       "of a saturated resource pool.")
        else:
            st.info("No timestamp column found, so no timeline could be built.")

    with tabs[2]:
        if analysis.error_breakdown:
            st.dataframe(analysis.error_breakdown, use_container_width=True,
                         hide_index=True)
        else:
            st.success("No errors recorded.")

    with tabs[3]:
        show_findings([f.dict() for f in rca.findings(analysis)])

    with tabs[4]:
        ai_available = bool(mode.available_llm_providers())
        if not ai_available:
            st.info("No AI provider configured. The Findings tab gives you the same "
                    "analysis deterministically — add a key in Settings for a "
                    "written narrative.")
        apm_context = ""
        snapshot = st.session_state.get("apm_snapshot")
        if snapshot:
            apm_context = snapshot
            st.caption("Server-side APM context will be included.")
        if st.button("Generate analysis", disabled=not ai_available):
            with st.spinner("Thinking..."):
                st.session_state["rca_result"] = rca.narrative(
                    analysis, apm_context=apm_context or None)
        result = st.session_state.get("rca_result")
        if result:
            st.markdown(engine_badge(result["engine"]), unsafe_allow_html=True)
            st.markdown(result["text"])
            if result.get("cost_usd"):
                st.caption(f"Approximate cost: ${result['cost_usd']:.4f}")

    with tabs[5]:
        narrative_text = (st.session_state.get("rca_result") or {}).get("text", "")
        findings_list = [f.dict() for f in rca.findings(analysis)]
        html = html_report(data, title=f"Performance Report — {analysis.source}",
                           narrative=narrative_text, findings=findings_list)
        md = markdown_report(data, narrative=narrative_text, findings=findings_list)
        download_row([
            ("Download HTML report", html, "performance-report.html", "text/html"),
            ("Download Markdown", md, "performance-report.md", "text/markdown"),
            ("Download JSON", json.dumps(data, indent=2, default=str),
             "analysis.json", "application/json"),
        ])
        st.components.v1.html(html, height=620, scrolling=True)
