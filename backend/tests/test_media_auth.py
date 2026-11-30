"""Media cookie: lets <video>/<audio> load the user's own files; can't be used for anything else."""
import worker
from app.security import MEDIA_COOKIE, create_token


def _signup_raw(client, invite, email):
    return client.post("/auth/signup", json={"email": email, "password": "correct-horse-1",
                                             "invite_code": invite(), "age_confirmed": True})


def test_login_sets_httponly_strict_media_cookie(client, invite):
    r = _signup_raw(client, invite, "a@test.local")
    sc = r.headers["set-cookie"]
    assert sc.startswith(f"{MEDIA_COOKIE}=") and "HttpOnly" in sc and "SameSite=strict" in sc and "Path=/" in sc
    assert "Secure" not in sc  # dev: http://localhost; Secure is added when APP_ENV != dev
    client.cookies.clear()
    r = client.post("/auth/login", json={"email": "a@test.local", "password": "correct-horse-1"})
    assert r.status_code == 200 and MEDIA_COOKIE in r.cookies


def test_secure_flag_outside_dev(client, invite, monkeypatch):
    from app import config

    monkeypatch.setenv("APP_ENV", "prod")
    config.get_settings.cache_clear()
    assert "Secure" in _signup_raw(client, invite, "b@test.local").headers["set-cookie"]


def test_cookie_alone_cannot_call_the_api(client, invite):
    _signup_raw(client, invite, "c@test.local")
    assert MEDIA_COOKIE in client.cookies
    assert client.get("/me").status_code == 401        # API needs the Bearer token
    assert client.get("/jobs").status_code == 401
    assert client.post("/create/script", json={"topic": "x tips"}).status_code == 401


def test_media_token_rejected_as_bearer(client, invite):
    _signup_raw(client, invite, "d@test.local")
    client.cookies.clear()
    media = create_token(1, "media")
    assert client.get("/me", headers={"Authorization": f"Bearer {media}"}).status_code == 401


def test_cookie_loads_own_clip_but_not_others(client, signup, transcribed_job, db):
    h = signup("owner@test.local")
    owner_cookie = client.cookies.get(MEDIA_COOKIE)
    jid = transcribed_job(h, seconds=20)
    rid = client.post(f"/jobs/{jid}/render", headers=h, json={"clips": [{"start": 0, "end": 4}]}).json()["id"]
    worker.run_once(db)
    client.cookies.clear()
    client.cookies.set(MEDIA_COOKIE, owner_cookie)
    assert client.get(f"/jobs/{rid}/clips/1?download=false").status_code == 200   # <video src> works
    assert client.get(f"/jobs/{jid}/source").status_code == 200
    signup("intruder@test.local")  # replaces the cookie with another user's
    assert client.get(f"/jobs/{rid}/clips/1").status_code == 404
    assert client.get(f"/jobs/{jid}/source").status_code == 404


def test_logout_clears_cookie(client, invite):
    _signup_raw(client, invite, "e@test.local")
    r = client.post("/auth/logout")
    assert r.status_code == 204 and f'{MEDIA_COOKIE}=""' in r.headers["set-cookie"]


def test_source_endpoint_only_for_transcribe_jobs(client, signup, transcribed_job, db):
    h = signup()
    jid = transcribed_job(h, seconds=20)
    r = client.get(f"/jobs/{jid}/source", headers={**h, "Range": "bytes=0-9"})
    assert r.status_code == 206 and len(r.content) == 10
    rid = client.post(f"/jobs/{jid}/render", headers=h, json={"clips": [{"start": 0, "end": 4}]}).json()["id"]
    assert client.get(f"/jobs/{rid}/source", headers=h).status_code == 404


def test_public_config_has_pricing_and_no_secrets(client, monkeypatch):
    from app import config

    monkeypatch.setenv("ADMIN_EMAIL", "admin@test.local")
    config.get_settings.cache_clear()
    c = client.get("/config/public").json()
    assert c["signup_credits"] == 30 and c["create_credits_per_short"] == 5
    assert [p["price_inr"] for p in c["packs"]] == [199, 499]
    assert c["invite_request_url"].startswith("mailto:admin@test.local")
    body = str(c).lower()
    assert "secret" not in body and "key" not in body
