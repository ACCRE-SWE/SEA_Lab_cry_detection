"""SQLite job ledger, stored on the shared distributed storage.

Set TRANSCRIBE_DB to the shared path, e.g. /shared/transcription/transcription.db
"""

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import config, subject

DEFAULT_DB_PATH = str(Path(__file__).resolve().parents[2] / "transcription.db")
AUDIO_EXTS = {".wav", ".mp3", ".flac", ".m4a", ".ogg"}


def inbox_files(input_dir: str) -> list[str]:
    """Audio files in input_dir that have no job row yet."""
    d = Path(input_dir)
    if not d.is_dir():
        return []
    done = {os.path.realpath(r["input_path"]) for r in list_jobs()}
    return sorted(
        str(p)
        for p in d.iterdir()
        if p.is_file() and p.suffix.lower() in AUDIO_EXTS and os.path.realpath(str(p)) not in done
    )


def pending_subjects(input_dir: str) -> list[str]:
    """Subject dirs under input_dir with wavs and no job row yet."""
    d = Path(input_dir)
    if not d.is_dir():
        return []
    done = {os.path.realpath(r["input_path"]) for r in list_jobs()}
    return sorted(
        str(p)
        for p in d.iterdir()
        if p.is_dir() and os.path.realpath(str(p)) not in done and subject.Subject.from_dir(p).wavs
    )


def _db_path() -> str:
    return config.get("TRANSCRIBE_DB", DEFAULT_DB_PATH)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def init() -> None:
    with connect() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY,
                user TEXT NOT NULL,
                input_path TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending','processing','finished','failed')),
                slurm_job_id TEXT,
                submitted_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT,
                error TEXT)"""
        )


def add_job(user: str, input_path: str) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO jobs (user, input_path, status, submitted_at) VALUES (?, ?, 'pending', ?)",
            (user, input_path, _now()),
        )
        return cur.lastrowid


def set_slurm_job_id(job_id: int, slurm_job_id: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE jobs SET slurm_job_id = ? WHERE id = ?", (slurm_job_id, job_id))


def start_job(job_id: int) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE jobs SET status = 'processing', started_at = ? WHERE id = ?",
            (_now(), job_id),
        )


def finish_job(job_id: int, ok: bool, error: str | None = None) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE jobs SET status = ?, finished_at = ?, error = ? WHERE id = ?",
            ("finished" if ok else "failed", _now(), error, job_id),
        )


def get_job(job_id: int) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()


def list_jobs(status: str | None = None) -> list[sqlite3.Row]:
    with connect() as conn:
        if status:
            return conn.execute("SELECT * FROM jobs WHERE status = ? ORDER BY id DESC", (status,)).fetchall()
        return conn.execute("SELECT * FROM jobs ORDER BY id DESC").fetchall()


def delete_job(job_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
