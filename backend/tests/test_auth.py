"""Signup (invite + 18+), login, JWT, /me."""
from datetime import datetime, timedelta, timezone

import jwt


def _signup_body(code, email="new@test.local", age=True, password="correct-horse-1"):
    return {"email": email, "password": password, "invite_code": code, "age_confirmed": age}


def test_signup_gives_signup_credits(client, invite):
    r = client.post("/auth/signup", json=_signup_body(invite()))
    assert r.status_code == 201
    me = client.get("/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()
    assert me["email"] == "new@test.local" and me["credits"] == 30 and me["credits_available"] == 30
    assert me["is_admin"] is False


def test_signup_requires_age_confirmation(client, invite):
    assert client.post("/auth/signup", json=_signup_body(invite(), age=False)).status_code == 400
    body = _signup_body(invite())
    del body["age_confirmed"]
    assert client.post("/auth/signup", json=body).status_code == 422


def test_invite_code_is_single_use(client, invite):
    code = invite()
    assert client.post("/auth/signup", json=_signup_body(code, "a@test.local")).status_code == 201
    r = client.post("/auth/signup", json=_signup_body(code, "b@test.local"))
    assert r.status_code == 400 and "invite" in r.json()["detail"].lower()


def test_invalid_invite_rejected_and_nothing_created(client, db):
    assert client.post("/auth/signup", json=_signup_body("nope-nope")).status_code == 400
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def test_duplicate_email_rejected_and_invite_not_consumed(client, invite, db):
    assert client.post("/auth/signup", json=_signup_body(invite(), "dup@test.local")).status_code == 201
    code = invite()
    assert client.post("/auth/signup", json=_signup_body(code, "DUP@test.local")).status_code == 409
    assert db.execute("SELECT used_by FROM invite_codes WHERE code=?", (code,)).fetchone()[0] is None


def test_weak_password_and_bad_email_rejected(client, invite):
    assert client.post("/auth/signup", json=_signup_body(invite(), password="short")).status_code == 422
    assert client.post("/auth/signup", json=_signup_body(invite(), email="not-an-email")).status_code == 422


def test_password_is_bcrypt_hashed(client, invite, db):
    client.post("/auth/signup", json=_signup_body(invite()))
    h = db.execute("SELECT password_hash FROM users").fetchone()[0]
    assert h.startswith("$2") and "correct-horse-1" not in h


def test_login_and_wrong_password(client, signup):
    signup("login@test.local")
    ok = client.post("/auth/login", json={"email": "Login@Test.local", "password": "correct-horse-1"})
    assert ok.status_code == 200 and ok.json()["access_token"]
    bad = client.post("/auth/login", json={"email": "login@test.local", "password": "wrong-password"})
    unknown = client.post("/auth/login", json={"email": "ghost@test.local", "password": "wrong-password"})
    assert bad.status_code == unknown.status_code == 401
    assert bad.json() == unknown.json()  # no account enumeration


def test_me_requires_valid_token(client, signup):
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
    headers = signup()
    token = headers["Authorization"].split()[1]
    tampered = token[:-2] + ("aa" if token[-2:] != "aa" else "bb")
    assert client.get("/me", headers={"Authorization": f"Bearer {tampered}"}).status_code == 401


def test_expired_token_rejected(client, signup):
    from app.config import get_settings

    signup()
    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    token = jwt.encode({"sub": "1", "iat": past - timedelta(hours=1), "exp": past},
                       get_settings().jwt_secret.get_secret_value(), algorithm="HS256")
    assert client.get("/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_admin_flag_from_admin_email(client, invite, monkeypatch):
    from app import config

    monkeypatch.setenv("ADMIN_EMAIL", "Boss@Test.local")
    config.get_settings.cache_clear()
    r = client.post("/auth/signup", json=_signup_body(invite(), "boss@test.local"))
    me = client.get("/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()
    assert me["is_admin"] is True


# --- invite code is optional (INVITE_REQUIRED=false by default) ---

def test_signup_without_invite_code_works(client, db):
    body = _signup_body("")
    del body["invite_code"]  # field may be left out entirely
    r = client.post("/auth/signup", json=body)
    assert r.status_code == 201
    me = client.get("/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()
    assert me["credits"] == 30
    assert client.post("/auth/signup", json=_signup_body("   ", "blank@test.local")).status_code == 201


def test_typed_invite_code_must_still_be_valid(client, invite, db):
    assert client.post("/auth/signup", json=_signup_body("typo-code")).status_code == 400
    code = invite()
    assert client.post("/auth/signup", json=_signup_body(code)).status_code == 201
    assert db.execute("SELECT used_by FROM invite_codes WHERE code=?", (code,)).fetchone()[0] is not None


def test_invite_required_setting_restores_invite_only(client, invite, monkeypatch):
    from app import config
    monkeypatch.setenv("INVITE_REQUIRED", "true")
    config.get_settings.cache_clear()
    r = client.post("/auth/signup", json=_signup_body(""))
    assert r.status_code == 400 and "required" in r.json()["detail"]
    assert client.post("/auth/signup", json=_signup_body(invite(), "ok@test.local")).status_code == 201
    assert client.get("/config/public").json()["invite_required"] is True


def test_codeless_signups_are_limited_per_visitor(client, invite):
    for i in range(3):
        assert client.post("/auth/signup", json=_signup_body("", f"u{i}@test.local")).status_code == 201
    r = client.post("/auth/signup", json=_signup_body("", "u9@test.local"))
    assert r.status_code == 429
    # a real invite code still works for the same visitor
    assert client.post("/auth/signup", json=_signup_body(invite(), "inv@test.local")).status_code == 201
