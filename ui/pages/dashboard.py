import streamlit as st

from core import config, mode
from ui.components import capability_notice
from ui.theme import hero

CARDS = [
    ("Script Studio", "🧩", "Turn a HAR recording or a plain-English test case into a "
     "production-ready JMeter plan, with correlation detected for you."),
    ("Run Center", "▶️", "Execute test plans headless with live output streaming and "
     "automatic result validation."),
    ("Analyzer", "📊", "Upload a JTL and get percentiles, per-transaction verdicts, "
     "findings and a shareable report."),
    ("Compare Runs", "🔀", "Diff a run against a baseline to catch regressions before "
     "your users do."),
    ("APM & Metrics", "🛰️", "Pull server-side metrics from Datadog, Dynatrace, New Relic, "
     "AppDynamics or Prometheus and correlate them with the test."),
    ("DevOps Center", "⚙️", "Generate CI/CD pipelines, Docker and Kubernetes artefacts, "
     "triage logs and score release readiness."),
    ("MCP Hub", "🔌", "Register any MCP server and export a ready-to-paste config for "
     "your AI agent."),
    ("PerfMemory", "🧠", "A searchable record of every problem you have solved, so you "
     "never debug the same thing twice."),
]


def render():
    caps = mode.detect()
    ai_on = bool(caps.llm_providers)
    st.markdown(hero(
        config.get("app.name", "PerfOps Studio"),
        config.get("app.tagline", ""),
        chips=["JMeter 5.6+", "Rule engine (always on)",
               f"AI: {', '.join(caps.llm_providers)}" if ai_on else "AI: not configured",
               f"Mode: {caps.deployment}", "MCP-ready"]), unsafe_allow_html=True)

    capability_notice(caps)

    if not ai_on:
        st.warning(
            "**Running in rule mode.** Every feature works without an API key — "
            "analysis, script generation, reports and the CI gate are fully "
            "deterministic. Add a key in Settings (or run Ollama locally, free) "
            "to layer AI narratives and smarter naming on top.", icon="🔧")

    st.markdown("### What you can do here")
    cols = st.columns(4)
    for i, (title, icon, body) in enumerate(CARDS):
        with cols[i % 4]:
            st.markdown(f'<div class="po-card"><h4>{icon} {title}</h4><p>{body}</p></div>',
                        unsafe_allow_html=True)
            st.write("")

    st.markdown("### The two engines")
    left, right = st.columns(2)
    with left:
        st.markdown(
            '<div class="po-card"><h4>🔧 Rule engine — always available</h4>'
            '<p>Deterministic parsers, a YAML-driven findings engine, statistical '
            'analysis and template generators. No key, no network, no cost, '
            'reproducible output. This is the default and it is complete on its own.</p>'
            '</div>', unsafe_allow_html=True)
    with right:
        st.markdown(
            '<div class="po-card"><h4>🤖 AI engine — optional layer</h4>'
            '<p>Bring your own key (Anthropic, OpenAI, Azure, Gemini, Groq) or run '
            'Ollama locally for free. AI writes narratives, names transactions and '
            'refines generated code. Every AI call has a rule fallback, so a missing '
            'key or a failed request never blocks you.</p></div>',
            unsafe_allow_html=True)

    st.markdown("### Typical flow")
    st.code(
        "record  →  convert  →  run  →  analyse  →  gate  →  report  →  remember\n"
        " HAR       JMX        JTL     findings    CI/CD    HTML       PerfMemory",
        language="text")

    with st.expander("Use it from the terminal instead"):
        st.code(
            "python -m cli.perfctl doctor\n"
            "python -m cli.perfctl convert recording.har --users 100 -o testplan.jmx\n"
            "python -m cli.perfctl analyze results.jtl --report report.html\n"
            "python -m cli.perfctl compare baseline.jtl current.jtl\n"
            "python -m cli.perfgate results.jtl --profile strict_api --baseline base.jtl",
            language="bash")
