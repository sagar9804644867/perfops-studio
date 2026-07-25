# Roadmap

## Shipped in 1.0
- Dual engine (rule + AI) with per-call fallback and engine tagging
- HAR → JMX with correlation detection
- JTL analyzer, comparator, YAML findings engine
- `perfgate` CI quality gate with JUnit and Markdown output
- Pipeline generators for GitHub Actions, GitLab CI, Jenkins, Azure DevOps
- Docker and Kubernetes distributed injector manifests
- Log triage with named failure patterns
- Release readiness scorecard
- APM connectors: Datadog, Dynatrace, New Relic, AppDynamics, Prometheus, Grafana CSV
- PerfMemory on SQLite with TF-IDF search
- MCP Hub with registry, probe and config export

## Next
- [ ] Native k6, Gatling and Locust result parsing
- [ ] JMX → k6 script translation
- [ ] Scheduled runs with trend history across many executions
- [ ] Expose the suite's own tools as an MCP server (`perfctl mcp`)
- [ ] Terraform module for ephemeral cloud injectors
- [ ] Chaos/fault-injection helpers alongside load
- [ ] SLO burn-rate calculator fed by the analyzer
- [ ] Optional embeddings backend for PerfMemory at larger corpus sizes
