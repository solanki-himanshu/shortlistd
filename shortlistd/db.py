from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def canonical_job_id(url: str, company: str, title: str) -> str:
    key = (url or f"{company}::{title}").strip().lower()
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


class JobDatabase:
    """SQLite storage for discovered jobs, outreach drafts, and run history."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    location TEXT DEFAULT '',
                    work_mode TEXT DEFAULT 'unknown',
                    url TEXT NOT NULL,
                    source TEXT NOT NULL,
                    posted_at TEXT DEFAULT '',
                    description TEXT DEFAULT '',
                    hr_emails TEXT DEFAULT '[]',
                    matched_track TEXT DEFAULT '',
                    location_tier TEXT DEFAULT '',
                    fit_score REAL DEFAULT 0.0,
                    score_reasons TEXT DEFAULT '[]',
                    eligible_for_tailor INTEGER DEFAULT 0,
                    tailored_pdf TEXT DEFAULT '',
                    tailored_docx TEXT DEFAULT '',
                    status TEXT DEFAULT 'new',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outreach_drafts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    recipient TEXT DEFAULT '',
                    subject TEXT DEFAULT '',
                    body TEXT NOT NULL,
                    gmail_saved INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(job_id) REFERENCES jobs(id)
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    finished_at TEXT DEFAULT '',
                    fetched_count INTEGER DEFAULT 0,
                    new_count INTEGER DEFAULT 0,
                    tailored_count INTEGER DEFAULT 0,
                    llm_provider TEXT DEFAULT 'deterministic',
                    notes TEXT DEFAULT ''
                );
                """
            )

    def upsert_job(self, job: Dict[str, Any]) -> bool:
        """Insert a job if new; update metadata if existing. Returns True if newly inserted."""
        jid = job.get("id") or canonical_job_id(
            job.get("url", ""), job.get("company", ""), job.get("title", "")
        )
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute("SELECT id FROM jobs WHERE id = ?", (jid,)).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE jobs SET
                        matched_track = COALESCE(NULLIF(?, ''), matched_track),
                        location_tier = COALESCE(NULLIF(?, ''), location_tier),
                        fit_score = CASE WHEN ? > 0 THEN ? ELSE fit_score END,
                        score_reasons = CASE WHEN ? != '[]' THEN ? ELSE score_reasons END,
                        eligible_for_tailor = MAX(eligible_for_tailor, ?),
                        tailored_pdf = COALESCE(NULLIF(?, ''), tailored_pdf),
                        tailored_docx = COALESCE(NULLIF(?, ''), tailored_docx),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        job.get("matched_track", ""),
                        job.get("location_tier", ""),
                        float(job.get("fit_score", 0.0)),
                        float(job.get("fit_score", 0.0)),
                        json.dumps(job.get("score_reasons", [])),
                        json.dumps(job.get("score_reasons", [])),
                        int(bool(job.get("eligible_for_tailor", False))),
                        job.get("tailored_pdf", ""),
                        job.get("tailored_docx", ""),
                        now,
                        jid,
                    ),
                )
                return False

            conn.execute(
                """
                INSERT INTO jobs (
                    id, title, company, location, work_mode, url, source, posted_at,
                    description, hr_emails, matched_track, location_tier, fit_score,
                    score_reasons, eligible_for_tailor, tailored_pdf, tailored_docx,
                    status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    jid,
                    job.get("title", "").strip() or "Untitled Role",
                    job.get("company", "").strip() or "Unknown Company",
                    job.get("location", "").strip(),
                    job.get("work_mode", "unknown"),
                    job.get("url", "").strip(),
                    job.get("source", "manual"),
                    job.get("posted_at", ""),
                    job.get("description", ""),
                    json.dumps(job.get("hr_emails", [])),
                    job.get("matched_track", ""),
                    job.get("location_tier", ""),
                    float(job.get("fit_score", 0.0)),
                    json.dumps(job.get("score_reasons", [])),
                    int(bool(job.get("eligible_for_tailor", False))),
                    job.get("tailored_pdf", ""),
                    job.get("tailored_docx", ""),
                    job.get("status", "new"),
                    now,
                    now,
                ),
            )
            return True

    def list_jobs(
        self,
        min_score: float = 0.0,
        status: Optional[str] = None,
        track: Optional[str] = None,
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        clauses = ["fit_score >= ?"]
        params: List[Any] = [min_score]
        if status and status != "all":
            clauses.append("status = ?")
            params.append(status)
        if track and track != "all":
            clauses.append("matched_track = ?")
            params.append(track)
        sql = f"SELECT * FROM jobs WHERE {' AND '.join(clauses)} ORDER BY fit_score DESC, created_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        for r in rows:
            r["hr_emails"] = json.loads(r.get("hr_emails") or "[]")
            r["score_reasons"] = json.loads(r.get("score_reasons") or "[]")
        return rows

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["hr_emails"] = json.loads(d.get("hr_emails") or "[]")
        d["score_reasons"] = json.loads(d.get("score_reasons") or "[]")
        return d

    def update_status(self, job_id: str, status: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?",
                (status, utc_now_iso(), job_id),
            )

    def delete_job(self, job_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM outreach_drafts WHERE job_id = ?", (job_id,))
            conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))

    def save_tailored_paths(self, job_id: str, pdf_path: str, docx_path: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET tailored_pdf = ?, tailored_docx = ?, updated_at = ? WHERE id = ?",
                (pdf_path, docx_path, utc_now_iso(), job_id),
            )

    def add_outreach_draft(
        self, job_id: str, channel: str, recipient: str, subject: str, body: str, gmail_saved: bool = False
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO outreach_drafts (job_id, channel, recipient, subject, body, gmail_saved, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (job_id, channel, recipient, subject, body, int(gmail_saved), utc_now_iso()),
            )

    def get_drafts(self, job_id: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM outreach_drafts WHERE job_id = ? ORDER BY id DESC", (job_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    def has_gmail_saved_draft(self, job_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM outreach_drafts WHERE job_id = ? AND gmail_saved = 1 LIMIT 1", (job_id,)
            ).fetchone()
        return row is not None

    def mark_job_gmail_saved(self, job_id: str, recipient: str = "") -> None:
        with self._connect() as conn:
            if recipient:
                conn.execute(
                    "UPDATE outreach_drafts SET gmail_saved = 1, recipient = ? WHERE job_id = ? AND channel = 'cold_email'",
                    (recipient, job_id),
                )
            else:
                conn.execute(
                    "UPDATE outreach_drafts SET gmail_saved = 1 WHERE job_id = ? AND channel = 'cold_email'",
                    (job_id,),
                )

    def record_run(self, started_at: str, fetched: int, new: int, tailored: int, provider: str, notes: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (started_at, finished_at, fetched_count, new_count, tailored_count, llm_provider, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (started_at, utc_now_iso(), fetched, new, tailored, provider, notes),
            )

    def latest_runs(self, limit: int = 10) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def export_csv(self, dest_path: Path) -> Path:
        jobs = self.list_jobs(min_score=0.0, limit=5000)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        cols = [
            "id", "company", "title", "matched_track", "location", "work_mode",
            "location_tier", "fit_score", "eligible_for_tailor", "status",
            "url", "source", "posted_at", "hr_emails", "tailored_pdf", "created_at",
        ]
        with open(dest_path, "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(cols)
            for j in jobs:
                writer.writerow([
                    ", ".join(j[c]) if isinstance(j.get(c), list) else j.get(c, "")
                    for c in cols
                ])
        return dest_path
