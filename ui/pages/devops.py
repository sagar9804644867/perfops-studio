import json

import streamlit as st

from modules.devops import container_gen, log_analyzer, pipeline_gen, release_scorecard
from modules.devops.quality_gate import run_gate, sla_profile
from core import config
from ui.components import empty_state, show_findings, verdict_badge


def render():
    st.header("⚙️ DevOps Center")
    st.caption("Everything a platform or DevOps engineer needs to fold performance "
               "into delivery — and a few things that stand alone.")

    tabs = st.tabs(["CI/CD pipeline", "Quality gate", "Containers & K8s",
                    "Log triage", "Release scorecard"])
    with tabs[0]:
        _pipeline_tab()
    with tabs[1]:
        _gate_tab()
    with tabs[2]:
        _container_tab()
    with tabs[3]:
        _log_tab()
    with tabs[4]:
        _scorecard_tab()


def _pipeline_tab():
    st.markdown("Generate a pipeline that runs a load test, gates on SLA and "
                "regression, and publishes results back to the PR.")
    col1, col2, col3 = st.columns(3)
    platform = col1.selectbox("Platform", ["github", "gitlab", "jenkins", "azure"],
                              format_func=lambda p: {"github": "GitHub Actions",
                                                     "gitlab": "GitLab CI",
                                                     "jenkins": "Jenkins",
                                                     "azure": "Azure DevOps"}[p])
    users = col2.number_input("Virtual users", 1, 20000, 50)
    duration = col3.number_input("Duration (s)", 30, 86400, 900)

    col4, col5, col6 = st.columns(3)
    jmx = col4.text_input("JMX path in repo", "tests/testplan.jmx")
    profiles = list(config.settings().get("sla_profiles", {}))
    profile = col5.selectbox("SLA profile", profiles, key="pipe_profile")
    cron = col6.text_input("Schedule (cron)", "0 2 * * *")

    col7, col8 = st.columns(2)
    baseline = col7.text_input("Baseline JTL path", "baselines/baseline.jtl")
    fail_on_regression = col8.checkbox("Fail the build on regression", True)

    spec = pipeline_gen.PipelineSpec(
        platform=platform, users=users, duration_s=duration, jmx_path=jmx,
        sla_profile=profile, schedule_cron=cron, baseline_path=baseline,
        fail_on_regression=fail_on_regression)
    output = pipeline_gen.generate(spec)

    st.code(output["content"],
            language="groovy" if platform == "jenkins" else "yaml")
    st.download_button("Download " + output["filename"].split("/")[-1],
                       output["content"], output["filename"].split("/")[-1],
                       "text/yaml")
    st.caption(f"Commit as `{output['filename']}`. The gate step calls "
               "`python -m cli.perfgate`, which needs no API key.")


def _gate_tab():
    st.markdown("Run the same gate your pipeline runs, right here, before you push.")
    col1, col2 = st.columns(2)
    current = col1.file_uploader("Results (required)", type=["jtl", "csv"], key="gate_cur")
    baseline = col2.file_uploader("Baseline (optional)", type=["jtl", "csv"],
                                  key="gate_base")
    col3, col4 = st.columns(2)
    profiles = list(config.settings().get("sla_profiles", {}))
    profile = col3.selectbox("SLA profile", profiles, key="gate_profile")
    threshold = col4.slider("Regression threshold (%)", 1.0, 50.0, 10.0)

    if st.button("Run gate", type="primary", disabled=current is None):
        from core.paths import ARTIFACTS_DIR
        cur_path = ARTIFACTS_DIR / "gate_current.jtl"
        cur_path.write_bytes(current.getvalue())
        base_path = None
        if baseline:
            base_path = ARTIFACTS_DIR / "gate_baseline.jtl"
            base_path.write_bytes(baseline.getvalue())
        result = run_gate(cur_path, profile=profile, baseline_path=base_path,
                          regression_threshold_pct=threshold)
        st.session_state["gate_result"] = result

    result = st.session_state.get("gate_result")
    if not result:
        return

    st.markdown(f"### {verdict_badge(result.verdict)} exit code `{result.exit_code}`",
                unsafe_allow_html=True)
    for reason in result.reasons:
        st.write(f"· {reason}")
    show_findings(result.findings)

    col5, col6, col7 = st.columns(3)
    col5.download_button("Markdown summary", result.to_markdown(), "gate-summary.md",
                         "text/markdown", use_container_width=True)
    col6.download_button("JUnit XML", result.to_junit(), "gate-junit.xml",
                         "application/xml", use_container_width=True)
    col7.download_button("JSON", json.dumps(result.dict(), indent=2, default=str),
                         "gate.json", "application/json", use_container_width=True)


