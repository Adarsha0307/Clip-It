"""SQLite access. The jobs table doubles as the work queue (no Redis/Celery/RQ)."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    email           TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash   TEXT NOT NULL,
    is_admin        INTEGER NOT NULL DEFAULT 0,
    age_confirmed   INTEGER NOT NULL CHECK (age_confirmed = 1),
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS invite_codes (
    code        TEXT PRIMARY KEY,
    created_by  INTEGER REFERENCES users(id),
    used_by     INTEGER UNIQUE REFERENCES users(id),
    used_at     TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

-- kind: transcribe | render | create_voice | create_render ...
-- status: queued | running | done | failed
CREATE TABLE IF NOT EXISTS jobs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id),
    mode         TEXT NOT NULL CHECK (mode IN ('clip','create')),
    kind         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'queued'
                 CHECK (status IN ('queued','running','done','failed')),
    progress     REAL NOT NULL DEFAULT 0,
    params       TEXT NOT NULL DEFAULT '{}',   -- JSON
    result       TEXT NOT NULL DEFAULT '{}',   -- JSON (paths, attribution, ...)
    error        TEXT,
    parent_id    INTEGER REFERENCES jobs(id),
    attempts     INTEGER NOT NULL DEFAULT 0,  -- times claimed by the worker (stuck-job recovery)
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    started_at   TEXT,
    finished_at  TEXT,
    updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_jobs_queue ON jobs(status, id);
CREATE INDEX IF NOT EXISTS idx_jobs_user ON jobs(user_id, id);

-- Balance = SUM(delta). Never store a balance column.
CREATE TABLE IF NOT EXISTS credit_ledger (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    delta       INTEGER NOT NULL,
    reason      TEXT NOT NULL,  -- signup | job | purchase | admin_grant | refund
    job_id      INTEGER REFERENCES jobs(id),
    payment_id  INTEGER REFERENCES payments(id),
    note        TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_ledger_user ON credit_ledger(user_id);
-- A job is charged at most once; a payment credits at most once (webhook replay safety).
CREATE UNIQUE INDEX IF NOT EXISTS uq_ledger_job ON credit_ledger(job_id) WHERE job_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_ledger_payment ON credit_ledger(payment_id) WHERE payment_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS payments (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id              INTEGER NOT NULL REFERENCES users(id),
    pack                 TEXT NOT NULL,
    credits              INTEGER NOT NULL,
    amount_paise         INTEGER NOT NULL,
    currency             TEXT NOT NULL DEFAULT 'INR',
    razorpay_order_id    TEXT NOT NULL UNIQUE,
    razorpay_payment_id  TEXT UNIQUE,
    status               TEXT NOT NULL DEFAULT 'created'
                         CHECK (status IN ('created','paid','failed')),
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    verified_at          TEXT
);
CREATE INDEX IF NOT EXISTS idx_payments_user ON payments(user_id);
"""


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_settings().db_path
    # autocommit (explicit BEGIN when needed). check_same_thread=False: FastAPI opens the per-request
    # connection in one threadpool thread and may use it in another; use is still sequential.
    conn = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")  # API + worker read/write concurrently
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def init_db(db_path: Path | None = None) -> None:
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA)
        _migrate(conn)
    finally:
        conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    """Additive column migrations for databases created by earlier versions (the live clipper.db)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
    if "attempts" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0")


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def db_dep() -> Iterator[sqlite3.Connection]:
    """FastAPI dependency: one connection per request."""
    with get_conn() as conn:
        yield conn
