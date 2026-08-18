"""SQLite-backed state for tracking seen jobs.

Holds:
- seen_jobs: job_url + (first_seen, last_seen, first_query) — used to skip
  duplicate jobs across runs.
- runs: per-run summary (timestamp, fetched, kept, scored, included).
- scores: per-job scores for each model.

Design choices:
- SQLite is fine here — we're talking < 10k rows forever.
- We index on job_url and a content hash for fast dedup.
- Upserts on (job_url, site) to avoid double-counting the same listing
  posted on two boards.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import sqlite3
from pathlib import Path

import pandas as pd

from . import config


def deduplicate_listings(df: pd.DataFrame) -> pd.DataFrame:
    """Collapse duplicate URLs and cross-board reposts before filtering.

    Content identity is normalized title + company + location. When duplicate
    rows exist, retain the row with the most complete description.
    """
    if df.empty:
        return df.copy()

    best: dict[tuple[str, ...], dict] = {}
    url_aliases: dict[tuple[str, str], tuple[str, ...]] = {}
    for _, row in df.iterrows():
        item = row.to_dict()
        site = str(item.get("site") or "").strip().lower()
        url = str(item.get("job_url") or "").strip()
        content_key = (
            "content",
            str(item.get("title") or "").strip().lower(),
            str(item.get("company") or "").strip().lower(),
            str(item.get("location") or "").strip().lower(),
        )
        url_key = (site, url)
        key = url_aliases.get(url_key, content_key) if url else content_key
        previous = best.get(key)
        if previous is None or len(str(item.get("description") or "")) > len(
            str(previous.get("description") or "")
        ):
            best[key] = item
        if url:
            url_aliases[url_key] = key
    return pd.DataFrame(best.values()).reset_index(drop=True)


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class State:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config.STATE_DB
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        self._init()

    def _init(self) -> None:
        cur = self._conn.cursor()
        cur.executescript("""
        CREATE TABLE IF NOT EXISTS seen_jobs (
            site          TEXT NOT NULL,
            job_url       TEXT NOT NULL,
            content_hash  TEXT NOT NULL,
            title         TEXT,
            company       TEXT,
            location      TEXT,
            first_seen    TEXT NOT NULL,
            last_seen     TEXT NOT NULL,
            first_query   TEXT,
            last_reported TEXT,
            workflow_status TEXT NOT NULL DEFAULT 'active',
            workflow_updated_at TEXT,
            workflow_notes TEXT,
            PRIMARY KEY (site, job_url)
        );
        CREATE INDEX IF NOT EXISTS seen_hash ON seen_jobs(content_hash);

        CREATE TABLE IF NOT EXISTS application_events (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            job_url     TEXT NOT NULL,
            status      TEXT NOT NULL,
            occurred_at TEXT NOT NULL,
            notes       TEXT
        );
        CREATE INDEX IF NOT EXISTS application_events_job
            ON application_events(job_url, occurred_at, id);

        CREATE TABLE IF NOT EXISTS runs (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at    TEXT NOT NULL,
            finished_at   TEXT,
            fetched       INTEGER,
            kept          INTEGER,
            rejected      INTEGER,
            new_jobs      INTEGER,
            included      INTEGER,
            notes         TEXT
        );

        CREATE TABLE IF NOT EXISTS scores (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id        INTEGER NOT NULL,
            site          TEXT NOT NULL,
            job_url       TEXT NOT NULL,
            model         TEXT NOT NULL,
            score         REAL,
            rationale     TEXT,
            strengths     TEXT,
            concerns      TEXT,
            cover_letter  TEXT,
            cv_tweaks     TEXT,
            german_required TEXT,
            german_notes  TEXT,
            created_at    TEXT NOT NULL,
            UNIQUE(run_id, site, job_url, model)
        );

        CREATE TABLE IF NOT EXISTS evaluations (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id              INTEGER NOT NULL,
            site                TEXT NOT NULL,
            job_url             TEXT NOT NULL,
            model               TEXT NOT NULL,
            eligible            INTEGER NOT NULL,
            decision            TEXT NOT NULL,
            score               INTEGER NOT NULL,
            track               TEXT NOT NULL,
            hard_blockers       TEXT,
            strengths           TEXT,
            gaps                TEXT,
            german_status       TEXT,
            german_evidence     TEXT,
            hours_status        TEXT,
            hours_evidence      TEXT,
            experience_status   TEXT,
            experience_evidence TEXT,
            reason              TEXT,
            created_at          TEXT NOT NULL,
            UNIQUE(site, job_url)
        );
        """)
        # Forward-compatible ALTERs for databases created before newer
        # columns were added. SQLite has no IF NOT EXISTS for ADD COLUMN,
        # so we check pragma_table_info first.
        for col, decl in (
            ("german_required", "TEXT"),
            ("german_notes", "TEXT"),
        ):
            existing = cur.execute(
                "SELECT 1 FROM pragma_table_info('scores') WHERE name = ?",
                (col,),
            ).fetchone()
            if not existing:
                cur.execute(f"ALTER TABLE scores ADD COLUMN {col} {decl}")
        eval_hash = cur.execute(
            "SELECT 1 FROM pragma_table_info('evaluations') WHERE name='content_hash'"
        ).fetchone()
        if not eval_hash:
            cur.execute("ALTER TABLE evaluations ADD COLUMN content_hash TEXT")
        cur.execute(
            "CREATE INDEX IF NOT EXISTS evaluated_hash ON evaluations(content_hash)"
        )
        for col, decl in (
            ("location", "TEXT"),
            ("workflow_status", "TEXT NOT NULL DEFAULT 'active'"),
            ("workflow_updated_at", "TEXT"),
            ("workflow_notes", "TEXT"),
        ):
            existing = cur.execute(
                "SELECT 1 FROM pragma_table_info('seen_jobs') WHERE name = ?",
                (col,),
            ).fetchone()
            if not existing:
                cur.execute(f"ALTER TABLE seen_jobs ADD COLUMN {col} {decl}")
        cur.execute(
            """INSERT INTO application_events(job_url,status,occurred_at,notes)
               SELECT s.job_url,s.workflow_status,
                      COALESCE(s.workflow_updated_at,s.last_seen),s.workflow_notes
               FROM seen_jobs s
               WHERE s.workflow_status NOT IN ('active','dismissed')
                 AND NOT EXISTS (
                     SELECT 1 FROM application_events e WHERE e.job_url=s.job_url
                 )"""
        )
        self._conn.commit()

    # ------------------------------------------------------------------
    # seen-jobs helpers
    # ------------------------------------------------------------------
    @staticmethod
    def content_hash(title: str, company: str, location: str) -> str:
        """Stable hash of identifying fields. Used to detect cross-board
        reposts of the same job."""
        norm = "|".join([
            (title or "").strip().lower(),
            (company or "").strip().lower(),
            (location or "").strip().lower(),
        ])
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()

    def is_seen(self, site: str, job_url: str, h: str) -> bool:
        """A job is "seen" if we've seen it before on the same site OR
        with the same content hash (cross-board repost)."""
        cur = self._conn.cursor()
        row = cur.execute(
            "SELECT 1 FROM seen_jobs WHERE site=? AND job_url=? LIMIT 1",
            (site, job_url),
        ).fetchone()
        if row:
            return True
        row = cur.execute(
            "SELECT 1 FROM seen_jobs WHERE content_hash=? LIMIT 1",
            (h,),
        ).fetchone()
        return row is not None

    def is_discovered(self, site: str, job_url: str, h: str) -> bool:
        """Return whether this URL or normalized cross-board identity exists."""
        return self.is_seen(site, job_url, h)

    def record_discovered(
        self,
        site: str,
        job_url: str,
        title: str,
        company: str,
        location: str,
        query: str,
    ) -> bool:
        """Record discovery without implying that the listing was evaluated."""
        h = self.content_hash(title, company, location)
        return self.upsert_seen(site, job_url, title, company, location, query, h)

    def is_evaluated(self, site: str, job_url: str, h: str = "") -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM evaluations WHERE (site=? AND job_url=?) "
            "OR (? <> '' AND content_hash=?) LIMIT 1",
            (site, job_url, h, h),
        ).fetchone()
        return row is not None

    def get_evaluation(self, site: str, job_url: str, h: str = ""):
        """Return the saved evaluation for a URL or cross-board identity."""
        from .scorer import Assessment, Score

        row = self._conn.execute(
            "SELECT * FROM evaluations WHERE (site=? AND job_url=?) "
            "OR (? <> '' AND content_hash=?) ORDER BY created_at DESC LIMIT 1",
            (site, job_url, h, h),
        ).fetchone()
        if row is None:
            return None
        return Score(
            eligible=bool(row["eligible"]),
            decision=row["decision"],
            score=row["score"],
            track=row["track"],
            hard_blockers=_split_lines(row["hard_blockers"]),
            strengths=_split_lines(row["strengths"]),
            gaps=_split_lines(row["gaps"]),
            german_requirement=Assessment(row["german_status"] or "none", row["german_evidence"] or ""),
            hours_fit=Assessment(row["hours_status"] or "unclear", row["hours_evidence"] or ""),
            experience_requirement=Assessment(
                row["experience_status"] or "unclear", row["experience_evidence"] or ""
            ),
            reason=row["reason"] or "",
        )

    def upsert_seen(
        self,
        site: str,
        job_url: str,
        title: str,
        company: str,
        location: str,
        query: str,
        h: str,
    ) -> bool:
        """Insert or update a seen job. Returns True if NEW, False if it
        already existed."""
        cur = self._conn.cursor()
        existing = cur.execute(
            "SELECT first_seen, first_query FROM seen_jobs "
            "WHERE site=? AND job_url=?",
            (site, job_url),
        ).fetchone()
        if existing:
            cur.execute(
                "UPDATE seen_jobs SET last_seen=?, location=COALESCE(NULLIF(?, ''), location) "
                "WHERE site=? AND job_url=?",
                (_now(), location, site, job_url),
            )
            self._conn.commit()
            return False
        cur.execute(
            "INSERT INTO seen_jobs "
            "(site, job_url, content_hash, title, company, location, first_seen, "
            " last_seen, first_query) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (site, job_url, h, title, company, location, _now(), _now(), query),
        )
        self._conn.commit()
        return True

    def mark_reported(self, site: str, job_url: str) -> None:
        cur = self._conn.cursor()
        cur.execute(
            "UPDATE seen_jobs SET last_reported=? WHERE site=? AND job_url=?",
            (_now(), site, job_url),
        )
        self._conn.commit()

    def mark_applied(self, job_url: str, notes: str = "") -> None:
        self._set_workflow_status(job_url, "applied", notes)

    def mark_interviewing(self, job_url: str, notes: str = "") -> None:
        self._set_workflow_status(job_url, "interviewing", notes)

    def mark_offer(self, job_url: str, notes: str = "") -> None:
        self._set_workflow_status(job_url, "offer", notes)

    def mark_rejected(self, job_url: str, notes: str = "") -> None:
        self._set_workflow_status(job_url, "rejected", notes)

    def mark_withdrawn(self, job_url: str, notes: str = "") -> None:
        self._set_workflow_status(job_url, "withdrawn", notes)

    def mark_dismissed(self, job_url: str, notes: str = "") -> None:
        self._set_workflow_status(job_url, "dismissed", notes)

    def _set_workflow_status(self, job_url: str, status: str, notes: str) -> None:
        occurred_at = _now()
        cur = self._conn.execute(
            "UPDATE seen_jobs SET workflow_status=?, workflow_updated_at=?, workflow_notes=? "
            "WHERE job_url=?",
            (status, occurred_at, notes, job_url),
        )
        if cur.rowcount == 0:
            raise ValueError(f"Unknown job URL: {job_url}")
        self._conn.execute(
            "INSERT INTO application_events(job_url,status,occurred_at,notes) VALUES(?,?,?,?)",
            (job_url, status, occurred_at, notes),
        )
        self._conn.commit()

    def active_opportunities(self, min_score: int = 60) -> list[dict]:
        rows = self._conn.execute(
            """SELECT e.*, s.title, s.company, s.location, s.first_seen,
                      s.last_seen, s.workflow_status, s.workflow_updated_at,
                      s.workflow_notes
               FROM evaluations e
               JOIN seen_jobs s ON s.site=e.site AND s.job_url=e.job_url
               WHERE s.workflow_status='active'
                 AND (e.decision IN ('strong_apply','apply')
                      OR (e.decision='borderline' AND e.score>=?))
               ORDER BY e.score DESC, e.created_at ASC""",
            (min_score,),
        ).fetchall()
        return [dict(row) for row in rows]

    def application_history(self) -> list[dict]:
        rows = self._conn.execute(
            """SELECT e.*, s.title, s.company, s.location, s.first_seen,
                      s.last_seen, s.workflow_status, s.workflow_updated_at,
                      s.workflow_notes
               FROM evaluations e
               JOIN seen_jobs s ON s.site=e.site AND s.job_url=e.job_url
               WHERE s.workflow_status IN ('applied','interviewing','offer','rejected','withdrawn')
               ORDER BY s.workflow_updated_at DESC, e.score DESC"""
        ).fetchall()
        history = [dict(row) for row in rows]
        for item in history:
            events = self._conn.execute(
                "SELECT status,occurred_at,notes FROM application_events "
                "WHERE job_url=? ORDER BY occurred_at,id",
                (item["job_url"],),
            ).fetchall()
            item["workflow_events"] = [dict(event) for event in events]
        return history

    # ------------------------------------------------------------------
    # runs + scores
    # ------------------------------------------------------------------
    def start_run(self) -> int:
        cur = self._conn.cursor()
        cur.execute(
            "INSERT INTO runs (started_at) VALUES (?)",
            (_now(),),
        )
        self._conn.commit()
        return cur.lastrowid

    def finish_run(
        self,
        run_id: int,
        fetched: int,
        kept: int,
        rejected: int,
        new_jobs: int,
        included: int,
        notes: str = "",
    ) -> None:
        cur = self._conn.cursor()
        cur.execute(
            "UPDATE runs SET finished_at=?, fetched=?, kept=?, rejected=?, "
            "new_jobs=?, included=?, notes=? WHERE id=?",
            (_now(), fetched, kept, rejected, new_jobs, included, notes, run_id),
        )
        self._conn.commit()

    def save_score(
        self,
        run_id: int,
        site: str,
        job_url: str,
        model: str,
        score: float,
        rationale: str,
        strengths: str,
        concerns: str,
        cover_letter: str,
        cv_tweaks: str,
        german_required: str = "",
        german_notes: str = "",
    ) -> None:
        cur = self._conn.cursor()
        cur.execute(
            "INSERT OR REPLACE INTO scores "
            "(run_id, site, job_url, model, score, rationale, strengths, "
            " concerns, cover_letter, cv_tweaks, german_required, "
            " german_notes, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, site, job_url, model, score, rationale, strengths,
             concerns, cover_letter, cv_tweaks, german_required, german_notes,
             _now()),
        )
        self._conn.commit()

    def save_evaluation(
        self, run_id: int, site: str, job_url: str, content_hash_or_score, score=None
    ) -> None:
        """Persist one compact, single-model evaluation."""
        if score is None:
            score = content_hash_or_score
            content_hash = ""
        else:
            content_hash = str(content_hash_or_score or "")
        self._conn.execute(
            """INSERT OR REPLACE INTO evaluations
            (run_id, site, job_url, content_hash, model, eligible, decision, score, track,
             hard_blockers, strengths, gaps, german_status, german_evidence,
             hours_status, hours_evidence, experience_status,
             experience_evidence, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                run_id, site, job_url, content_hash, "gpt-5.6-sol", int(score.eligible),
                score.decision, score.score, score.track,
                "\n".join(score.hard_blockers), "\n".join(score.strengths),
                "\n".join(score.gaps), score.german_requirement.status,
                score.german_requirement.evidence, score.hours_fit.status,
                score.hours_fit.evidence, score.experience_requirement.status,
                score.experience_requirement.evidence, score.reason, _now(),
            ),
        )
        self._conn.commit()

    def recent_runs(self, n: int = 5) -> list[dict]:
        cur = self._conn.cursor()
        rows = cur.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (n,)
        ).fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        self._conn.close()


def _split_lines(value: str | None) -> list[str]:
    return [line for line in (value or "").splitlines() if line]


__all__ = ["State", "deduplicate_listings"]
