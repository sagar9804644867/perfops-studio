# Deployment

## Local (full mode — everything works)

```bash
git clone https://github.com/<your-username>/perfops-studio.git
cd perfops-studio
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # set JMETER_HOME
streamlit run app.py
```

Verify with `python -m cli.perfctl doctor`.

**Prerequisites for execution:** Java 11+ and JMeter 5.6+. Everything else works without them.

## Streamlit Community Cloud (studio mode)

Free, public, and the fastest way to share the app.

1. Push to GitHub.
2. [share.streamlit.io](https://share.streamlit.io) → **New app** → select repo, branch `main`, file `app.py`.
3. Add secrets if you want AI:
   ```toml
   ANTHROPIC_API_KEY = "sk-ant-..."
   ```
4. Deploy.

**Expect studio mode.** Community Cloud provides no Java, Node or Playwright, so the Run Center is disabled. This is detected automatically and stated in the UI rather than failing at runtime.

Also note: the container filesystem is ephemeral. PerfMemory and saved scripts reset when the app sleeps. For a persistent knowledge base, export from the PerfMemory page and commit the JSON, or run locally.

## Docker

```bash
docker build -t perfops-studio .
docker run -p 8501:8501 --env-file .env perfops-studio
```

The image includes Java and JMeter, so it runs in **full mode** — useful as a build agent.

## As a CI dependency

You don't need the UI in a pipeline. Install requirements and call the gate:

```yaml
- run: pip install -r requirements.txt
- run: python -m cli.perfgate results.jtl --profile strict_api --junit gate.xml
```

`perfgate` makes no network calls and needs no key.

## Distributed load generation

Generate the manifests from the DevOps Center, or:

```bash
python -m cli.perfctl containers --workers 5 --namespace perf -o ./deploy
kubectl apply -f deploy/k8s-distributed-jmeter.yaml
```

Sizing guidance: roughly one injector per 500–1000 virtual users, and watch injector CPU. Above 80% you are measuring the injector, not the system under test.
