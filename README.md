# ⚡ PerfOps Studio

**An open-source performance engineering and DevOps suite that works with or without AI.**

Every feature has two engines. The **rule engine** is deterministic, offline and free — no API key, no network, no cost, reproducible output. The **AI engine** is an optional layer on top: bring your own key, or run Ollama locally for free. If AI is unavailable or a call fails, the rule engine takes over silently and the output is still complete.

> Most AI tools stop working the moment you remove the API key. This one doesn't.

---

## What it does

| Area | Capability |
|---|---|
| **Script generation** | HAR → JMeter JMX with automatic correlation detection (JWT, CSRF, UUID, session tokens, HTML hidden fields). Plain-English test case → Playwright recorder script. |
| **Load design** | Seven load shapes — smoke, ramp, step, spike, soak, breakpoint, sawtooth — with live preview and both standard and Ultimate Thread Group XML. |
| **Execution** | Headless JMeter runs with live streaming output and result validation that catches the "exit code 0 but zero samples" trap. |
| **Analysis** | Percentiles, per-transaction verdicts, Apdex, error clustering, timeline correlation, and a YAML-driven findings engine. |
| **Regression** | Baseline vs current comparison at metric and transaction level. |
| **Observability** | Vendor-neutral APM connectors: Datadog, Dynatrace, New Relic, AppDynamics, Prometheus, plus an offline Grafana CSV path. |
| **DevOps** | CI/CD pipeline generation for four platforms, a `perfgate` quality gate, Docker and Kubernetes distributed-injector manifests, log triage, and a release readiness scorecard. |
| **Knowledge** | PerfMemory — a searchable lessons-learned store in a single SQLite file. No Postgres, no pgvector, no embedding API. |
| **Extensibility** | MCP Hub — register any MCP server and export a config block for Claude Desktop, Claude Code, Cursor or VS Code. |

---

## Quick start

```bash
git clone https://github.com/<your-username>/perfops-studio.git
cd perfops-studio
pip install -r requirements.txt
streamlit run app.py
```

That's it. No API key required. Open http://localhost:8501 and upload `samples/sample_results.jtl` to see it work.

To unlock test execution, install Java 11+ and JMeter 5.6+, then:

```bash
cp .env.example .env
# set JMETER_HOME=/opt/apache-jmeter-5.6.3
python -m cli.perfctl doctor    # tells you exactly what is and isn't available
```

---

## The two engines

```
                       ┌──────────────────────────────┐
   Your input  ───────▶│         LLM Router           │
                       │  anthropic · openai · azure  │
                       │  gemini · groq · ollama      │
                       └──────────────┬───────────────┘
                                      │ key present?
                        ┌─────────────┴─────────────┐
                    yes │                           │ no / call failed
                        ▼                           ▼
              ┌──────────────────┐       ┌────────────────────────┐
              │   AI narrative   │       │   Rule engine          │
              │   AI naming      │       │   YAML findings        │
              │   AI refinement  │       │   deterministic build  │
              └────────┬─────────┘       └───────────┬────────────┘
                       └────────────┬────────────────┘
                                    ▼
                    Same output contract, tagged with
                    which engine actually produced it
```

**Rule mode is not a degraded fallback.** It is the default and it is complete: statistical analysis, correlation detection, JMX generation, pipeline templates, log clustering, release scoring and the CI gate are all deterministic by design. AI adds prose and better naming — it never gates functionality.

---

## Deployment modes

The app detects what the host can do and adapts:

| Mode | Where | What works |
|---|---|---|
| **Studio** | Streamlit Community Cloud, any host without Java | Script generation, results analysis, reporting, comparison, APM, all DevOps generators, quality gate, MCP Hub, PerfMemory |
| **Full** | Your laptop, a build agent, a container | Everything above **plus** live JMeter execution |

Streamlit Community Cloud has no Java, Node or Playwright, so test execution is unavailable there by design. Generate scripts in the cloud, run them locally or in the pipeline the app generates for you, then bring the JTL back for analysis.

---

## Use it from CI

The quality gate is a standalone CLI with no AI, no network and no state. Drop it into any pipeline:

```bash
python -m cli.perfgate results.jtl \
  --profile web_api_default \
  --baseline baselines/main.jtl \
  --threshold 10 \
  --markdown gate-summary.md \
  --junit gate-junit.xml
```

