"""SQLite application tracker."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from .config import DATA_DIR, ensure_dirs
from .models import Job

STATUSES = [
    "new",          # found, passed rule filters
    "filtered",     # rejected by rule filters (reason in notes)
    "scored",       # LLM fit score assigned
    "low_fit",      # below min_fit_score
    "tailored",     # resume + cover letter generated, ready to apply
    "applied",
    "manual",       # needs you to apply by hand (Workday, LinkedIn, ...)
    "interview",
    "offer",
    "rejected",
    "skipped",      # you chose to skip
    "closed",       # posting gone
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    key TEXT PRIMARY KEY,
    id INTEGER UNIQUE,
    title TEXT, company TEXT, url TEXT, source TEXT, ats TEXT,
    data TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    fit_score REAL, fit_reasons TEXT,
    ats_before REAL, ats_after REAL,
    resume_path TEXT, cover_path TEXT, packet_dir TEXT,
    notes TEXT DEFAULT '',
    first_seen TEXT, updated_at TEXT, applied_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
    job_key TEXT, at TEXT, status TEXT, note TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DB:
    def __init__(self, path: Optional[Path] = None):
        ensure_dirs()
        self.path = path or DATA_DIR / "jobbot.sqlite"
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    # -- writes -----------------------------------------------------------
    def upsert_job(self, job: Job, status: str = "new", notes: str = "") -> tuple[bool, dict]:
        """Insert if unseen. Returns (inserted, row)."""
        row = self.get(job.key)
        if row:
            # Keep the richer description if a later source has one.
            old = json.loads(row["data"])
            if len(job.description) > len(old.get("description", "")) + 200:
                old.update({k: v for k, v in job.to_dict().items() if v})
                self.conn.execute("UPDATE jobs SET data=?, updated_at=? WHERE key=?",
                                  (json.dumps(old), now(), job.key))
                self.conn.commit()
            return False, dict(self.get(job.key))
        next_id = (self.conn.execute("SELECT COALESCE(MAX(id),0)+1 FROM jobs").fetchone()[0])
        self.conn.execute(
            "INSERT INTO jobs (key,id,title,company,url,source,ats,data,status,notes,first_seen,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (job.key, next_id, job.title, job.company, job.url, job.source, job.ats,
             json.dumps(job.to_dict()), status, notes, now(), now()),
        )
        self.log(job.key, status, notes)
        self.conn.commit()
        return True, dict(self.get(job.key))

    def update(self, key: str, **fields) -> None:
        if not fields:
            return
        if "data" in fields and not isinstance(fields["data"], str):
            fields["data"] = json.dumps(fields["data"])
        fields["updated_at"] = now()
        cols = ", ".join(f"{k}=?" for k in fields)
        self.conn.execute(f"UPDATE jobs SET {cols} WHERE key=?", (*fields.values(), key))
        if "status" in fields:
            self.log(key, fields["status"], fields.get("notes", ""))
        self.conn.commit()

    def set_status(self, key: str, status: str, note: str = "") -> None:
        if status not in STATUSES:
            raise ValueError(f"unknown status {status!r}; choose from {STATUSES}")
        extra = {"applied_at": now()} if status == "applied" else {}
        self.update(key, status=status, **extra)
        if note:
            row = self.get(key)
            notes = (row["notes"] + "\n" if row["notes"] else "") + note
            self.conn.execute("UPDATE jobs SET notes=? WHERE key=?", (notes, key))
            self.conn.commit()

    def log(self, key: str, status: str, note: str = "") -> None:
        self.conn.execute("INSERT INTO events VALUES (?,?,?,?)", (key, now(), status, note))

    # -- reads ------------------------------------------------------------
    def get(self, key_or_id) -> Optional[sqlite3.Row]:
        if isinstance(key_or_id, int) or str(key_or_id).isdigit():
            return self.conn.execute("SELECT * FROM jobs WHERE id=?", (int(key_or_id),)).fetchone()
        return self.conn.execute("SELECT * FROM jobs WHERE key=?", (key_or_id,)).fetchone()

    def job(self, row) -> Job:
        d = json.loads(row["data"])
        return Job(**{k: v for k, v in d.items() if k in Job.__dataclass_fields__})

    def by_status(self, *statuses: str, order: str = "fit_score DESC, id") -> list[sqlite3.Row]:
        q = ",".join("?" * len(statuses))
        return self.conn.execute(
            f"SELECT * FROM jobs WHERE status IN ({q}) ORDER BY {order}", statuses
        ).fetchall()

    def all(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM jobs ORDER BY id DESC").fetchall()

    def counts(self) -> dict[str, int]:
        return {r[0]: r[1] for r in self.conn.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status")}

    def events(self, key: str) -> Iterable[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM events WHERE job_key=? ORDER BY at", (key,)).fetchall()
