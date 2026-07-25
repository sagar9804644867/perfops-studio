# Contributing

Thanks for considering it. The most valuable contributions, roughly in order:

1. **Rule packs** — new findings in `config/rules/`. Pure YAML, no Python required.
2. **APM adapters** — three methods in a subclass of `APMConnector`. See `docs/ARCHITECTURE.md`.
3. **MCP catalogue entries** — a block in `config/mcp_servers.yaml`.
4. **Load tool support** — the analyzer already accepts generic CSV; column aliases for Gatling, k6 or Locust exports live in `ALIASES` in `modules/perf/jtl_analyzer.py`.

## Ground rules

- **Nothing may require an API key.** If you add an AI path, add its rule fallback in the same pull request.
- **Connectors return errors, they don't raise.** A misconfigured integration must never crash a page.
- **Tests run offline.** No network, no JMeter, no key.

## Setup

```bash
pip install -r requirements-dev.txt
pytest -q
ruff check .
```
