"""Per-user limits: one active worker job at a time, and a daily cap on video uploads.

One GPU serves everyone, so a single user must not fill the queue. Call `check_can_queue` inside the same
BEGIN IMMEDIATE transaction that inserts the job, so two parallel requests can't both pass.
"""
import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status

from .config import get_settings

TS = "%Y-%m-%dT%H:%M:%S.000Z"  # same sortable shape as the DB's created_at


def active_jobs(conn: sqlite3.Connection, user_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM jobs WHERE user_id=? AND status IN ('queued','running')",
                        (user_id,)).fetchone()[0]


def uploads_last_24h(conn: sqlite3.Connection, user_id: int) -> list[str]:
    since = (datetime.now(timezone.utc) - timedelta(days=1)).strftime(TS)
    return [r[0] for r in conn.execute(
        "SELECT created_at FROM jobs WHERE user_id=? AND kind='transcribe' AND created_at>=? ORDER BY created_at",
        (user_id, since))]


def check_can_queue(conn: sqlite3.Connection, user_id: int, *, upload: bool = False) -> None:
    s = get_settings()
    if active_jobs(conn, user_id) >= s.max_active_jobs:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "You already have a job in progress. Wait for it to finish, then try again.")
    if upload:
        recent = uploads_last_24h(conn, user_id)
        if len(recent) >= s.max_uploads_per_day:
            oldest = datetime.strptime(recent[0][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
            wait_h = max(1, round((oldest + timedelta(days=1) - datetime.now(timezone.utc)).total_seconds() / 3600))
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                f"Daily limit reached: {s.max_uploads_per_day} video uploads per 24 hours. "
                                f"Try again in about {wait_h} hour{'s' if wait_h != 1 else ''}.",
                                headers={"Retry-After": str(wait_h * 3600)})
