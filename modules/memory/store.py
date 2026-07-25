"""PerfMemory — a lessons-learned store so you never debug the same thing twice.

Zero-infrastructure by default: a single SQLite file plus a pure-Python TF-IDF
cosine search. No Postgres, no pgvector, no embedding API. If an embedding
provider is configured it is used to improve ranking, but it is never required.
"""
from __future__ import annotations
import json
import math
import re
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.paths import MEMORY_DB

STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "is", "are", "was", "were", "be",
    "been", "to", "of", "in", "on", "at", "for", "with", "as", "by", "from",
    "it", "this", "that", "we", "i", "you", "not", "no", "so", "if", "then",
    "when", "which", "what", "how", "can", "will", "would", "should",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS lessons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at REAL NOT NULL,
    project TEXT DEFAULT '',
    category TEXT DEFAULT 'general',
    symptom TEXT NOT NULL,
    root_cause TEXT DEFAULT '',
    fix TEXT DEFAULT '',
    tags TEXT DEFAULT '',
    tool TEXT DEFAULT '',
    severity TEXT DEFAULT 'medium',
    reuse_count INTEGER DEFAULT 0,
    metadata TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_lessons_category ON lessons(category);
CREATE INDEX IF NOT EXISTS idx_lessons_project ON lessons(project);
CREATE VIRTUAL TABLE IF NOT EXISTS lessons_fts
    USING fts5(symptom, root_cause, fix, tags, content='lessons', content_rowid='id');
"""

CATEGORIES = ["scripting", "correlation", "execution", "analysis", "infrastructure",
              "database", "network", "auth", "cicd", "monitoring", "general"]


@dataclass
class Lesson:
    symptom: str
    root_cause: str = ""
    fix: str = ""
    project: str = ""
    category: str = "general"
    tags: str = ""
    tool: str = ""
    severity: str = "medium"
    id: Optional[int] = None
    created_at: float = field(default_factory=time.time)
    reuse_count: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def dict(self):
        return asdict(self)

    @property
    def text(self) -> str:
        return " ".join([self.symptom, self.root_cause, self.fix, self.tags, self.tool])


def _stem(token: str) -> str:
    """Very light suffix stripping so 'connections' matches 'connection'.

    Deliberately crude — a real stemmer would be another dependency, and for
    short technical text the common plural/gerund endings carry most of the win.
    """
    for suffix in ("ing", "ies", "ers", "ed", "es", "s"):
        if len(token) > len(suffix) + 3 and token.endswith(suffix):
            base = token[: -len(suffix)]
            return base + "y" if suffix == "ies" else base
    return token


def _tokenise(text: str) -> List[str]:
    return [_stem(t) for t in re.findall(r"[a-z0-9_]+", (text or "").lower())
            if len(t) > 2 and t not in STOPWORDS]


class PerfMemory:
    def __init__(self, db_path: Path | str = MEMORY_DB):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._conn() as conn:
            try:
                conn.executescript(SCHEMA)
            except sqlite3.OperationalError:
                # FTS5 unavailable in this SQLite build — TF-IDF still works.
                conn.executescript(SCHEMA.split("CREATE VIRTUAL TABLE")[0])

    # -- write ----------------------------------------------------------
    def add(self, lesson: Lesson) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                """INSERT INTO lessons (created_at, project, category, symptom,
                   root_cause, fix, tags, tool, severity, metadata)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (lesson.created_at, lesson.project, lesson.category, lesson.symptom,
                 lesson.root_cause, lesson.fix, lesson.tags, lesson.tool,
                 lesson.severity, json.dumps(lesson.metadata)))
            rowid = cur.lastrowid
            try:
                conn.execute(
                    "INSERT INTO lessons_fts(rowid, symptom, root_cause, fix, tags) "
                    "VALUES (?,?,?,?,?)",
                    (rowid, lesson.symptom, lesson.root_cause, lesson.fix, lesson.tags))
            except sqlite3.OperationalError:
                pass
            return int(rowid)

    def delete(self, lesson_id: int) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM lessons WHERE id = ?", (lesson_id,))
            try:
                conn.execute("DELETE FROM lessons_fts WHERE rowid = ?", (lesson_id,))
            except sqlite3.OperationalError:
                pass

    def bump_reuse(self, lesson_id: int) -> None:
        with self._conn() as conn:
            conn.execute("UPDATE lessons SET reuse_count = reuse_count + 1 "
                         "WHERE id = ?", (lesson_id,))

    # -- read -----------------------------------------------------------
    def all(self, limit: int = 500) -> List[Lesson]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM lessons ORDER BY created_at DESC LIMIT ?",
                (limit,)).fetchall()
        return [self._row_to_lesson(r) for r in rows]

    @staticmethod
    def _row_to_lesson(row: sqlite3.Row) -> Lesson:
        data = dict(row)
        try:
            data["metadata"] = json.loads(data.get("metadata") or "{}")
        except Exception:
            data["metadata"] = {}
        return Lesson(**data)

    def stats(self) -> Dict[str, Any]:
        with self._conn() as conn:
            total = conn.execute("SELECT COUNT(*) c FROM lessons").fetchone()["c"]
            by_cat = conn.execute(
                "SELECT category, COUNT(*) c FROM lessons GROUP BY category "
                "ORDER BY c DESC").fetchall()
            reused = conn.execute(
                "SELECT COALESCE(SUM(reuse_count),0) s FROM lessons").fetchone()["s"]
        return {"total": total, "by_category": {r["category"]: r["c"] for r in by_cat},
                "times_reused": reused, "db_path": str(self.path)}

    # -- search ---------------------------------------------------------
    def search(self, query: str, top_k: int = 5,
               category: Optional[str] = None) -> List[Tuple[Lesson, float]]:
        """TF-IDF cosine over the corpus. Deterministic, offline, no dependencies."""
        lessons = self.all(limit=5000)
        if category:
            lessons = [l for l in lessons if l.category == category]
        if not lessons:
            return []

        docs = [_tokenise(l.text) for l in lessons]
        n = len(docs)
        df: Counter = Counter()
        for doc in docs:
            df.update(set(doc))
        idf = {term: math.log((n + 1) / (count + 1)) + 1.0 for term, count in df.items()}

        def vector(tokens: List[str]) -> Dict[str, float]:
            if not tokens:
                return {}
            tf = Counter(tokens)
            longest = max(tf.values())
            vec = {t: (c / longest) * idf.get(t, math.log(n + 1) + 1.0)
                   for t, c in tf.items()}
            norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
            return {t: v / norm for t, v in vec.items()}

        qvec = vector(_tokenise(query))
        if not qvec:
            return []

        scored: List[Tuple[Lesson, float]] = []
        for lesson, doc in zip(lessons, docs):
            dvec = vector(doc)
            score = sum(w * dvec.get(t, 0.0) for t, w in qvec.items())
            if score > 0:
                # Lessons that already helped someone rank slightly higher.
                score *= 1 + min(lesson.reuse_count, 10) * 0.02
                scored.append((lesson, round(score, 4)))
        scored.sort(key=lambda pair: -pair[1])
        return scored[:top_k]

    # -- portability ----------------------------------------------------
    def export_json(self) -> str:
        return json.dumps([l.dict() for l in self.all(limit=10000)],
                          indent=2, default=str)

    def import_json(self, payload: str) -> int:
        rows = json.loads(payload)
        count = 0
        for row in rows:
            row.pop("id", None)
            row.setdefault("metadata", {})
            try:
                self.add(Lesson(**{k: v for k, v in row.items()
                                   if k in Lesson.__annotations__}))
                count += 1
            except Exception:
                continue
        return count


