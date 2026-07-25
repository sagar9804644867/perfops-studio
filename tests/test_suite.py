"""Test suite. Runs offline, no API key, no JMeter — same as the rule engine."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.rules.engine import RuleError, evaluate, safe_eval
from modules.devops.container_gen import ContainerSpec, generate_all
from modules.devops.log_analyzer import analyse as analyse_log
from modules.devops.pipeline_gen import PipelineSpec, generate as gen_pipeline
from modules.devops.quality_gate import run_gate
from modules.devops.release_scorecard import score
from modules.memory.store import Lesson, PerfMemory
from modules.perf.comparator import compare
from modules.perf.har_to_jmx import convert, validate_jmx
from modules.perf.jtl_analyzer import analyse_file
from modules.perf.load_patterns import LoadShape, preset
from modules.perf.nfr_builder import WorkloadInput, workload_model

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


# --- rule engine safety -----------------------------------------------------
def test_safe_eval_arithmetic_and_logic():
    assert safe_eval("p95 > 3000 and errors < 2", {"p95": 4000, "errors": 1}) is True
    assert safe_eval("max(a, b)", {"a": 3, "b": 9}) == 9


def test_safe_eval_blocks_code_execution():
    with pytest.raises(RuleError):
        safe_eval("__import__('os').system('echo pwned')", {})
    with pytest.raises(RuleError):
        safe_eval("open('/etc/passwd')", {})


def test_rules_fire_and_sort_by_severity():
    pack = {"rules": [
        {"id": "low", "when": "x > 1", "severity": "low", "title": "L", "message": "m"},
        {"id": "crit", "when": "x > 1", "severity": "critical", "title": "C", "message": "m"},
    ]}
    found = evaluate(pack, {"x": 5})
    assert [f.severity for f in found] == ["critical", "low"]


def test_unknown_variable_skips_rule_instead_of_crashing():
    pack = {"rules": [{"id": "a", "when": "nonexistent > 1", "severity": "low",
                       "title": "T", "message": "m"}]}
    assert evaluate(pack, {"x": 1}) == []


# --- analysis ---------------------------------------------------------------
def test_analyse_sample_results():
    analysis = analyse_file((SAMPLES / "sample_results.jtl").read_bytes(),
                            "sample_results.jtl")
    assert analysis.total_samples == 4000
    assert analysis.p95 > analysis.median
    assert analysis.p99 >= analysis.p95
    assert len(analysis.transactions) == 4
    assert analysis.verdict in ("PASS", "FAIL")
    assert analysis.timeline


def test_analysis_rule_context_is_complete():
    analysis = analyse_file((SAMPLES / "sample_results.jtl").read_bytes(), "s")
    ctx = analysis.rule_context()
    for key in ("p95", "error_rate", "throughput", "sla_p95", "apdex"):
        assert key in ctx


def test_missing_response_time_column_is_a_clear_error():
    with pytest.raises(ValueError, match="response-time column"):
        analyse_file(b"a,b\n1,2\n", "bad.csv")


# --- comparison and gate ----------------------------------------------------
def test_comparator_detects_regression():
    base = analyse_file((SAMPLES / "sample_results.jtl").read_bytes(), "base")
    curr = analyse_file((SAMPLES / "sample_results_regressed.jtl").read_bytes(), "curr")
    result = compare(base, curr, threshold_pct=10.0)
    assert result["verdict"] == "FAIL"
    assert result["regression_count"] > 0


def test_quality_gate_exit_codes():
    result = run_gate(SAMPLES / "sample_results.jtl", profile="strict_api")
    assert result.exit_code == 1 and not result.passed
    assert result.to_markdown().startswith("## Performance gate")
    assert result.to_junit().startswith("<?xml")


def test_quality_gate_handles_missing_file():
    result = run_gate("/nonexistent/file.jtl")
    assert result.exit_code == 3


# --- script generation ------------------------------------------------------
def test_har_to_jmx_produces_valid_plan():
    result = convert((SAMPLES / "sample_recording.har").read_bytes(),
                     preset("ramp", 25), use_ai=False)
    ok, _ = validate_jmx(result.jmx)
    assert ok
    # static asset and analytics beacon must be filtered out
    assert result.dropped == 2
    assert len(result.samplers) == 5


def test_correlation_detects_tokens():
    result = convert((SAMPLES / "sample_recording.har").read_bytes(),
                     preset("ramp", 10), use_ai=False)
    names = {c["name"] for c in result.correlations}
    assert "access_token" in names or "sessionId" in names
    assert any(c["confidence"] >= 0.8 for c in result.correlations)


def test_invalid_jmx_is_rejected():
    ok, message = validate_jmx("<jmeterTestPlan><unclosed></jmeterTestPlan>")
    assert not ok


def test_load_shapes_stay_within_bounds():
    for pattern in ("smoke", "ramp", "step", "spike", "soak", "breakpoint", "sawtooth"):
        shape = preset(pattern, 100)
        _, users = shape.series()
        assert min(users) >= 0
        assert max(users) <= shape.users + 1


# --- workload modelling -----------------------------------------------------
def test_littles_law_model():
    model = workload_model(WorkloadInput(10000, 20, 1.0, 20, 5))
    assert model["design_virtual_users"] > 0
    assert model["design_tps"] >= model["steady_tps"]


# --- devops -----------------------------------------------------------------
@pytest.mark.parametrize("platform", ["github", "gitlab", "azure"])
def test_pipelines_are_valid_yaml(platform):
    import yaml
    out = gen_pipeline(PipelineSpec(platform=platform))
    assert yaml.safe_load(out["content"])


def test_container_artifacts_are_valid():
    import yaml
    files = generate_all(ContainerSpec(workers=2))
    assert "FROM eclipse-temurin" in files["Dockerfile"]
    assert yaml.safe_load(files["docker-compose.yml"])
    assert len(list(yaml.safe_load_all(files["k8s-distributed-jmeter.yaml"]))) >= 4


def test_log_analyzer_clusters_and_names_patterns():
    report = analyse_log((SAMPLES / "sample_app.log").read_text(), min_level="WARN")
    assert report["total_lines"] > 0
    assert report["known_issues"]
    names = {i["matched_issue"] for i in report["known_issues"]}
    assert names & {"Connection pool exhausted", "GC pressure", "Timeout", "Auth failure"}


def test_release_scorecard_is_bounded():
    analysis = analyse_file((SAMPLES / "sample_results.jtl").read_bytes(), "s")
    result = score(analysis=analysis.dict(), apm_ok=True)
    assert 0 <= result["total_score"] <= 100
    assert result["recommendation"] in ("GO", "GO WITH CONDITIONS", "NO GO")


# --- memory -----------------------------------------------------------------
def test_memory_roundtrip_and_search(tmp_path):
    memory = PerfMemory(tmp_path / "test.db")
    memory.add(Lesson(symptom="Connection pool exhausted under load",
                      root_cause="pool too small", fix="raise max size",
                      category="database"))
    memory.add(Lesson(symptom="Certificate expired on the gateway",
                      root_cause="renewal missed", fix="rotate cert",
                      category="infrastructure"))
    hits = memory.search("database connections running out", top_k=1)
    assert hits and "pool" in hits[0][0].symptom.lower()
    assert memory.stats()["total"] == 2
    assert len(json.loads(memory.export_json())) == 2


# --- dual engine contract ---------------------------------------------------
def test_router_falls_back_to_rules_without_a_key():
    from core.llm.router import LLMRouter
    router = LLMRouter()
    result = router.call("system", "user", fallback=lambda: "deterministic output")
    if not router.ai_available:
        assert result.engine == "rule"
        assert result.text == "deterministic output"


def test_forced_rule_mode_never_calls_ai():
    from core.llm.router import LLMRouter
    result = LLMRouter().call("s", "u", fallback=lambda: "rules", force_rule=True)
    assert result.engine == "rule"
