#!/usr/bin/env python3
"""perfctl — the suite's command line, for people who live in a terminal.

    perfctl analyze results.jtl --report report.html
    perfctl convert recording.har --users 100 --pattern step -o testplan.jmx
    perfctl compare baseline.jtl current.jtl
    perfctl pipeline github --users 200 -o .github/workflows/perf.yml
    perfctl containers --workers 4 -o ./deploy
    perfctl logs app.log
    perfctl memory search "empty jtl"
    perfctl doctor
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import mode  # noqa: E402


def cmd_analyze(args) -> int:
    from modules.devops.quality_gate import sla_profile
    from modules.perf.jtl_analyzer import analyse_file
    from modules.perf.rca import findings, narrative
    from modules.reporting.report import html_report, markdown_report

    analysis = analyse_file(Path(args.results).read_bytes(), args.results,
                            sla=sla_profile(args.profile))
    print(analysis.summary_text())
    found = findings(analysis)
    if found:
        print("\nFindings:")
        for f in found:
            print(f"  [{f.severity.upper()}] {f.title} — {f.message}")

    if args.report:
        text = ""
        if args.ai:
            result = narrative(analysis)
            text = result["text"]
            print(f"\n(narrative engine: {result['engine']})")
        out = Path(args.report)
        content = (markdown_report(analysis.dict(), narrative=text,
                                   findings=[f.dict() for f in found])
                   if out.suffix == ".md"
                   else html_report(analysis.dict(), narrative=text,
                                    findings=[f.dict() for f in found]))
        out.write_text(content, encoding="utf-8")
        print(f"\nReport written to {out}")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(analysis.dict(), indent=2, default=str),
                                       encoding="utf-8")
    return 0 if analysis.verdict == "PASS" else 1


def cmd_convert(args) -> int:
    from modules.perf.har_to_jmx import convert
    from modules.perf.load_patterns import preset

    shape = preset(args.pattern, args.users)
    result = convert(Path(args.har).read_bytes(), shape, test_name=args.name,
                     use_ai=args.ai, use_ultimate=args.ultimate)
    for note in result.notes:
        print(f"  {note}")
    Path(args.output).write_text(result.jmx, encoding="utf-8")
    print(f"\nJMX written to {args.output}  ({len(result.samplers)} samplers, "
          f"{len(result.correlations)} correlations, engine={result.engine})")
    return 0


def cmd_compare(args) -> int:
    from modules.devops.quality_gate import sla_profile
    from modules.perf.comparator import compare
    from modules.perf.jtl_analyzer import analyse_file

    sla = sla_profile(args.profile)
    base = analyse_file(Path(args.baseline).read_bytes(), args.baseline, sla=sla)
    curr = analyse_file(Path(args.current).read_bytes(), args.current, sla=sla)
    result = compare(base, curr, args.threshold)
    print(result["summary"])
    return 0 if result["verdict"] == "PASS" else 2


def cmd_pipeline(args) -> int:
    from modules.devops.pipeline_gen import PipelineSpec, generate

    out = generate(PipelineSpec(platform=args.platform, users=args.users,
                                duration_s=args.duration, jmx_path=args.jmx,
                                sla_profile=args.profile))
    target = Path(args.output) if args.output else Path(out["filename"])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(out["content"], encoding="utf-8")
    print(f"Wrote {target}")
    return 0


def cmd_containers(args) -> int:
    from modules.devops.container_gen import ContainerSpec, generate_all

    files = generate_all(ContainerSpec(workers=args.workers, namespace=args.namespace))
    outdir = Path(args.output)
    outdir.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (outdir / name).write_text(content, encoding="utf-8")
        print(f"Wrote {outdir / name}")
    return 0


def cmd_logs(args) -> int:
    from modules.devops.log_analyzer import analyse
    report = analyse(Path(args.logfile).read_text(encoding="utf-8", errors="replace"),
                     min_level=args.level)
    print(report["summary"])
    return 0


def cmd_memory(args) -> int:
    from modules.memory.store import Lesson, PerfMemory, seed_if_empty
    memory = PerfMemory()
    seed_if_empty(memory)
    if args.action == "search":
        hits = memory.search(" ".join(args.terms), top_k=args.top)
        if not hits:
            print("No matching lessons.")
        for lesson, score in hits:
            print(f"\n[{score:.3f}] {lesson.symptom}")
            if lesson.root_cause:
                print(f"   cause: {lesson.root_cause}")
            if lesson.fix:
                print(f"   fix:   {lesson.fix}")
    elif args.action == "add":
        lesson_id = memory.add(Lesson(symptom=args.symptom, root_cause=args.cause,
                                      fix=args.fix, category=args.category))
        print(f"Stored lesson #{lesson_id}")
    elif args.action == "stats":
        print(json.dumps(memory.stats(), indent=2))
    elif args.action == "export":
        print(memory.export_json())
    return 0


def cmd_doctor(args) -> int:
    caps = mode.detect(deep=True)
    print("PerfOps Studio — environment check\n" + "-" * 40)
    checks = [
        ("Java", caps.java, "needed to execute JMeter"),
        ("JMeter", caps.jmeter, "set JMETER_HOME or add jmeter/bin to PATH"),
        ("Node.js", caps.node, "needed for Playwright recording"),
        ("Docker", caps.docker, "needed for distributed load generation"),
        ("kubectl", caps.kubectl, "needed for the Kubernetes helpers"),
        ("Git", caps.git, "used by the DevOps helpers"),
    ]
    for name, ok, hint in checks:
        print(f"  [{'ok ' if ok else '-- '}] {name:10} {'' if ok else hint}")
    print(f"\n  AI providers configured: "
          f"{', '.join(caps.llm_providers) if caps.llm_providers else 'none (rule mode)'}")
    print(f"  Deployment mode: {caps.deployment}")
    if caps.deployment == "studio":
        print("\n  Studio mode: generate scripts, analyse results, build reports "
              "and DevOps artefacts.\n  Install Java + JMeter to unlock test execution.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="perfctl",
                                description="PerfOps Studio command line")
    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("analyze", help="Analyse a results file")
    a.add_argument("results")
    a.add_argument("--profile", default="web_api_default")
    a.add_argument("--report", help="Write an HTML or Markdown report")
    a.add_argument("--json", dest="json_out")
    a.add_argument("--ai", action="store_true", help="Add an AI narrative if a key is configured")
    a.set_defaults(func=cmd_analyze)

    c = sub.add_parser("convert", help="Convert a HAR file into a JMeter test plan")
    c.add_argument("har")
    c.add_argument("-o", "--output", default="testplan.jmx")
    c.add_argument("--users", type=int, default=50)
    c.add_argument("--pattern", default="ramp",
                   choices=["smoke", "ramp", "step", "spike", "soak",
                            "breakpoint", "sawtooth"])
    c.add_argument("--name", default="PerfOps Test Plan")
    c.add_argument("--ultimate", action="store_true", help="Use Ultimate Thread Group")
    c.add_argument("--ai", action="store_true", help="Use AI for transaction naming")
    c.set_defaults(func=cmd_convert)

    cmp_ = sub.add_parser("compare", help="Compare two runs")
    cmp_.add_argument("baseline")
    cmp_.add_argument("current")
    cmp_.add_argument("--threshold", type=float, default=10.0)
    cmp_.add_argument("--profile", default="web_api_default")
    cmp_.set_defaults(func=cmd_compare)

    pl = sub.add_parser("pipeline", help="Generate a CI/CD pipeline")
    pl.add_argument("platform", choices=["github", "gitlab", "jenkins", "azure"])
    pl.add_argument("-o", "--output")
    pl.add_argument("--users", type=int, default=50)
    pl.add_argument("--duration", type=int, default=900)
    pl.add_argument("--jmx", default="tests/testplan.jmx")
    pl.add_argument("--profile", default="web_api_default")
    pl.set_defaults(func=cmd_pipeline)

    ct = sub.add_parser("containers", help="Generate Docker and Kubernetes artefacts")
    ct.add_argument("-o", "--output", default="deploy")
    ct.add_argument("--workers", type=int, default=3)
    ct.add_argument("--namespace", default="perf")
    ct.set_defaults(func=cmd_containers)

    lg = sub.add_parser("logs", help="Cluster and triage a log file")
    lg.add_argument("logfile")
    lg.add_argument("--level", default="WARN")
    lg.set_defaults(func=cmd_logs)

    mem = sub.add_parser("memory", help="Query the lessons-learned store")
    mem.add_argument("action", choices=["search", "add", "stats", "export"])
    mem.add_argument("terms", nargs="*")
    mem.add_argument("--top", type=int, default=5)
    mem.add_argument("--symptom", default="")
    mem.add_argument("--cause", default="")
    mem.add_argument("--fix", default="")
    mem.add_argument("--category", default="general")
    mem.set_defaults(func=cmd_memory)

    doc = sub.add_parser("doctor", help="Check what this machine can do")
    doc.set_defaults(func=cmd_doctor)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
