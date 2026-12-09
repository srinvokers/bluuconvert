"""SQLite job metadata store.

Tables (no document contents in the DB, only paths + metadata):
- conversion_jobs(id, user_id nullable, original_filename, source_format,
  target_format, file_size, status, engine, error_message, created_at,
  completed_at, expires_at)
- conversion_files(id, job_id, input_storage_path, output_storage_path,
  output_filename, mime_type, file_size, created_at)

DB file: apps/api/jobs.db (gitignored), unless BLUUCONVERT_DB_PATH
is set (tests point it at a temp file; Docker points it at the
storage volume so the DB survives container recreation).
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(
    os.environ.get("BLUUCONVERT_DB_PATH")
    or os.environ.get("OPENCONVERT_DB_PATH")  # legacy name, still honored
    or Path(__file__).resolve().parent.parent / "jobs.db"
)

# How long jobs/files are kept (hours), from RETENTION_HOURS.
# The same value drives the file purge (workers/cleanup-worker) and
# the DB expiry below, so rows and files disappear together.
DEFAULT_RETENTION_HOURS = 1.0
MAX_RETENTION_HOURS = 24 * 7


def retention_hours() -> float:
    """Configured retention in hours (RETENTION_HOURS, default 1).

    Invalid, empty or missing values fall back to the default and
    out-of-range values are clamped to 0.25..168h. Never raises — a
    bad env var must not crash startup.
    """
    raw = os.environ.get("RETENTION_HOURS")
    if raw is None or not str(raw).strip():
        return DEFAULT_RETENTION_HOURS
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return DEFAULT_RETENTION_HOURS
    return max(0.25, min(MAX_RETENTION_HOURS, value))


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS conversion_jobs (
                id TEXT PRIMARY KEY,
                user_id TEXT,
                original_filename TEXT NOT NULL,
                source_format TEXT NOT NULL,
                target_format TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                status TEXT NOT NULL,
                engine TEXT,
                error_message TEXT,
                created_at TEXT NOT NULL,
                completed_at TEXT,
                expires_at TEXT,
                options TEXT
            );
            CREATE TABLE IF NOT EXISTS conversion_files (
                id TEXT PRIMARY KEY,
                job_id TEXT,
                input_storage_path TEXT,
                output_storage_path TEXT,
                output_filename TEXT,
                mime_type TEXT,
                file_size INTEGER,
                created_at TEXT NOT NULL
            );
            """
        )
        # Migration for DBs created before the `options` column
        # existed (retry needs the original conversion options):
        # add it if missing, ignore if already there.
        cols = [r[1] for r in conn.execute("PRAGMA table_info(conversion_jobs)")]
        if "options" not in cols:
            conn.execute("ALTER TABLE conversion_jobs ADD COLUMN options TEXT")


def create_job(job_id: str, original_filename: str, source_format: str,
               target_format: str, file_size: int, user_id: str | None = None,
               options: dict | None = None) -> dict:
    """Create a job row.

    ``options`` (quality/width/height/pages) is stored as JSON so a
    retry re-runs with the same options the job was created with,
    instead of silently falling back to defaults.
    """
    import json

    now = _utcnow()
    expires = (datetime.now(timezone.utc) + timedelta(hours=retention_hours())).isoformat()
    with _connect() as conn:
        conn.execute(
            "INSERT INTO conversion_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (job_id, user_id, original_filename, source_format, target_format,
             file_size, "pending", None, None, now, None, expires,
             json.dumps(options) if options is not None else None),
        )
    return get_job(job_id)