def _container_tab():
    st.markdown("Distributed load generation without hand-writing YAML.")
    col1, col2, col3 = st.columns(3)
    workers = col1.number_input("Injector replicas", 1, 100, 3)
    namespace = col2.text_input("Kubernetes namespace", "perf")
    version = col3.text_input("JMeter version", "5.6.3")
    col4, col5 = st.columns(2)
    cpu_limit = col4.text_input("CPU limit per injector", "2")
    mem_limit = col5.text_input("Memory limit per injector", "4Gi")

    spec = container_gen.ContainerSpec(
        jmeter_version=version, workers=workers, namespace=namespace,
        cpu_limit=cpu_limit, mem_limit=mem_limit)
    files = container_gen.generate_all(spec)

    tab_names = list(files)
    for tab, name in zip(st.tabs(tab_names), tab_names):
        with tab:
            st.code(files[name],
                    language="dockerfile" if name == "Dockerfile" else "yaml")
            st.download_button(f"Download {name}", files[name], name,
                               "text/plain", key=f"dl_{name}")

    st.info("Rule of thumb: one injector per ~500-1000 virtual users, and watch "
            "injector CPU. If it passes 80%, your numbers measure the injector, "
            "not the system under test.", icon="💡")


def _log_tab():
    st.markdown("Paste or upload a log. Volatile values are normalised, lines are "
                "clustered by signature, and known failure patterns are named.")
    uploaded = st.file_uploader("Log file", type=["log", "txt", "out"], key="log_upload")
    text = st.text_area("Or paste log content", height=170)
    col1, col2 = st.columns(2)
    level = col1.selectbox("Minimum level", ["TRACE", "DEBUG", "INFO", "WARN", "ERROR"],
                           index=3)
    max_clusters = col2.slider("Max clusters", 5, 100, 30)

    content = uploaded.getvalue().decode("utf-8", "replace") if uploaded else text
    if st.button("Analyse log", type="primary", disabled=not content.strip()):
        st.session_state["log_report"] = log_analyzer.analyse(
            content, min_level=level, max_clusters=max_clusters)

    report = st.session_state.get("log_report")
    if not report:
        empty_state("No log analysed yet",
                    "Works on JMeter logs, application logs, Kubernetes logs and "
                    "access logs.", "🪵")
        return

    cols = st.columns(4)
    cols[0].metric("Lines", f"{report['total_lines']:,}")
    cols[1].metric("Signatures", len(report["clusters"]))
    cols[2].metric("Known patterns", len(report["known_issues"]))
    cols[3].metric("Errors", f"{report['level_counts'].get('ERROR', 0):,}")

    if report["known_issues"]:
        st.markdown("#### Recognised failure patterns")
        for issue in report["known_issues"]:
            st.markdown(
                f'<div class="po-finding high"><b>{issue["matched_issue"]} '
                f'({issue["count"]}x)</b>{issue["example"][:220]}'
                + "".join(f"<li>{r}</li>" for r in issue["remediation"])
                + "</div>", unsafe_allow_html=True)

    st.markdown("#### All clusters")
    st.dataframe([{"Count": c["count"], "Level": c["level"],
                   "Pattern": c["matched_issue"] or "—",
                   "Signature": c["signature"][:130]} for c in report["clusters"]],
                 use_container_width=True, hide_index=True)


def _scorecard_tab():
    st.markdown("A weighted go / no-go score a release manager can act on.")
    analysis = st.session_state.get("analysis")
    if analysis is None:
        st.warning("Analyse a results file first — the Analyzer feeds this page.")

    checklist = {}
    st.markdown("**Operational readiness**")
    cols = st.columns(2)
    for i, item in enumerate(release_scorecard.DEFAULT_CHECKLIST):
        checklist[item] = cols[i % 2].checkbox(item, key=f"chk_{i}")

    apm_ok = bool(st.session_state.get("apm_snapshot"))
    if st.button("Score this release", type="primary"):
        st.session_state["scorecard"] = release_scorecard.score(
            analysis=analysis.dict() if analysis else None,
            comparison=st.session_state.get("comparison"),
            log_report=st.session_state.get("log_report"),
            apm_ok=apm_ok, checklist=checklist)

    scorecard = st.session_state.get("scorecard")
    if not scorecard:
        return

    band_color = {"green": "po-pass", "amber": "po-warn", "red": "po-fail"}[scorecard["band"]]
    st.markdown(f'### <span class="po-badge {band_color}">'
                f'{scorecard["total_score"]}/100 — {scorecard["recommendation"]}</span>',
                unsafe_allow_html=True)
    st.dataframe([{"Dimension": d["name"], "Score": d["score"], "Weight": f"{d['weight']}%",
                   "Status": d["status"], "Evidence": d["evidence"]}
                  for d in scorecard["dimensions"]],
                 use_container_width=True, hide_index=True)
    if scorecard["blockers"]:
        st.error("Blockers:\n\n" + "\n".join(f"- {b}" for b in scorecard["blockers"]))
    st.download_button("Download scorecard (JSON)",
                       json.dumps(scorecard, indent=2), "release-scorecard.json",
                       "application/json")
