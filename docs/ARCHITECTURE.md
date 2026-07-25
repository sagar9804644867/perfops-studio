# Architecture

## Design principles

1. **Every AI path has a deterministic fallback.** No feature is gated behind an API key. The rule engine is the default, not a consolation prize.
2. **Structured plans, not free-form generation.** The AI returns validated JSON that a deterministic builder assembles into XML. A hallucinating model cannot produce a malformed test plan.
3. **Fail visibly, degrade gracefully.** Connectors return typed error messages rather than raising. A broken page never takes down the app.
4. **Configuration over code.** SLA profiles, findings rules and the MCP catalogue are YAML. Contributors do not need to read Python to extend the suite.
5. **Honest about the host.** Capabilities are detected at runtime; the UI never offers an action the machine cannot perform.

## Layers

```
┌──────────────────────────────────────────────────────────────┐
│ PRESENTATION — Streamlit (app.py + ui/)                      │
│ Dashboard · Script Studio · Run Center · Analyzer · Compare   │
│ APM · DevOps Center · MCP Hub · PerfMemory · Settings        │
└────────────────────────────┬─────────────────────────────────┘
                             ▼
┌──────────────────────────────────────────────────────────────┐
│ ORCHESTRATION — core/                                        │
│ config · mode (capability detection) · llm/router · rules/    │
│ engine (safe AST evaluator) · mcp/registry                   │
└────────────────────────────┬─────────────────────────────────┘
                             ▼
┌──────────────────────────────────────────────────────────────┐
│ CAPABILITIES — modules/                                      │
│ perf/ · apm/ · devops/ · memory/ · reporting/                │
└────────────────────────────┬─────────────────────────────────┘
                             ▼
┌──────────────────────────────────────────────────────────────┐
│ INTERFACES — cli/ (perfgate, perfctl) · MCP · HTTP           │
└──────────────────────────────────────────────────────────────┘
```

## The pipeline

| Stage | Owner | Input | Output |
|---|---|---|---|
| 1. Describe / record | `spec_to_plan.py` | test case text | Playwright script → HAR |
| 2. Convert | `har_to_jmx.py` + `correlation.py` | HAR | validated JMX |
| 3. Shape | `load_patterns.py` | pattern + users | thread group XML |
| 4. Execute | `jmeter_runner.py` | JMX | JTL + HTML dashboard |
| 5. Analyse | `jtl_analyzer.py` + `rca.py` | JTL | Analysis + findings |
| 6. Compare | `comparator.py` | two JTLs | deltas + verdict |
| 7. Gate | `quality_gate.py` | JTL + SLA | exit code + JUnit |
| 8. Report | `reporting/` | Analysis | self-contained HTML |
| 9. Remember | `memory/store.py` | symptom + fix | searchable lesson |

## Why no vector database

The reference implementations of this pattern reach for Postgres with pgvector and an embedding API. That is a real dependency chain: a database to run, a key to hold, a network call per query. For a corpus of a few hundred short technical lessons, TF-IDF cosine similarity with light stemming retrieves comparably well and runs in pure Python against one SQLite file. The whole knowledge base exports to a single JSON document you can email to a colleague.

If the corpus grows past a few thousand entries, swapping in embeddings means implementing one function — `search()` in `modules/memory/store.py`. Nothing else changes.

## Extending

**A new APM vendor:** subclass `APMConnector`, implement `field_spec()`, `test_connection()` and `fetch()`, register in `REGISTRY`. The UI renders the form from `field_spec()` automatically.

**A new finding:** add a YAML block to `config/rules/bottleneck_rules.yaml`. Available variables come from `Analysis.rule_context()`.

**A new LLM provider:** subclass `BaseProvider`, implement `available()` and `complete()`, register in `core/llm/providers.REGISTRY`.

**A new page:** create `ui/pages/<name>.py` with a `render()` function, add it to `PAGES` and `GROUPS` in `app.py`.
