import streamlit as st

from core import config
from modules.devops.quality_gate import sla_profile
from modules.perf.comparator import compare
from modules.perf.jtl_analyzer import analyse_file
from ui.components import empty_state, verdict_badge


def render():
    st.header("🔀 Compare Runs")
    st.caption("Regression detection. Absolute thresholds move between "
               "environments; percentage change against a baseline does not.")

    col1, col2 = st.columns(2)
    baseline_file = col1.file_uploader("Baseline results", type=["jtl", "csv"],
                                       key="cmp_base")
    current_file = col2.file_uploader("Current results", type=["jtl", "csv"],
                                      key="cmp_curr")

    col3, col4 = st.columns(2)
    profiles = list(config.settings().get("sla_profiles", {}))
    profile = col3.selectbox("SLA profile", profiles)
    threshold = col4.slider("Regression threshold (%)", 1.0, 50.0, 10.0, 1.0,
                            help="Change beyond this counts as a regression.")

    ready = baseline_file is not None and current_file is not None
    if st.button("Compare", type="primary", disabled=not ready):
        sla = sla_profile(profile)
        try:
            baseline = analyse_file(baseline_file.getvalue(), baseline_file.name, sla=sla)
            current = analyse_file(current_file.getvalue(), current_file.name, sla=sla)
        except Exception as exc:
            st.error(f"Could not analyse one of the files: {exc}")
            return
        st.session_state["comparison"] = compare(baseline, current, threshold)
        st.session_state["cmp_pair"] = (baseline.dict(), current.dict())

    comparison = st.session_state.get("comparison")
    if not comparison:
        empty_state("Nothing to compare yet",
                    "Upload a baseline and a current run. Store your baseline in the "
                    "repo so CI can gate on it.", "🔀")
        return

    st.markdown(f"### Verdict {verdict_badge(comparison['verdict'])}",
                unsafe_allow_html=True)
    st.caption(f"{comparison['regression_count']} regression(s) beyond "
               f"{comparison['threshold_pct']}%")

    cols = st.columns(4)
    for col, delta in zip(cols, [d for d in comparison["deltas"]
                                 if d["metric"] in ("p95", "p99", "error_rate",
                                                    "throughput_tps")]):
        col.metric(delta["metric"], f"{delta['current']:,}",
                   f"{delta['change_pct']:+.1f}%",
                   delta_color="inverse" if delta["metric"] != "throughput_tps" else "normal")

    st.markdown("#### Overall metrics")
    st.dataframe(comparison["deltas"], use_container_width=True, hide_index=True)

    st.markdown("#### Per-transaction")
    st.dataframe(comparison["transactions"], use_container_width=True, hide_index=True)

    with st.expander("Text summary (paste into a PR or ticket)"):
        st.code(comparison["summary"], language="text")
