"""Self-contained HTML / Markdown report generation."""
from __future__ import annotations
import html
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.paths import REPORTS_DIR
from modules.reporting import charts as chartlib

CSS = """
:root{--fg:#212529;--muted:#6c757d;--line:#dee2e6;--pri:#2f6feb;--ok:#2f9e44;--bad:#c92a2a;--warn:#f08c00;--bg:#fff}
*{box-sizing:border-box}
body{margin:0;font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:var(--fg);background:#f6f7f9}
.wrap{max-width:1040px;margin:0 auto;padding:32px 24px 64px;background:var(--bg)}
header{border-bottom:3px solid var(--pri);padding-bottom:18px;margin-bottom:28px}
h1{margin:0 0 6px;font-size:27px;letter-spacing:-.3px}
h2{margin:36px 0 12px;font-size:19px;padding-bottom:6px;border-bottom:1px solid var(--line)}
h3{margin:22px 0 8px;font-size:15px}
.sub{color:var(--muted);font-size:13px}
.verdict{display:inline-block;padding:5px 14px;border-radius:4px;font-weight:700;letter-spacing:.4px;color:#fff;font-size:13px}
.pass{background:var(--ok)}.fail{background:var(--bad)}.warnb{background:var(--warn)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:18px 0}
.card{border:1px solid var(--line);border-radius:6px;padding:12px 14px;background:#fff}
.card .k{font-size:11px;text-transform:uppercase;letter-spacing:.6px;color:var(--muted)}
.card .v{font-size:22px;font-weight:600;margin-top:3px}
.card .m{font-size:11px;color:var(--muted)}
table{width:100%;border-collapse:collapse;margin:14px 0;font-size:13.5px}
th{background:#f1f3f5;text-align:left;padding:8px 10px;border-bottom:2px solid var(--line);font-weight:600}
td{padding:7px 10px;border-bottom:1px solid var(--line)}
tr:hover td{background:#fafbfc}
.tag{padding:2px 7px;border-radius:3px;font-size:11px;font-weight:600;color:#fff}
img{max-width:100%;border:1px solid var(--line);border-radius:6px;margin:10px 0}
.finding{border-left:4px solid var(--warn);background:#fff9e6;padding:10px 14px;margin:10px 0;border-radius:0 4px 4px 0}
.finding.critical,.finding.high{border-color:var(--bad);background:#fff5f5}
.finding.low,.finding.info{border-color:var(--pri);background:#f1f6ff}
.finding .t{font-weight:600;margin-bottom:3px}
pre{background:#f8f9fa;border:1px solid var(--line);border-radius:5px;padding:12px;overflow-x:auto;font-size:12.5px;line-height:1.5}
footer{margin-top:44px;padding-top:14px;border-top:1px solid var(--line);color:var(--muted);font-size:12px}
ul{margin:6px 0 6px 18px;padding:0}
@media print{body{background:#fff}.wrap{max-width:none}}
"""


def _tag(text: str, kind: str) -> str:
    color = {"PASS": "#2f9e44", "FAIL": "#c92a2a"}.get(kind, "#6c757d")
    return f'<span class="tag" style="background:{color}">{html.escape(text)}</span>'


