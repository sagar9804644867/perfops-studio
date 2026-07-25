import streamlit as st

from modules.apm.connectors import REGISTRY, get
from ui.components import empty_state

LABELS = {"datadog": "Datadog", "dynatrace": "Dynatrace", "newrelic": "New Relic",
          "appdynamics": "AppDynamics", "prometheus": "Prometheus / Grafana Mimir",
          "grafana_csv": "Grafana CSV export (no credentials)"}


def render():
    st.header("🛰️ APM & Metrics")
    st.caption("Client-side timings tell you *that* something is slow. Server-side "
               "metrics tell you *where*. Credentials stay in this session only.")

    vendor = st.selectbox("Provider", list(REGISTRY),
                          format_func=lambda v: LABELS.get(v, v))
    connector_cls = REGISTRY[vendor]
    st.caption(f"Docs: {getattr(connector_cls, 'docs_url', '') or 'n/a'}")

    stored = st.session_state.get("apm_creds", {}).get(vendor, {})
    creds = {}
    for field in connector_cls.field_spec():
        default = stored.get(field.key, field.default)
        if field.key == "csv_text":
            creds[field.key] = st.text_area(field.label, value=default, height=160,
                                            help=field.help)
        elif field.secret:
            creds[field.key] = st.text_input(field.label, value=default,
                                             type="password", help=field.help)
        else:
            creds[field.key] = st.text_input(
                field.label + ("" if field.required else " (optional)"),
                value=default, help=field.help)

    st.session_state.setdefault("apm_creds", {})[vendor] = creds
    connector = get(vendor, creds)

    col1, col2, col3 = st.columns([1, 1, 2])
    window = col3.select_slider("Window (minutes)", [15, 30, 60, 120, 240, 480], 60)

    if col1.button("Test connection", use_container_width=True):
        ok, message = connector.test_connection()
        (st.success if ok else st.error)(message)

    if col2.button("Fetch metrics", type="primary", use_container_width=True):
        with st.spinner("Querying..."):
            snapshot = connector.fetch(window_minutes=window)
        if not snapshot.ok:
            st.error(snapshot.message)
        else:
            st.session_state["apm_snapshot"] = snapshot.as_context()
            st.session_state["apm_snapshot_obj"] = snapshot
            st.success("Metrics retrieved — they will be included in the "
                       "Analyzer's AI analysis.")

    snapshot = st.session_state.get("apm_snapshot_obj")
    if not snapshot:
        empty_state("No metrics yet",
                    "Connect a provider, or paste a Grafana CSV export if you would "
                    "rather not enter credentials.", "🛰️")
        return

    for metric in snapshot.metrics:
        st.markdown(f"**{metric.name}** — avg {metric.avg}{metric.unit}, "
                    f"peak {metric.peak}{metric.unit}")
        st.line_chart({metric.name: [v for _, v in metric.points]}, height=170)

    if snapshot.problems:
        st.markdown("#### Active problems")
        st.dataframe(snapshot.problems, use_container_width=True, hide_index=True)
    if snapshot.top_endpoints:
        st.markdown("#### Slowest endpoints")
        st.dataframe(snapshot.top_endpoints, use_container_width=True, hide_index=True)

    with st.expander("Context passed to the analysis engine"):
        st.code(snapshot.as_context(), language="text")
