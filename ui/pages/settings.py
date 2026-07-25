import os

import streamlit as st

from core import config, mode
from core.paths import WORKSPACE
from ui.components import capability_notice

PROVIDER_HELP = {
    "anthropic": ("ANTHROPIC_API_KEY", "console.anthropic.com"),
    "openai": ("OPENAI_API_KEY", "platform.openai.com"),
    "azure_openai": ("AZURE_OPENAI_API_KEY", "your Azure portal (also set endpoint and deployment)"),
    "google": ("GOOGLE_API_KEY", "aistudio.google.com"),
    "groq": ("GROQ_API_KEY", "console.groq.com"),
    "ollama": ("OLLAMA_HOST", "install Ollama locally — free, no key, fully offline"),
}


def render():
    st.header("🔧 Settings")

    caps = mode.detect(deep=True)
    capability_notice(caps)

    st.markdown("### Engine mode")
    st.radio(
        "How should the suite behave?",
        ["auto", "ai", "rule"], key="engine_mode", horizontal=True,
        format_func=lambda m: {"auto": "Auto — use AI when a key exists",
                               "ai": "AI preferred",
                               "rule": "Rule engine only"}[m])
    st.caption("Rule mode is complete on its own: analysis, findings, script "
               "generation, reports and the CI gate all work with no key and no "
               "network. AI adds narratives and naming on top.")

    providers = caps.llm_providers
    if providers:
        st.success(f"AI providers detected: {', '.join(providers)}")
        st.selectbox("Preferred provider", ["auto"] + providers, key="llm_provider")
    else:
        st.info("No AI provider configured — running in rule mode.")

    st.markdown("### API keys")
    st.caption("Keys are read from environment variables, a local `.env`, or "
               "Streamlit secrets. This app never writes your key to disk and "
               "never sends it anywhere except the provider you choose.")
    rows = []
    for provider, (env_var, where) in PROVIDER_HELP.items():
        rows.append({"Provider": provider, "Variable": env_var,
                     "Configured": "yes" if config.api_key(provider) else "no",
                     "Get it from": where})
    st.dataframe(rows, use_container_width=True, hide_index=True)

    with st.expander("Local setup (.env)"):
        st.code("""# copy .env.example to .env and fill in what you have
ANTHROPIC_API_KEY=sk-ant-...
# or, entirely free and offline:
OLLAMA_HOST=http://localhost:11434

JMETER_HOME=/opt/apache-jmeter-5.6.3
JVM_ARGS=-Xms1g -Xmx4g""", language="bash")

    with st.expander("Streamlit Community Cloud (secrets)"):
        st.code("""# App settings -> Secrets
ANTHROPIC_API_KEY = "sk-ant-..."
""", language="toml")
        st.caption("Deployed on Community Cloud the app runs in **studio mode**: "
                   "no Java, so no test execution. Script generation, analysis, "
                   "reporting and all DevOps generators work normally.")

    st.markdown("### Environment")
    st.dataframe(
        [{"Capability": k, "Available": v} for k, v in caps.as_dict().items()
         if isinstance(v, bool)] +
        [{"Capability": "deployment mode", "Available": caps.deployment}],
        use_container_width=True, hide_index=True)
    st.caption(f"Workspace: `{WORKSPACE}`")

    st.markdown("### SLA profiles")
    profiles = config.settings().get("sla_profiles", {})
    st.dataframe([{"Profile": name, **values} for name, values in profiles.items()],
                 use_container_width=True, hide_index=True)
    st.caption("Edit `config/settings.yaml` to add your own. Rule packs live in "
               "`config/rules/` — plain YAML, no code required.")

    if st.button("Reset session state"):
        for key in list(st.session_state):
            if key not in ("page",):
                del st.session_state[key]
        st.rerun()
