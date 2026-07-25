import time
from pathlib import Path

import streamlit as st

from core import mode
from core.paths import RESULTS_DIR, SCRIPTS_DIR
from modules.perf import jmeter_runner
from ui.components import capability_notice, empty_state


def render():
    st.header("▶️ Run Center")
    caps = mode.detect()
    capability_notice(caps)

    if not jmeter_runner.is_available():
        empty_state(
            "Execution not available on this host",
            "JMeter or Java was not found. Set JMETER_HOME in your .env, or run "
            "PerfOps Studio locally. You can still generate scripts here and run "
            "them anywhere — including from the generated CI pipeline.", "⚙️")
        st.code("# .env\nJMETER_HOME=/opt/apache-jmeter-5.6.3", language="bash")
        st.markdown("Or run the plan yourself and bring the JTL back to the Analyzer:")
        st.code("jmeter -n -t testplan.jmx -l results.jtl -e -o html/", language="bash")
        return

    scripts = sorted(SCRIPTS_DIR.glob("*.jmx"))
    uploaded = st.file_uploader("Upload a .jmx", type=["jmx"], key="jmx_upload")
    if uploaded:
        path = jmeter_runner.save_script(uploaded.getvalue().decode("utf-8", "replace"),
                                         uploaded.name)
        st.success(f"Saved {path.name}")
        scripts = sorted(SCRIPTS_DIR.glob("*.jmx"))

    if not scripts:
        st.info("No test plans in the workspace yet. Generate one in Script Studio "
                "or upload a .jmx above.")
        return

    col1, col2, col3 = st.columns(3)
    chosen = col1.selectbox("Test plan", [s.name for s in scripts])
    users = col2.number_input("Override users (-Jusers)", 0, 20000, 0,
                              help="0 leaves the plan untouched.")
    duration = col3.number_input("Override duration (-Jduration)", 0, 86400, 0)
    generate_html = st.checkbox("Generate the JMeter HTML dashboard", True)

    if st.button("Run test", type="primary"):
        properties = {}
        if users:
            properties["users"] = str(users)
        if duration:
            properties["duration"] = str(duration)

        placeholder = st.empty()
        lines = []
        result_marker = None
        with st.spinner("Running..."):
            for line in jmeter_runner.stream_run(
                    SCRIPTS_DIR / chosen, generate_html=generate_html,
                    properties=properties):
                if line.startswith("RESULT::"):
                    result_marker = line
                    continue
                lines.append(line)
                placeholder.code("\n".join(lines[-28:]), language="text")

        st.session_state["last_run_log"] = lines
        if result_marker:
            _, status, code, jtl, html, dur = result_marker.split("::")
            if status == "PASS":
                st.success(f"Completed in {dur}s — results at {jtl}")
                st.session_state["last_jtl"] = jtl
                st.info("Open the Analyzer and upload this JTL, or use "
                        "`perfgate` on it in CI.")
            else:
                st.error(f"Run failed (exit {code}). Exit code 0 alone does not mean "
                         "success — an empty JTL usually points at connectivity, "
                         "auth or a wrong host.")

    runs = sorted(RESULTS_DIR.glob("*/results.jtl"),
                  key=lambda p: p.stat().st_mtime, reverse=True)[:10]
    if runs:
        st.markdown("#### Recent runs")
        st.dataframe(
            [{"Run": p.parent.name, "Size (KB)": round(p.stat().st_size / 1024, 1),
              "When": time.strftime("%d %b %H:%M", time.localtime(p.stat().st_mtime))}
             for p in runs], use_container_width=True, hide_index=True)
