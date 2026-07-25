import json

import streamlit as st

from core import mode
from modules.perf import har_to_jmx, load_patterns, spec_to_plan
from modules.perf.jmeter_runner import save_script
from ui.components import engine_badge


def render():
    st.header("🧩 Script Studio")
    st.caption("Recording or test case in, production-ready JMeter plan out.")

    tab_har, tab_spec, tab_shape = st.tabs(
        ["HAR → JMX", "Test case → recorder script", "Load shape designer"])

    with tab_har:
        _har_tab()
    with tab_spec:
        _spec_tab()
    with tab_shape:
        _shape_tab()


def _har_tab():
    st.markdown(
        "Capture a HAR in Chrome DevTools (Network tab → right-click → "
        "*Save all as HAR with content*), then drop it here.")
    uploaded = st.file_uploader("HAR file", type=["har", "json"], key="har_upload")

    col1, col2, col3 = st.columns(3)
    pattern = col1.selectbox("Load pattern", list(load_patterns.PATTERNS),
                             index=1, format_func=str.title)
    users = col2.number_input("Virtual users", 1, 20000, 50)
    think_time = col3.number_input("Think time (ms)", 0, 60000, 1000, step=250)

    col4, col5, col6 = st.columns(3)
    test_name = col4.text_input("Test plan name", "PerfOps Test Plan")
    drop_static = col5.checkbox("Drop static assets and tracking", True)
    ultimate = col6.checkbox("Ultimate Thread Group", False,
                             help="Richer load shapes; requires the jpgc-casutg plugin.")

    ai_available = bool(mode.available_llm_providers())
    use_ai = st.checkbox(
        "Use AI for transaction naming", value=ai_available, disabled=not ai_available,
        help="Renames captured calls into business transaction names. "
             "Without a key, deterministic naming is used and the output is still complete.")

    st.caption(load_patterns.preset(pattern, users).describe())

    if st.button("Convert to JMX", type="primary", disabled=uploaded is None):
        shape = load_patterns.preset(pattern, users)
        try:
            with st.spinner("Parsing, correlating and building the test plan..."):
                result = har_to_jmx.convert(
                    uploaded.getvalue(), shape, test_name=test_name,
                    drop_static=drop_static, use_ai=use_ai, use_ultimate=ultimate,
                    think_time_ms=think_time)
        except Exception as exc:
            st.error(f"Conversion failed: {exc}")
            return
        st.session_state["generated_jmx"] = result.jmx
        st.session_state["last_conversion"] = result

    result = st.session_state.get("last_conversion")
    if not result:
        return

    st.success("Test plan generated.")
    st.markdown(engine_badge(result.engine), unsafe_allow_html=True)
    for note in result.notes:
        st.caption(f"· {note}")

    tab_a, tab_b, tab_c = st.tabs(["Transactions", "Correlations", "JMX"])
    with tab_a:
        st.dataframe([{"Transaction": s.name, "Method": s.method, "Path": s.path,
                       "Status": s.status} for s in result.samplers],
                     use_container_width=True, hide_index=True)
    with tab_b:
        if result.correlations:
            st.dataframe([{"Variable": f"${{{c['name']}}}", "Type": c["kind"],
                           "Strategy": c["strategy"],
                           "Confidence": f"{c['confidence']:.0%}",
                           "Sample": c["sample"]} for c in result.correlations],
                         use_container_width=True, hide_index=True)
            st.caption("Extractors are attached to the first sampler. Move each one "
                       "to the request whose response actually returns it.")
        else:
            st.info("No dynamic values detected. Either the flow is stateless, or the "
                    "HAR was saved without response content.")
    with tab_c:
        st.code(result.jmx[:6000] + ("\n..." if len(result.jmx) > 6000 else ""),
                language="xml")

    col1, col2 = st.columns(2)
    col1.download_button("Download .jmx", result.jmx, "testplan.jmx",
                         "application/xml", use_container_width=True)
    if col2.button("Save to workspace", use_container_width=True):
        path = save_script(result.jmx, "testplan.jmx")
        st.success(f"Saved to {path} — the Run Center will pick it up.")


def _spec_tab():
    st.markdown("Write the test case the way you would explain it to a colleague. "
                "You get back a Playwright script that records a HAR you can feed "
                "into the tab on the left.")
    spec = st.text_area(
        "Test case", height=190,
        placeholder="1. Go to https://demo.example.com\n"
                    "2. Enter 'username' and 'demo_user'\n"
                    "3. Enter 'password' and 'secret'\n"
                    "4. Click 'Sign in'\n"
                    "5. Verify 'Dashboard'\n"
                    "6. Click 'New order'\n"
                    "7. Click 'Submit'")
    ai_available = bool(mode.available_llm_providers())
    use_ai = st.checkbox("Use AI to interpret ambiguous steps",
                         value=ai_available, disabled=not ai_available)

    if st.button("Generate recorder script", type="primary", disabled=not spec.strip()):
        result = spec_to_plan.enrich(spec, force_rule=not use_ai)
        st.markdown(engine_badge(result["engine"]), unsafe_allow_html=True)
        st.dataframe(
            [{"#": i + 1, "Action": s.get("action"), "Target": s.get("target"),
              "Value": s.get("value", "")} for i, s in enumerate(result["steps"])],
            use_container_width=True, hide_index=True)
        st.code(result["playwright"], language="javascript")
        st.download_button("Download record.js", result["playwright"], "record.js",
                           "text/javascript")
        st.caption("Run: `npm i -D playwright && npx playwright install chromium "
                   "&& node record.js`")


def _shape_tab():
    st.markdown("Design the load profile, see it before you run it, and copy the "
                "thread group straight into your plan.")
    col1, col2 = st.columns([1, 2])
    with col1:
        pattern = st.selectbox("Pattern", list(load_patterns.PATTERNS),
                               format_func=str.title, key="shape_pattern")
        st.caption(load_patterns.PATTERNS[pattern])
        base = load_patterns.preset(pattern, 50)
        users = st.number_input("Peak users", 1, 20000, base.users)
        ramp = st.number_input("Ramp-up (s)", 0, 7200, base.ramp_up_s)
        hold = st.number_input("Hold (s)", 0, 86400, base.hold_s)
        down = st.number_input("Ramp-down (s)", 0, 7200, base.ramp_down_s)
        steps = st.number_input("Steps / cycles", 1, 40, base.steps)

    shape = load_patterns.LoadShape(pattern, users, ramp, hold, down, steps)
    with col2:
        xs, ys = shape.series()
        st.line_chart({"Active users": ys}, height=280)
        st.caption(shape.describe())

    tab1, tab2 = st.tabs(["Standard Thread Group", "Ultimate Thread Group"])
    tab1.code(load_patterns.standard_thread_group_xml(shape), language="xml")
    tab2.code(load_patterns.ultimate_thread_group_xml(shape), language="xml")