Exit codes: `0` pass · `1` SLA breach · `2` regression · `3` error.

The DevOps Center generates the whole workflow for GitHub Actions, GitLab CI, Jenkins or Azure DevOps — including PR comments and JUnit publishing.

---

## Command line

```bash
perfctl doctor                                       # what can this machine do?
perfctl convert recording.har --users 100 -o test.jmx
perfctl analyze results.jtl --report report.html
perfctl compare baseline.jtl current.jtl
perfctl pipeline github --users 200
perfctl containers --workers 4 -o ./deploy
perfctl logs application.log
perfctl memory search "empty jtl file"
```

(Invoke as `python -m cli.perfctl <command>`.)

---

## Configuration

Everything is YAML or environment variables. No code changes needed to customise.

| I want to change... | Edit this |
|---|---|
| SLA thresholds | `config/settings.yaml` → `sla_profiles` |
| Performance findings and remediation advice | `config/rules/bottleneck_rules.yaml` |
| DevOps findings | `config/rules/devops_rules.yaml` |
| Built-in MCP server catalogue | `config/mcp_servers.yaml` |
| API keys, JMeter path, proxy CA | `.env` (see `.env.example`) |
| Colours, fonts, branding | `ui/theme.py` and `.streamlit/config.toml` |
| AI prompts | `core/llm/prompts.py` |

Adding a rule is pure YAML:

```yaml
- id: my_custom_check
  when: "p99 > 8000 and error_rate < 1"
  severity: high
  title: "Tail latency without errors"
  message: "p99 is {p99:.0f} ms while errors stay at {error_rate:.2f}%."
  remediation:
    - "Slow but successful requests usually mean queueing, not failure."
```

Expressions run through a whitelisted AST evaluator — no `eval`, no imports, no attribute access.

---

## Project layout

```
perfops-studio/
├── app.py                      # Streamlit entry point and router
├── core/
│   ├── config.py               # YAML + .env + secrets, precedence resolved
│   ├── mode.py                 # engine mode + host capability detection
│   ├── llm/                    # multi-provider router, providers, prompts
│   ├── rules/engine.py         # safe expression evaluator + findings
│   └── mcp/                    # server registry and connectivity probe
├── modules/
│   ├── perf/                   # HAR→JMX, correlation, load shapes, runner,
│   │                           #   JTL analyzer, comparator, RCA, NFR builder
│   ├── apm/                    # vendor-neutral connectors
│   ├── devops/                 # quality gate, pipelines, containers,
│   │                           #   log triage, release scorecard
│   ├── memory/                 # PerfMemory (SQLite + TF-IDF)
│   └── reporting/              # charts + self-contained HTML/Markdown reports
├── ui/pages/                   # ten Streamlit pages
├── cli/                        # perfgate (CI) and perfctl (general)
├── config/                     # settings, rule packs, MCP catalogue
├── samples/                    # working sample data
└── tests/                      # 24 tests, all offline
```

---

## Deploying to Streamlit Community Cloud

1. Push this repo to GitHub (public or private).
2. Go to [share.streamlit.io](https://share.streamlit.io) → **New app**.
3. Point it at your repo, branch `main`, main file `app.py`.
4. Optionally add secrets under **App settings → Secrets**:
   ```toml
   ANTHROPIC_API_KEY = "sk-ant-..."
   ```
5. Deploy. The app will report **studio mode** — that's expected and correct.

---

## Running the tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

All 24 tests run offline with no API key and no JMeter installation — the same guarantee the rule engine makes to users.

---

## Contributing

Issues and pull requests are welcome. The most useful contributions are new rule packs (pure YAML, no code), new APM adapters (implement three methods in `modules/apm/base.py`), and new MCP server entries for the catalogue.

Related project worth knowing about: [canyonlabz/mcp-perf-suite](https://github.com/canyonlabz/mcp-perf-suite) takes the MCP-server-per-capability approach. PerfOps Studio is the complementary shape — one application with an MCP registry — and the two work well together.

---

## Licence

MIT. See [LICENSE](LICENSE).

Built for performance engineers, SREs and DevOps engineers who want their tooling to keep working when the API key runs out.