def html_report(analysis: Dict[str, Any], *, title: str = "Performance Test Report",
                narrative: str = "", findings: Optional[List[Dict]] = None,
                comparison: Optional[Dict] = None,
                scorecard: Optional[Dict] = None,
                apm_context: str = "", engine_note: str = "") -> str:
    imgs = chartlib.build_all(analysis, scorecard)
    verdict = analysis.get("verdict", "PASS")
    sla = analysis.get("sla", {})

    def card(key, value, meta=""):
        return (f'<div class="card"><div class="k">{html.escape(key)}</div>'
                f'<div class="v">{value}</div>'
                f'<div class="m">{html.escape(meta)}</div></div>')

    cards = "".join([
        card("Verdict", f'<span class="verdict {"pass" if verdict=="PASS" else "fail"}">{verdict}</span>'),
        card("Samples", f"{analysis.get('total_samples',0):,}",
             f"{analysis.get('duration_s',0):,.0f}s run"),
        card("Throughput", f"{analysis.get('throughput_tps',0):,.2f}", "TPS"),
        card("p95", f"{analysis.get('p95',0):,.0f}", f"SLA {sla.get('p95_ms','-')} ms"),
        card("p99", f"{analysis.get('p99',0):,.0f}", f"SLA {sla.get('p99_ms','-')} ms"),
        card("Error rate", f"{analysis.get('error_rate',0):.2f}%",
             f"SLA {sla.get('error_rate_pct','-')}%"),
        card("Apdex", f"{analysis.get('apdex',0):.3f}", "0-1, higher is better"),
        card("Peak users", f"{analysis.get('peak_users',0):,}", "concurrent"),
    ])

    txn_rows = "".join(
        f"<tr><td>{html.escape(str(t.get('label','')))}</td>"
        f"<td>{t.get('samples',0):,}</td><td>{t.get('avg',0):,.0f}</td>"
        f"<td>{t.get('p90',0):,.0f}</td><td>{t.get('p95',0):,.0f}</td>"
        f"<td>{t.get('p99',0):,.0f}</td><td>{t.get('max',0):,.0f}</td>"
        f"<td>{t.get('error_rate',0):.2f}%</td>"
        f"<td>{_tag(t.get('verdict','PASS'), t.get('verdict','PASS'))}</td></tr>"
        for t in analysis.get("transactions", []))

    error_rows = "".join(
        f"<tr><td>{e.get('count',0):,}</td><td>{html.escape(str(e.get('code','')))}</td>"
        f"<td>{html.escape(str(e.get('message',''))[:150])}</td></tr>"
        for e in (analysis.get("error_breakdown") or [])[:20])
    error_section = (f"<h2>Error breakdown</h2><table><tr><th>Count</th><th>Code</th>"
                     f"<th>Message</th></tr>{error_rows}</table>" if error_rows else "")

    finding_blocks = "".join(
        f'<div class="finding {html.escape(f.get("severity","info"))}">'
        f'<div class="t">[{html.escape(f.get("severity","info").upper())}] '
        f'{html.escape(f.get("title",""))}</div>'
        f'<div>{html.escape(f.get("message",""))}</div>'
        + ("<ul>" + "".join(f"<li>{html.escape(r)}</li>"
                            for r in f.get("remediation", [])) + "</ul>"
           if f.get("remediation") else "")
        + "</div>" for f in (findings or []))
    findings_section = (f"<h2>Findings</h2>{finding_blocks}" if finding_blocks else "")

    narrative_section = (f"<h2>Analysis</h2><pre>{html.escape(narrative)}</pre>"
                         if narrative else "")

    comparison_section = ""
    if comparison:
        rows = "".join(
            f"<tr><td>{html.escape(str(t.get('label','')))}</td>"
            f"<td>{t.get('baseline_p95','-')}</td><td>{t.get('current_p95','-')}</td>"
            f"<td>{('%+.1f%%' % t['change_pct']) if t.get('change_pct') is not None else '-'}</td>"
            f"<td>{html.escape(t.get('status',''))}</td></tr>"
            for t in comparison.get("transactions", [])[:25])
        comparison_section = (
            f"<h2>Comparison against baseline</h2>"
            f"<p>Verdict: {_tag(comparison.get('verdict','?'), comparison.get('verdict','?'))} "
            f"— {comparison.get('regression_count',0)} regression(s) at a "
            f"{comparison.get('threshold_pct')}% threshold.</p>"
            f"<table><tr><th>Transaction</th><th>Baseline p95</th><th>Current p95</th>"
            f"<th>Change</th><th>Status</th></tr>{rows}</table>")

    scorecard_section = ""
    if scorecard:
        rows = "".join(
            f"<tr><td>{html.escape(d['name'])}</td><td>{d['score']:.1f}</td>"
            f"<td>{d['weight']}%</td><td>{html.escape(d['status'])}</td>"
            f"<td>{html.escape(d['evidence'])}</td></tr>"
            for d in scorecard.get("dimensions", []))
        scorecard_section = (
            f"<h2>Release readiness</h2>"
            f"<p><strong>{scorecard.get('total_score')}/100 — "
            f"{html.escape(scorecard.get('recommendation',''))}</strong></p>"
            + (f'<img src="data:image/png;base64,{imgs["scorecard"]}" alt="scorecard">'
               if imgs.get("scorecard") else "")
            + f"<table><tr><th>Dimension</th><th>Score</th><th>Weight</th>"
              f"<th>Status</th><th>Evidence</th></tr>{rows}</table>")

    apm_section = (f"<h2>Server-side context</h2><pre>{html.escape(apm_context)}</pre>"
                   if apm_context else "")

    warnings = analysis.get("warnings") or []
    warn_section = ("<h2>Data quality notes</h2><ul>"
                    + "".join(f"<li>{html.escape(w)}</li>" for w in warnings)
                    + "</ul>" if warnings else "")

    def img_block(key, alt):
        return (f'<img src="data:image/png;base64,{imgs[key]}" alt="{alt}">'
                if imgs.get(key) else "")

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title><style>{CSS}</style></head>
<body><div class="wrap">
<header>
  <h1>{html.escape(title)}</h1>
  <div class="sub">Generated {datetime.now().strftime('%d %b %Y %H:%M')} ·
  Source: {html.escape(str(analysis.get('source','')))}
  {(' · ' + html.escape(engine_note)) if engine_note else ''}</div>
