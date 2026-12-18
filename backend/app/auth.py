"""Signup (optional invite code + 18+), login, /me."""
import re
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator

from . import credits, throttle
from .admin import is_admin_email
from .config import get_settings
from .db import db_dep
from .security import (clear_media_cookie, create_token, current_user, hash_password, set_media_cookie,
                       verify_password)

router = APIRouter()

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[A-Za-z]{2,}$")


class SignupIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)
    invite_code: str = Field(default="", max_length=64)  # optional unless INVITE_REQUIRED=true
    age_confirmed: bool

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("invalid email")
        return v


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


@router.post("/auth/signup", response_model=TokenOut, status_code=201)
def signup(body: SignupIn, request: Request, response: Response, conn: sqlite3.Connection = Depends(db_dep)):
    ip_key = f"signup:{throttle.client_ip(request)}"
    s = get_settings()
    code = body.invite_code.strip()
    if not code and s.invite_required:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "An invite code is required")
    throttle.check((throttle.signup_by_ip, ip_key))  # wrong invite codes count: stops code guessing
    if not code:
        throttle.check((throttle.open_signup_by_ip, ip_key))  # few code-less accounts per visitor per day
    if not body.age_confirmed:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You must confirm you are 18 or older")
    pw_hash = hash_password(body.password)  # slow; do it before taking the write lock
    conn.execute("BEGIN IMMEDIATE")
    try:
        invite = None
        if code:  # a typed code must be real: a typo should not silently sign up without it
            invite = conn.execute("SELECT code FROM invite_codes WHERE code=? AND used_by IS NULL", (code,)).fetchone()
            if invite is None:
                throttle.signup_by_ip.fail(ip_key)
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid or already used invite code")
        if conn.execute("SELECT 1 FROM users WHERE email=?", (body.email,)).fetchone():
            raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
        is_admin = int(bool(s.admin_email) and body.email == s.admin_email.strip().lower())
        uid = conn.execute(
            "INSERT INTO users(email,password_hash,is_admin,age_confirmed) VALUES(?,?,?,1)",
            (body.email, pw_hash, is_admin),
        ).lastrowid
        if invite is not None:
            conn.execute(
                "UPDATE invite_codes SET used_by=?, used_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE code=?",
                (uid, invite["code"]),
            )
        credits.add(conn, uid, s.signup_credits, "signup")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    if invite is None:
        throttle.open_signup_by_ip.fail(ip_key)  # counts successful code-less signups
    set_media_cookie(response, uid)
    return TokenOut(access_token=create_token(uid))


@router.post("/auth/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, response: Response, conn: sqlite3.Connection = Depends(db_dep)):
    email = body.email.strip().lower()
    by_email, by_ip = f"login:{email}", f"login:{throttle.client_ip(request)}"
    throttle.check((throttle.login_by_email, by_email), (throttle.login_by_ip, by_ip))
    user = conn.execute("SELECT id,password_hash FROM users WHERE email=?", (email,)).fetchone()
    # same error for unknown email and wrong password (no account enumeration)
    if user is None or not verify_password(body.password, user["password_hash"]):
        throttle.login_by_email.fail(by_email)
        throttle.login_by_ip.fail(by_ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    throttle.login_by_email.reset(by_email)
    set_media_cookie(response, user["id"])  # lets <video>/<audio> tags load the user's own files
    return TokenOut(access_token=create_token(user["id"]))


@router.post("/auth/logout", status_code=204)
def logout(response: Response):
    clear_media_cookie(response)
    response.status_code = 204


@router.get("/me")
def me(user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    return {
        "id": user["id"],
        "email": user["email"],
        "is_admin": is_admin_email(user["email"]),  # live from ADMIN_EMAIL, not the signup-time flag
        "credits": credits.balance(conn, user["id"]),
        "credits_available": credits.available(conn, user["id"]),
        "created_at": user["created_at"],
    }