SEED_LESSONS = [
    Lesson(symptom="JMeter run exits with code 0 but the JTL file is empty",
           root_cause="Every sampler failed at connection level, or the thread group "
                      "scheduler ended before any iteration completed.",
           fix="Check jmeter.log for connection errors, verify host/port reachability "
               "from the injector, and confirm duration > ramp-up.",
           category="execution", tags="jtl empty exit code", tool="JMeter", severity="high"),
    Lesson(symptom="401 or 403 responses appear only after the first iteration",
           root_cause="Auth token was captured once and never re-extracted; the "
                      "correlation variable is stale or was hard-coded from the recording.",
           fix="Add an extractor on the login response, confirm the variable resolves "
               "(not NOT_FOUND), and reference it via ${var} in later requests.",
           category="correlation", tags="401 403 token auth", tool="JMeter", severity="high"),
    Lesson(symptom="Throughput plateaus while response time climbs linearly",
           root_cause="A fixed-size resource pool (threads, DB connections) is saturated; "
                      "requests are queueing rather than being served.",
           fix="Find the pool at its ceiling, raise it, retest, and confirm the "
               "bottleneck moved rather than disappeared.",
           category="analysis", tags="saturation queueing pool", severity="high"),
    Lesson(symptom="p99 spikes every few minutes while p50 stays flat",
           root_cause="Stop-the-world GC pauses or a periodic batch job competing "
                      "for CPU.",
           fix="Correlate the spike timestamps with GC logs and scheduled jobs; "
               "tune the collector or move the job off the hot window.",
           category="analysis", tags="p99 gc spike tail latency", severity="medium"),
    Lesson(symptom="Load test results are far better than production reality",
           root_cause="Unrealistic cache hit rate — the test reuses a tiny data set, "
                      "so nearly every request is served warm.",
           fix="Parameterise with a data set at least as large and varied as "
               "production's working set.",
           category="scripting", tags="cache data set realism", severity="high"),
    Lesson(symptom="Injector CPU sits above 85% during the run",
           root_cause="The load generator is the bottleneck, not the system under test. "
                      "All measured latency is now suspect.",
           fix="Distribute across more injectors, disable per-sample listeners, "
               "and write results in CSV rather than XML.",
           category="infrastructure", tags="injector saturation cpu", severity="critical"),
    Lesson(symptom="CI performance job passes locally but fails in the pipeline",
           root_cause="The runner has fewer cores and shares network with other jobs, "
                      "so absolute thresholds are not portable.",
           fix="Gate on regression against a baseline captured on the same runner "
               "class, not on absolute millisecond thresholds.",
           category="cicd", tags="ci pipeline flaky threshold", severity="medium"),
    Lesson(symptom="Datadog API returns 403 with keys that work in the browser",
           root_cause="The keys belong to a different Datadog site (EU vs US vs AP).",
           fix="Match the api.<site> host to the account's region.",
           category="monitoring", tags="datadog 403 site region", tool="Datadog",
           severity="low"),
]


def seed_if_empty(memory: Optional[PerfMemory] = None) -> int:
    memory = memory or PerfMemory()
    if memory.stats()["total"] > 0:
        return 0
    for lesson in SEED_LESSONS:
        memory.add(lesson)
    return len(SEED_LESSONS)
