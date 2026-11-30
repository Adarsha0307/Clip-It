"""Credit ledger. Balance is always SUM(delta); there is no balance column."""
import math
import sqlite3

from .config import get_settings


def balance(conn: sqlite3.Connection, user_id: int) -> int:
    return conn.execute("SELECT COALESCE(SUM(delta),0) FROM credit_ledger WHERE user_id=?", (user_id,)).fetchone()[0]


def reserved(conn: sqlite3.Connection, user_id: int) -> int:
    """Credits that queued/running jobs will charge on success (prevents overspending by parallel uploads)."""
    return conn.execute(
        "SELECT COALESCE(SUM(json_extract(params,'$.credits')),0) FROM jobs"
        " WHERE user_id=? AND status IN ('queued','running')",
        (user_id,),
    ).fetchone()[0]


def available(conn: sqlite3.Connection, user_id: int) -> int:
    return balance(conn, user_id) - reserved(conn, user_id)


def clip_cost(duration_seconds: float) -> int:
    """1 credit per started minute of source video (configurable rate)."""
    return max(1, math.ceil(duration_seconds / 60)) * get_settings().clip_credits_per_minute


def add(conn: sqlite3.Connection, user_id: int, delta: int, reason: str, *, job_id=None, payment_id=None, note=None) -> None:
    conn.execute(
        "INSERT INTO credit_ledger(user_id,delta,reason,job_id,payment_id,note) VALUES(?,?,?,?,?,?)",
        (user_id, delta, reason, job_id, payment_id, note),
    )


def charge_job(conn: sqlite3.Connection, user_id: int, job_id: int, amount: int) -> bool:
    """Deduct once per job. Returns False if this job was already charged (unique index)."""
    try:
        add(conn, user_id, -amount, "job", job_id=job_id)
        return True
    except sqlite3.IntegrityError:
        return False