</header>

<h2>Executive summary</h2>
<div class="cards">{cards}</div>
{img_block('percentiles','Response time distribution')}
{img_block('timeline','Timeline')}

{narrative_section}
{findings_section}

<h2>Transaction detail</h2>
{img_block('transactions','Transactions')}
<table><tr><th>Transaction</th><th>Samples</th><th>Avg</th><th>p90</th><th>p95</th>
<th>p99</th><th>Max</th><th>Errors</th><th>Verdict</th></tr>{txn_rows}</table>

{error_section}
{comparison_section}
{scorecard_section}
{apm_section}
{warn_section}

<footer>Generated by PerfOps Studio — open-source AI + rule-based performance
and DevOps suite. Figures are derived solely from the supplied results file.</footer>
</div></body></html>"""


def markdown_report(analysis: Dict[str, Any], *, title: str = "Performance Test Report",
                    narrative: str = "", findings: Optional[List[Dict]] = None,
                    comparison: Optional[Dict] = None) -> str:
    sla = analysis.get("sla", {})
    lines = [f"# {title}", "",
             f"_Generated {datetime.now().strftime('%d %b %Y %H:%M')} from "
             f"`{analysis.get('source','')}`_", "",
             f"## Verdict: **{analysis.get('verdict','?')}**", "",
             "| Metric | Value | SLA |", "|---|---|---|",
             f"| Samples | {analysis.get('total_samples',0):,} | — |",
             f"| Duration | {analysis.get('duration_s',0):,.0f}s | — |",
             f"| Throughput | {analysis.get('throughput_tps',0):,.2f} TPS | "
             f"{sla.get('min_throughput_tps','—')} |",
             f"| Average | {analysis.get('avg',0):,.0f} ms | {sla.get('avg_ms','—')} |",
             f"| p90 | {analysis.get('p90',0):,.0f} ms | {sla.get('p90_ms','—')} |",
             f"| p95 | {analysis.get('p95',0):,.0f} ms | {sla.get('p95_ms','—')} |",
             f"| p99 | {analysis.get('p99',0):,.0f} ms | {sla.get('p99_ms','—')} |",
             f"| Error rate | {analysis.get('error_rate',0):.2f}% | "
             f"{sla.get('error_rate_pct','—')}% |",
             f"| Apdex | {analysis.get('apdex',0):.3f} | — |", ""]
    if narrative:
        lines += ["## Analysis", "", narrative, ""]
    if findings:
        lines += ["## Findings", ""]
        for f in findings:
            lines.append(f"**[{f.get('severity','info').upper()}] {f.get('title','')}**  ")
            lines.append(f.get("message", ""))
            for r in f.get("remediation", []):
                lines.append(f"- {r}")
            lines.append("")
    lines += ["## Transactions", "",
              "| Transaction | Samples | Avg | p90 | p95 | p99 | Errors | Verdict |",
              "|---|---|---|---|---|---|---|---|"]
    for t in analysis.get("transactions", []):
        lines.append(f"| {t.get('label','')} | {t.get('samples',0):,} | "
                     f"{t.get('avg',0):,.0f} | {t.get('p90',0):,.0f} | "
                     f"{t.get('p95',0):,.0f} | {t.get('p99',0):,.0f} | "
                     f"{t.get('error_rate',0):.2f}% | {t.get('verdict','')} |")
    if comparison:
        lines += ["", "## Baseline comparison", "", "```", comparison.get("summary", ""), "```"]
    return "\n".join(lines)


def save(content: str, filename: str) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORTS_DIR / filename
    path.write_text(content, encoding="utf-8")
    return path
