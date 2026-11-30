"""Admin API: ADMIN_EMAIL only (everyone else 404), invites, ledger-only credit grants, users/jobs/stats."""
import pytest

from app import config

ADMIN = "boss@test.local"


@pytest.fixture
def admin(client, signup, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAIL", ADMIN)
    config.get_settings.cache_clear()
    return signup(ADMIN)


ENDPOINTS = [("get", "/admin/stats", None), ("get", "/admin/users", None), ("get", "/admin/users/1", None),
             ("get", "/admin/jobs", None), ("get", "/admin/invites", None),
             ("post", "/admin/invites", {"count": 1}), ("delete", "/admin/invites/abc", None),
             ("post", "/admin/credits", {"user_id": 1, "delta": 5, "note": "thanks"})]


@pytest.mark.parametrize("method,path,body", ENDPOINTS)
def test_non_admin_gets_404_everywhere(client, signup, admin, method, path, body):
    h = signup("normal@test.local")
    kw = {"json": body} if body else {}
    assert getattr(client, method)(path, headers=h, **kw).status_code == 404


@pytest.mark.parametrize("method,path,body", ENDPOINTS)
def test_anonymous_gets_401(client, method, path, body):
    client.cookies.clear()
    kw = {"json": body} if body else {}
    assert getattr(client, method)(path, **kw).status_code == 401


def test_no_admin_when_admin_email_empty(client, signup):
    h = signup("boss@test.local")  # ADMIN_EMAIL is empty in tests by default
    assert client.get("/me", headers=h).json()["is_admin"] is False
    assert client.get("/admin/stats", headers=h).status_code == 404


def test_admin_flag_follows_admin_email_live(client, signup, monkeypatch):
    """Changing ADMIN_EMAIL in .env takes effect without editing the DB (signup-time flag is not trusted)."""
    h = signup("later@test.local")
    assert client.get("/me", headers=h).json()["is_admin"] is False
    monkeypatch.setenv("ADMIN_EMAIL", "LATER@test.local")  # case-insensitive
    config.get_settings.cache_clear()
    assert client.get("/me", headers=h).json()["is_admin"] is True
    assert client.get("/admin/stats", headers=h).status_code == 200
    monkeypatch.setenv("ADMIN_EMAIL", "someone-else@test.local")
    config.get_settings.cache_clear()
    assert client.get("/admin/stats", headers=h).status_code == 404


def test_create_list_use_and_revoke_invites(client, admin, invite):
    r = client.post("/admin/invites", headers=admin, json={"count": 3})
    assert r.status_code == 201
    codes = r.json()["codes"]
    assert len(codes) == 3 and len(set(codes)) == 3 and all(len(c) >= 12 for c in codes)

    # a created code works for signup exactly once
    s = client.post("/auth/signup", json={"email": "new@test.local", "password": "correct-horse-1",
                                          "invite_code": codes[0], "age_confirmed": True})
    assert s.status_code == 201
    listed = {i["code"]: i for i in client.get("/admin/invites", headers=admin).json()}
    assert listed[codes[0]]["used_by_email"] == "new@test.local"
    assert listed[codes[1]]["used_by_email"] is None and listed[codes[1]]["created_by_email"] == ADMIN

    assert client.delete(f"/admin/invites/{codes[1]}", headers=admin).status_code == 204
    assert codes[1] not in {i["code"] for i in client.get("/admin/invites", headers=admin).json()}
    assert client.delete(f"/admin/invites/{codes[0]}", headers=admin).status_code == 409  # used: keep the record
    assert client.delete("/admin/invites/nope", headers=admin).status_code == 404
    assert client.post("/admin/invites", headers=admin, json={"count": 51}).status_code == 422
    assert client.post("/admin/invites", headers=admin, json={"count": 0}).status_code == 422


def test_grant_credits_is_a_ledger_row(client, admin, signup, db):
    h = signup("member@test.local")
    uid = client.get("/me", headers=h).json()["id"]
    r = client.post("/admin/credits", headers=admin, json={"user_id": uid, "delta": 70, "note": "beta tester bonus"})
    assert r.status_code == 201 and r.json()["credits"] == 100
    assert client.get("/me", headers=h).json()["credits"] == 100
    row = db.execute("SELECT delta, reason, note FROM credit_ledger WHERE user_id=? ORDER BY id DESC", (uid,)).fetchone()
    assert (row["delta"], row["reason"]) == (70, "admin_grant") and ADMIN in row["note"] and "beta tester" in row["note"]
    detail = client.get(f"/admin/users/{uid}", headers=admin).json()
    assert [e["reason"] for e in detail["ledger"]] == ["admin_grant", "signup"]


def test_remove_credits_cannot_go_below_available(client, admin, signup, transcribed_job, db):
    h = signup("member@test.local")
    uid = client.get("/me", headers=h).json()["id"]
    # a queued render-free upload reserves credits: simulate with a queued job reserving 25
    db.execute("INSERT INTO jobs(user_id,mode,kind,params) VALUES(?,'clip','transcribe','{\"credits\": 25}')", (uid,))
    r = client.post("/admin/credits", headers=admin, json={"user_id": uid, "delta": -10, "note": "too much"})
    assert r.status_code == 409 and "only 5 available" in r.json()["detail"]
    r = client.post("/admin/credits", headers=admin, json={"user_id": uid, "delta": -5, "note": "correction"})
    assert r.status_code == 201 and r.json()["credits"] == 25 and r.json()["credits_available"] == 0


@pytest.mark.parametrize("body", [{"user_id": 1, "delta": 0, "note": "zero"}, {"user_id": 1, "delta": 10_001, "note": "huge"},
                                  {"user_id": 1, "delta": 5, "note": "  "}, {"user_id": 1, "delta": 5}])
def test_grant_validation(client, admin, body):
    assert client.post("/admin/credits", headers=admin, json=body).status_code == 422


def test_grant_unknown_user_404(client, admin):
    assert client.post("/admin/credits", headers=admin, json={"user_id": 999, "delta": 5, "note": "x y z"}).status_code == 404


def test_users_jobs_and_stats(client, admin, signup, transcribed_job):
    h = signup("creator@test.local")
    jid = transcribed_job(h, seconds=20)
    users = client.get("/admin/users", headers=admin).json()
    creator = next(u for u in users if u["email"] == "creator@test.local")
    assert creator["jobs"] == 1 and creator["credits"] == 30 and creator["is_admin"] is False
    assert next(u for u in users if u["email"] == ADMIN)["is_admin"] is True
    assert [u["email"] for u in client.get("/admin/users?q=creator", headers=admin).json()] == ["creator@test.local"]

    jobs = client.get("/admin/jobs", headers=admin).json()
    assert jobs[0]["id"] == jid and jobs[0]["email"] == "creator@test.local" and jobs[0]["status"] == "done"
    assert "source_path" not in str(jobs) and "D:" not in str(jobs)  # never server paths
    assert client.get("/admin/jobs?status=failed", headers=admin).json() == []
    assert len(client.get(f"/admin/jobs?user_id={creator['id']}", headers=admin).json()) == 1
    assert client.get("/admin/jobs?status=bogus", headers=admin).status_code == 422

    st = client.get("/admin/stats", headers=admin).json()
    assert st["users"] == 2 and st["jobs_by_status"] == {"done": 1}
    assert st["credits"]["granted_signup"] == 60 and st["credits"]["outstanding"] == 60
