"""Admin API: only the account whose email equals ADMIN_EMAIL. Everyone else gets 404 (the area's existence
is not revealed, same rule as wrong-owner resources).

Users, jobs, credits (ledger only: a grant is a ledger row, never a balance edit), invite codes.
"""
import json
import secrets
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator

from . import credits
from .config import get_settings
from .db import db_dep
from .security import current_user

router = APIRouter(prefix="/admin")

MAX_GRANT = 10_000


def is_admin_email(email: str) -> bool:
    """Decided at request time from ADMIN_EMAIL, so changing .env takes effect without touching the DB."""
    admin = get_settings().admin_email.strip().lower()
    return bool(admin) and email.strip().lower() == admin


def admin_user(user=Depends(current_user)) -> sqlite3.Row:
    if not is_admin_email(user["email"]):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return user


def _user_row(conn: sqlite3.Connection, r: sqlite3.Row) -> dict:
    return {
        "id": r["id"], "email": r["email"], "is_admin": is_admin_email(r["email"]), "created_at": r["created_at"],
        "credits": credits.balance(conn, r["id"]), "credits_available": credits.available(conn, r["id"]),
        "jobs": r["jobs"], "active_jobs": r["active_jobs"], "last_job_at": r["last_job_at"],
    }


# ---------------------------------------------------------------- overview

@router.get("/stats")
def stats(_=Depends(admin_user), conn: sqlite3.Connection = Depends(db_dep)):
    by_status = {r["status"]: r["n"] for r in conn.execute("SELECT status, COUNT(*) n FROM jobs GROUP BY status")}
    by_kind = {r["kind"]: r["n"] for r in conn.execute("SELECT kind, COUNT(*) n FROM jobs GROUP BY kind")}
    led = {r["reason"]: r["total"] for r in conn.execute("SELECT reason, SUM(delta) total FROM credit_ledger GROUP BY reason")}
    return {
        "users": conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "jobs_by_status": by_status,
        "jobs_by_kind": by_kind,
        "credits": {
            "granted_signup": led.get("signup", 0),
            "granted_admin": led.get("admin_grant", 0),
            "purchased": led.get("purchase", 0),
            "spent": -led.get("job", 0),
            "outstanding": sum(led.values()),
        },
        "invites": {
            "unused": conn.execute("SELECT COUNT(*) FROM invite_codes WHERE used_by IS NULL").fetchone()[0],
            "used": conn.execute("SELECT COUNT(*) FROM invite_codes WHERE used_by IS NOT NULL").fetchone()[0],
        },
    }


# ---------------------------------------------------------------- users + credits

USER_SQL = """
SELECT u.*, COUNT(j.id) jobs,
       SUM(CASE WHEN j.status IN ('queued','running') THEN 1 ELSE 0 END) active_jobs,
       MAX(j.created_at) last_job_at
FROM users u LEFT JOIN jobs j ON j.user_id = u.id
"""


@router.get("/users")
def list_users(q: str = Query("", max_length=100), limit: int = Query(200, ge=1, le=500),
               _=Depends(admin_user), conn: sqlite3.Connection = Depends(db_dep)):
    like = f"%{q.strip()}%"
    rows = conn.execute(USER_SQL + " WHERE u.email LIKE ? GROUP BY u.id ORDER BY u.id DESC LIMIT ?",
                        (like, limit)).fetchall()
    return [_user_row(conn, r) for r in rows]


def _get_user(conn: sqlite3.Connection, user_id: int) -> sqlite3.Row:
    r = conn.execute(USER_SQL + " WHERE u.id=? GROUP BY u.id", (user_id,)).fetchone()
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return r


@router.get("/users/{user_id}")
def get_user(user_id: int, _=Depends(admin_user), conn: sqlite3.Connection = Depends(db_dep)):
    out = _user_row(conn, _get_user(conn, user_id))
    out["ledger"] = [dict(r) for r in conn.execute(
        "SELECT id, delta, reason, job_id, note, created_at FROM credit_ledger WHERE user_id=? ORDER BY id DESC LIMIT 200",
        (user_id,))]
    return out