def update_job(job_id: str, **fields) -> dict | None:
    allowed = {"status", "engine", "error_message", "completed_at"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return get_job(job_id)
    sql = "UPDATE conversion_jobs SET " + ", ".join(f"{k}=?" for k in sets) + " WHERE id=?"
    with _connect() as conn:
        conn.execute(sql, (*sets.values(), job_id))
    return get_job(job_id)


def get_job(job_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM conversion_jobs WHERE id=?", (job_id,)).fetchone()
    return dict(row) if row else None


def delete_job(job_id: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM conversion_jobs WHERE id=?", (job_id,))


def create_file(file_id: str, job_id: str | None, input_storage_path: str | None,
                output_storage_path: str | None, output_filename: str | None,
                mime_type: str | None, file_size: int | None) -> dict:
    with _connect() as conn:
        conn.execute(
            "INSERT INTO conversion_files VALUES (?,?,?,?,?,?,?,?)",
            (file_id, job_id, input_storage_path, output_storage_path,
             output_filename, mime_type, file_size, _utcnow()),
        )
    return get_file(file_id)


def get_file(file_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM conversion_files WHERE id=?", (file_id,)).fetchone()
    return dict(row) if row else None


def get_input_file_for_job(job_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM conversion_files WHERE job_id=? AND input_storage_path IS NOT NULL"
            " ORDER BY created_at LIMIT 1",
            (job_id,),
        ).fetchone()
    return dict(row) if row else None


def get_output_file_for_job(job_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM conversion_files WHERE job_id=? AND output_storage_path IS NOT NULL"
            " ORDER BY created_at DESC LIMIT 1",
            (job_id,),
        ).fetchone()
    return dict(row) if row else None


def get_output_files_for_jobs(job_ids: list[str]) -> dict[str, dict]:
    """Output file rows for many jobs in one query (job-list N+1 fix).

    Returns ``{job_id: row}`` (latest output per job). Building the
    job list used to issue one query per job; the list endpoint now
    calls this once for the whole page.
    """
    if not job_ids:
        return {}
    placeholders = ",".join("?" for _ in job_ids)
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM conversion_files WHERE job_id IN (" + placeholders + ")"
            " AND output_storage_path IS NOT NULL"
            " ORDER BY created_at DESC",
            job_ids,
        ).fetchall()
    out: dict[str, dict] = {}
    for row in rows:
        d = dict(row)
        out.setdefault(d["job_id"], d)
    return out


def set_file_job(file_id: str, job_id: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE conversion_files SET job_id=? WHERE id=?", (job_id, file_id))


def delete_file(file_id: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM conversion_files WHERE id=?", (file_id,))


def delete_files_for_job(job_id: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM conversion_files WHERE job_id=?", (job_id,))


def purge_expired_rows(now: str | None = None, retention: float | None = None) -> dict:
    """Delete expired jobs and their file rows (M3).

    Jobs carry ``expires_at`` (created + retention); file rows linked to an
    expired job go with it. Standalone uploads (``job_id IS NULL``,
    e.g. ``POST /files/upload`` with no conversion) have no expiry
    column, so they expire on age instead. Returns counts. The
    storage files themselves are removed by the cleanup worker's
    ``purge_expired`` — the periodic task in ``apps/api/main.py``
    runs both together.
    """
    now = now or _utcnow()
    retention = retention if retention is not None else retention_hours()
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=retention)).isoformat()
    with _connect() as conn:
        cur = conn.execute(
            "DELETE FROM conversion_files WHERE job_id IN "
            "(SELECT id FROM conversion_jobs WHERE expires_at < ?)",
            (now,),
        )
        files_for_expired_jobs = cur.rowcount
        cur = conn.execute(
            "DELETE FROM conversion_jobs WHERE expires_at < ?", (now,)
        )
        jobs = cur.rowcount
        cur = conn.execute(
            "DELETE FROM conversion_files WHERE job_id IS NULL AND created_at < ?",
            (cutoff,),
        )
        orphan_files = cur.rowcount
    return {
        "jobs": jobs,
        "files_for_expired_jobs": files_for_expired_jobs,
        "orphan_files": orphan_files,
    }


VALID_STATUSES = ("pending", "processing", "completed", "failed")


def _validate_status(status: str | None) -> str | None:
    if status is None:
        return None
    if status not in VALID_STATUSES:
        raise ValueError(f"invalid status: {status!r}")
    return status


def _clamp_limit(limit: int) -> int:
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        return 50
    return max(1, min(100, limit))


def list_jobs(status: str | None = None, limit: int = 50, offset: int = 0) -> list[dict]:
    """Job dicts ordered by created_at DESC (newest first).

    ``status`` must be one of VALID_STATUSES (ValueError otherwise);
    ``limit`` is clamped to 1..100 and ``offset`` to >= 0.
    """
    _validate_status(status)
    limit = _clamp_limit(limit)
    try:
        offset = max(0, int(offset))
    except (TypeError, ValueError):
        offset = 0
    sql = "SELECT * FROM conversion_jobs"
    params: list = []
    if status is not None:
        sql += " WHERE status=?"
        params.append(status)
    sql += " ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])
    with _connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def count_jobs(status: str | None = None) -> int:
    """Number of jobs, optionally filtered by status."""
    _validate_status(status)
    sql = "SELECT COUNT(*) FROM conversion_jobs"
    params: list = []
    if status is not None:
        sql += " WHERE status=?"
        params.append(status)
    with _connect() as conn:
        row = conn.execute(sql, params).fetchone()
    return row[0] if row else 0
