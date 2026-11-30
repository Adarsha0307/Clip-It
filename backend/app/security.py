"""Password hashing (bcrypt) and short-lived JWT access tokens."""
import sqlite3
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import get_settings
from .db import db_dep

_bearer = HTTPBearer(auto_error=False)
ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("ascii"))
    except ValueError:
        return False


MEDIA_COOKIE = "clipper_media"


def create_token(user_id: int, typ: str = "access") -> str:
    """typ='access': Bearer token for the API. typ='media': only for the media cookie (GET files)."""
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "typ": typ, "iat": now, "exp": now + timedelta(minutes=s.jwt_minutes)}
    return jwt.encode(payload, s.jwt_secret.get_secret_value(), algorithm=ALGORITHM)


def _unauthorized() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})


def _user_from_token(token: str, typ: str, conn: sqlite3.Connection) -> sqlite3.Row:
    try:
        payload = jwt.decode(token, get_settings().jwt_secret.get_secret_value(), algorithms=[ALGORITHM],
                             options={"require": ["exp", "sub"]})
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, ValueError):
        raise _unauthorized()
    if payload.get("typ", "access") != typ:  # a media token can never call the API (and vice versa)
        raise _unauthorized()
    user = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if user is None:
        raise _unauthorized()
    return user


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    conn: sqlite3.Connection = Depends(db_dep),
) -> sqlite3.Row:
    if creds is None or creds.scheme.lower() != "bearer":
        raise _unauthorized()
    return _user_from_token(creds.credentials, "access", conn)


def media_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    conn: sqlite3.Connection = Depends(db_dep),
) -> sqlite3.Row:
    """For GET file endpoints only: <video>/<audio> tags can't send headers, so the HttpOnly SameSite=Strict
    media cookie is also accepted. Read-only endpoints, so a cookie here carries no CSRF risk."""
    if creds is not None and creds.scheme.lower() == "bearer":
        return _user_from_token(creds.credentials, "access", conn)
    cookie = request.cookies.get(MEDIA_COOKIE)
    if not cookie:
        raise _unauthorized()
    return _user_from_token(cookie, "media", conn)


def set_media_cookie(response: Response, user_id: int) -> None:
    s = get_settings()
    response.set_cookie(MEDIA_COOKIE, create_token(user_id, "media"), max_age=s.jwt_minutes * 60, httponly=True,
                        samesite="strict", secure=s.app_env != "dev", path="/")


def clear_media_cookie(response: Response) -> None:
    response.delete_cookie(MEDIA_COOKIE, path="/")
