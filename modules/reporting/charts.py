"""Matplotlib charts rendered to base64 so reports stay single-file."""
from __future__ import annotations
import base64
import io
from typing import Any, Dict, List, Optional

PALETTE = {
    "primary": "#2f6feb", "accent": "#e8590c", "ok": "#2f9e44",
    "warn": "#f08c00", "bad": "#c92a2a", "grid": "#dee2e6", "text": "#212529",
}


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "figure.dpi": 110, "savefig.dpi": 110, "font.size": 9,
        "axes.edgecolor": PALETTE["grid"], "axes.labelcolor": PALETTE["text"],
        "axes.grid": True, "grid.color": PALETTE["grid"], "grid.alpha": 0.6,
        "axes.spines.top": False, "axes.spines.right": False,
    })
    return plt


def _encode(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", facecolor="white")
    buf.seek(0)
    import matplotlib.pyplot as plt
    plt.close(fig)
    return base64.b64encode(buf.read()).decode()


def percentile_bar(analysis: Dict[str, Any]) -> Optional[str]:
    try:
        plt = _plt()
        labels = ["avg", "p50", "p90", "p95", "p99", "max"]
        values = [analysis.get("avg", 0), analysis.get("median", 0),
                  analysis.get("p90", 0), analysis.get("p95", 0),
                  analysis.get("p99", 0), analysis.get("max", 0)]
        sla = analysis.get("sla", {})
        fig, ax = plt.subplots(figsize=(6.5, 3))
        bars = ax.bar(labels, values, color=PALETTE["primary"], width=0.6)
        for threshold, name in ((sla.get("p95_ms"), "p95 SLA"),):
            if threshold:
                ax.axhline(threshold, color=PALETTE["bad"], linestyle="--", linewidth=1)
                ax.text(len(labels) - 0.4, threshold, f" {name}", va="bottom",
                        color=PALETTE["bad"], fontsize=8)
        for bar, value in zip(bars, values):
            ax.text(bar.get_x() + bar.get_width() / 2, value, f"{value:,.0f}",
                    ha="center", va="bottom", fontsize=8)
        ax.set_ylabel("Response time (ms)")
        ax.set_title("Response time distribution")
        return _encode(fig)
    except Exception:
        return None


def timeline_chart(analysis: Dict[str, Any]) -> Optional[str]:
    timeline = analysis.get("timeline") or []
    if len(timeline) < 3:
        return None
    try:
        plt = _plt()
        xs = list(range(len(timeline)))
        p95 = [p.get("p95", 0) for p in timeline]
        tps = [p.get("tps", 0) for p in timeline]
        errors = [p.get("errors", 0) for p in timeline]
        fig, ax1 = plt.subplots(figsize=(8, 3.2))
        ax1.plot(xs, p95, color=PALETTE["primary"], linewidth=1.6, label="p95 (ms)")
        ax1.set_ylabel("p95 response time (ms)", color=PALETTE["primary"])
        ax1.set_xlabel("Elapsed (buckets)")
        ax2 = ax1.twinx()
        ax2.plot(xs, tps, color=PALETTE["accent"], linewidth=1.2,
                 alpha=0.85, label="TPS")
        ax2.set_ylabel("Throughput (TPS)", color=PALETTE["accent"])
        ax2.grid(False)
        if any(errors):
            spikes = [i for i, e in enumerate(errors) if e > 0]
            ax1.scatter(spikes, [p95[i] for i in spikes], color=PALETTE["bad"],
                        s=14, zorder=5, label="errors present")
        ax1.set_title("Response time vs throughput over the run")
        ax1.legend(loc="upper left", fontsize=8, frameon=False)
        return _encode(fig)
    except Exception:
        return None


def transaction_chart(analysis: Dict[str, Any], top: int = 12) -> Optional[str]:
    txns = (analysis.get("transactions") or [])[:top]
    if not txns:
        return None
    try:
        plt = _plt()
        txns = sorted(txns, key=lambda t: t.get("p95", 0))
        labels = [str(t.get("label", ""))[:34] for t in txns]
        values = [t.get("p95", 0) for t in txns]
        colors = [PALETTE["bad"] if t.get("verdict") == "FAIL" else PALETTE["ok"]
                  for t in txns]
        fig, ax = plt.subplots(figsize=(7, max(2.4, 0.34 * len(txns))))
        ax.barh(labels, values, color=colors, height=0.62)
        sla = (analysis.get("sla") or {}).get("p95_ms")
        if sla:
            ax.axvline(sla, color=PALETTE["text"], linestyle="--", linewidth=1)
        for i, value in enumerate(values):
            ax.text(value, i, f" {value:,.0f}", va="center", fontsize=8)
        ax.set_xlabel("p95 response time (ms)")
        ax.set_title("Slowest transactions (red = SLA breach)")
        return _encode(fig)
    except Exception:
        return None


def scorecard_chart(scorecard: Dict[str, Any]) -> Optional[str]:
    dims = scorecard.get("dimensions") or []
    if not dims:
        return None
    try:
        plt = _plt()
        names = [d["name"] for d in dims]
        scores = [d["score"] for d in dims]
        colors = [{"green": PALETTE["ok"], "amber": PALETTE["warn"],
                   "red": PALETTE["bad"]}.get(d["status"], PALETTE["primary"])
                  for d in dims]
        fig, ax = plt.subplots(figsize=(6.5, 3))
        ax.barh(names, scores, color=colors, height=0.6)
        ax.set_xlim(0, 100)
        ax.set_xlabel("Score")
        ax.set_title(f"Release readiness — {scorecard.get('total_score')}/100 "
                     f"({scorecard.get('recommendation')})")
        return _encode(fig)
    except Exception:
        return None


def build_all(analysis: Dict[str, Any],
              scorecard: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    charts = {
        "percentiles": percentile_bar(analysis),
        "timeline": timeline_chart(analysis),
        "transactions": transaction_chart(analysis),
    }
    if scorecard:
        charts["scorecard"] = scorecard_chart(scorecard)
    return {k: v for k, v in charts.items() if v}