class GrantIn(BaseModel):
    user_id: int
    delta: int = Field(ge=-MAX_GRANT, le=MAX_GRANT)
    note: str = Field(min_length=3, max_length=200)

    @field_validator("delta")
    @classmethod
    def _nonzero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("must not be 0")
        return v

    @field_validator("note")
    @classmethod
    def _note(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 3:
            raise ValueError("write a short reason")
        return v


@router.post("/credits", status_code=201)
def grant_credits(body: GrantIn, admin=Depends(admin_user), conn: sqlite3.Connection = Depends(db_dep)):
    """Grant (or remove, with a negative delta) credits as a ledger row. A removal can't push the balance
    below what queued/running jobs have reserved."""
    _get_user(conn, body.user_id)
    conn.execute("BEGIN IMMEDIATE")  # balance check + insert atomically
    try:
        if body.delta < 0 and credits.available(conn, body.user_id) + body.delta < 0:
            have = credits.available(conn, body.user_id)
            raise HTTPException(status.HTTP_409_CONFLICT, f"User has only {have} available credits to remove")
        credits.add(conn, body.user_id, body.delta, "admin_grant", note=f"{body.note} (by {admin['email']})")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return _user_row(conn, _get_user(conn, body.user_id))


# ---------------------------------------------------------------- jobs

@router.get("/jobs")
def list_jobs(status_: str | None = Query(None, alias="status", pattern="^(queued|running|done|failed)$"),
              user_id: int | None = None, limit: int = Query(200, ge=1, le=500),
              _=Depends(admin_user), conn: sqlite3.Connection = Depends(db_dep)):
    where, args = [], []
    if status_:
        where.append("j.status=?")
        args.append(status_)
    if user_id:
        where.append("j.user_id=?")
        args.append(user_id)
    sql = ("SELECT j.*, u.email FROM jobs j JOIN users u ON u.id=j.user_id"
           + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY j.id DESC LIMIT ?")
    out = []
    for r in conn.execute(sql, (*args, limit)):
        params = json.loads(r["params"])
        out.append({  # admin sees the same safe fields as users, plus who owns it; never server paths
            "id": r["id"], "user_id": r["user_id"], "email": r["email"], "mode": r["mode"], "kind": r["kind"],
            "status": r["status"], "progress": round(r["progress"], 1), "error": r["error"],
            "source_name": params.get("source_name"), "duration": params.get("duration"),
            "credits": params.get("credits"), "parent_id": r["parent_id"],
            "created_at": r["created_at"], "finished_at": r["finished_at"],
        })
    return out


# ---------------------------------------------------------------- invite codes

@router.get("/invites")
def list_invites(_=Depends(admin_user), conn: sqlite3.Connection = Depends(db_dep)):
    rows = conn.execute(
        "SELECT i.code, i.created_at, i.used_at, u.email used_by_email, c.email created_by_email "
        "FROM invite_codes i LEFT JOIN users u ON u.id=i.used_by LEFT JOIN users c ON c.id=i.created_by "
        "ORDER BY (i.used_by IS NOT NULL), i.created_at DESC LIMIT 500").fetchall()
    return [dict(r) for r in rows]


class InviteIn(BaseModel):
    count: int = Field(1, ge=1, le=50)


@router.post("/invites", status_code=201)
def create_invites(body: InviteIn, admin=Depends(admin_user), conn: sqlite3.Connection = Depends(db_dep)):
    codes = []
    for _ in range(body.count):
        code = secrets.token_urlsafe(9)  # 12 chars, ~72 bits: not guessable
        conn.execute("INSERT INTO invite_codes(code, created_by) VALUES(?,?)", (code, admin["id"]))
        codes.append(code)
    return {"codes": codes}


@router.delete("/invites/{code}", status_code=204)
def revoke_invite(code: str, _=Depends(admin_user), conn: sqlite3.Connection = Depends(db_dep)):
    row = conn.execute("SELECT used_by FROM invite_codes WHERE code=?", (code,)).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invite code not found")
    if row["used_by"] is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This code was already used and can't be revoked")
    conn.execute("DELETE FROM invite_codes WHERE code=? AND used_by IS NULL", (code,))
