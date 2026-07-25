#!/usr/bin/env python3
"""perfgate — performance quality gate for CI/CD.

    python -m cli.perfgate results.jtl --profile web_api_default \
        --baseline baselines/main.jtl --markdown gate.md --junit gate.xml

Exit codes: 0 pass · 1 SLA breach · 2 regression · 3 error
Zero AI, zero network, fully deterministic — safe to run on any build agent.
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modules.devops.quality_gate import EXIT_ERROR, run_gate  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="perfgate",
        description="Evaluate load test results against an SLA profile and "
                    "an optional baseline. Returns a non-zero exit code on failure.")
    p.add_argument("results", help="Path to the JTL/CSV results file")
    p.add_argument("--profile", default="web_api_default",
                   help="SLA profile name from config/settings.yaml")
    p.add_argument("--baseline", help="Baseline results file for regression detection")
    p.add_argument("--threshold", type=float, default=10.0,
                   help="Regression threshold in percent (default: 10)")
    p.add_argument("--no-fail-on-regression", action="store_true",
                   help="Report regressions but do not fail the build")
    p.add_argument("--p95", type=float, help="Override p95 SLA in ms")
    p.add_argument("--p99", type=float, help="Override p99 SLA in ms")
    p.add_argument("--error-rate", type=float, help="Override error rate SLA in percent")
    p.add_argument("--min-tps", type=float, help="Minimum acceptable throughput")
    p.add_argument("--json", dest="json_out", help="Write the full result as JSON")
    p.add_argument("--markdown", dest="md_out", help="Write a Markdown summary")
    p.add_argument("--junit", dest="junit_out", help="Write JUnit XML")
    p.add_argument("--quiet", action="store_true", help="Suppress stdout summary")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    if not Path(args.results).exists():
        print(f"perfgate: results file not found: {args.results}", file=sys.stderr)
        return EXIT_ERROR

    overrides = {}
    if args.p95 is not None:
        overrides["p95_ms"] = args.p95
    if args.p99 is not None:
        overrides["p99_ms"] = args.p99
    if args.error_rate is not None:
        overrides["error_rate_pct"] = args.error_rate
    if args.min_tps is not None:
        overrides["min_throughput_tps"] = args.min_tps

    result = run_gate(
        args.results, profile=args.profile, sla_overrides=overrides or None,
        baseline_path=args.baseline, regression_threshold_pct=args.threshold,
        fail_on_regression=not args.no_fail_on_regression)

    if not args.quiet:
        a = result.analysis or {}
        print("=" * 62)
        print(f" PERFORMANCE GATE: {result.verdict}")
        print("=" * 62)
        if a:
            print(f" samples     {a.get('total_samples', 0):,}")
            print(f" duration    {a.get('duration_s', 0):,.0f}s")
            print(f" throughput  {a.get('throughput_tps', 0):,.2f} TPS")
            print(f" p90/p95/p99 {a.get('p90',0):,.0f} / {a.get('p95',0):,.0f} / "
                  f"{a.get('p99',0):,.0f} ms")
            print(f" error rate  {a.get('error_rate', 0):.2f}%")
        print("-" * 62)
        for reason in result.reasons:
            print(f" · {reason}")
        if result.findings:
            print("-" * 62)
            for f in result.findings[:6]:
                print(f" [{f['severity'].upper()}] {f['title']}")
        print("=" * 62)

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(result.dict(), indent=2, default=str),
                                       encoding="utf-8")
    if args.md_out:
        Path(args.md_out).write_text(result.to_markdown(), encoding="utf-8")
    if args.junit_out:
        Path(args.junit_out).write_text(result.to_junit(), encoding="utf-8")

    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
