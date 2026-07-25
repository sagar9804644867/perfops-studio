"""JMeter execution wrapper: locate binary, build CLI, stream output, validate.

Deliberately generic — no corporate auth, no vendor keystores. Bring your own
JMETER_HOME. On hosts without Java/JMeter (e.g. Streamlit Community Cloud) the
runner reports unavailable instead of failing mid-run.
"""
from __future__ import annotations
import os
import shutil
import subprocess
import threading
import queue
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterator, List, Optional

from core import config
from core.paths import RESULTS_DIR, SCRIPTS_DIR


class JMeterNotAvailable(RuntimeError):
    pass


@dataclass
class RunResult:
    ok: bool
    exit_code: int
    jtl_path: Optional[Path]
    html_report_dir: Optional[Path]
    log_path: Optional[Path]
    duration_s: float
    message: str
    stdout_tail: List[str] = field(default_factory=list)


def resolve_executable() -> Path:
    home = config.get("JMETER_HOME")
    if home:
        for name in ("jmeter", "jmeter.bat", "jmeter.sh"):
            candidate = Path(home) / "bin" / name
            if candidate.exists():
                return candidate
    for name in ("jmeter", "jmeter.bat"):
        found = shutil.which(name)
        if found:
            return Path(found)
    raise JMeterNotAvailable(
        "JMeter not found. Set JMETER_HOME in your .env, or add jmeter/bin to PATH. "
        "This machine can still generate scripts and analyse results."
    )


def is_available() -> bool:
    try:
        resolve_executable()
        return shutil.which("java") is not None
    except JMeterNotAvailable:
        return False


def build_command(jmx: Path, jtl: Path, log: Path, *,
                  html_report: Optional[Path] = None,
                  properties: Optional[Dict[str, str]] = None,
                  proxy: Optional[Dict[str, str]] = None) -> List[str]:
    exe = resolve_executable()
    cmd = [str(exe), "-n", "-t", str(jmx), "-l", str(jtl), "-j", str(log)]
    if html_report:
        cmd += ["-e", "-o", str(html_report)]
    for key, value in (properties or {}).items():
        cmd += [f"-J{key}={value}"]
    if proxy:
        if proxy.get("host"):
            cmd += ["-H", proxy["host"]]
        if proxy.get("port"):
            cmd += ["-P", proxy["port"]]
    return cmd


def stream_run(jmx_path: str | Path, *, test_id: Optional[str] = None,
               generate_html: bool = True,
               properties: Optional[Dict[str, str]] = None,
               timeout_s: int = 14400) -> Iterator[str]:
    """Yield stdout lines live. Final line is a RESULT:: marker the UI parses."""
    jmx_path = Path(jmx_path)
    test_id = test_id or time.strftime("run_%Y%m%d_%H%M%S")
    out_dir = RESULTS_DIR / test_id
    out_dir.mkdir(parents=True, exist_ok=True)
    jtl = out_dir / "results.jtl"
    log = out_dir / "jmeter.log"
    html = (out_dir / "html") if generate_html else None

    cmd = build_command(jmx_path, jtl, log, html_report=html, properties=properties)
    yield f"$ {' '.join(cmd)}"
    started = time.time()

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, bufsize=1,
                            env={**os.environ, "JVM_ARGS": config.get("JVM_ARGS", "-Xms512m -Xmx2g")})

    errq: "queue.Queue[str]" = queue.Queue()

    def drain_stderr():
        for line in proc.stderr:            # prevents a full-pipe deadlock
            errq.put(line.rstrip())
    threading.Thread(target=drain_stderr, daemon=True).start()

    tail: List[str] = []
    for line in proc.stdout:
        line = line.rstrip()
        tail.append(line)
        tail[:] = tail[-200:]
        yield line
        if time.time() - started > timeout_s:
            proc.kill()
            yield "Timeout exceeded — process killed."
            break
    proc.wait()

    while not errq.empty():
        yield "stderr: " + errq.get()

    # Exit code 0 is not proof of success: JMeter happily exits 0 with 0 samples.
    ok = proc.returncode == 0 and jtl.exists() and jtl.stat().st_size > 0
    if jtl.exists() and jtl.stat().st_size == 0:
        yield "WARNING: results file is empty. Common causes: wrong host, "
        yield "blocked port, mTLS/keystore mismatch, or every sampler erroring out."
    yield (f"RESULT::{'PASS' if ok else 'FAIL'}::{proc.returncode}::{jtl}::"
           f"{html or ''}::{round(time.time() - started, 1)}")


def run(jmx_path: str | Path, **kwargs) -> RunResult:
    """Blocking convenience wrapper used by the CLI."""
    lines: List[str] = []
    marker = ""
    for line in stream_run(jmx_path, **kwargs):
        lines.append(line)
        if line.startswith("RESULT::"):
            marker = line
    if not marker:
        return RunResult(False, -1, None, None, None, 0.0, "Run produced no result marker.", lines[-50:])
    _, status, code, jtl, html, dur = marker.split("::")
    return RunResult(
        ok=status == "PASS", exit_code=int(code),
        jtl_path=Path(jtl) if jtl else None,
        html_report_dir=Path(html) if html else None,
        log_path=Path(jtl).parent / "jmeter.log" if jtl else None,
        duration_s=float(dur),
        message="Completed" if status == "PASS" else "Run failed or produced no samples",
        stdout_tail=lines[-50:],
    )


def save_script(jmx: str, name: str = "testplan.jmx") -> Path:
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    path = SCRIPTS_DIR / name
    path.write_text(jmx, encoding="utf-8")
    return path
