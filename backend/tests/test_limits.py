"""Per-user limits: 1 active job, 3 video uploads per rolling 24 h."""
import json
import os

import worker


def _upload(client, h, path):
    with open(path, "rb") as f:
        return client.post("/jobs", headers=h, files={"file": ("v.mp4", f, "video/mp4")})


def _finish_all(db):
    db.execute("UPDATE jobs SET status='done' WHERE status IN ('queued','running')")


def test_second_job_blocked_while_one_is_active(client, signup, make_video, db):
    h = signup()
    v = make_video(2)
    assert _upload(client, h, v).status_code == 201
    r = _upload(client, h, v)
    assert r.status_code == 409 and "already have a job in progress" in r.json()["detail"]
    _finish_all(db)
    assert _upload(client, h, v).status_code == 201


def test_blocked_upload_is_rejected_before_storing_anything(client, signup, make_video, db):
    h = signup()
    v = make_video(2)
    _upload(client, h, v)
    before = db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    assert _upload(client, h, v).status_code == 409
    assert db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == before
    tmp = os.environ["TMP_DIR"]
    assert not [f for f in os.listdir(tmp) if f.startswith("upload_")]
    assert len(os.listdir(os.environ["RAW_DIR"])) == 1


def test_limits_are_per_user(client, signup, make_video):
    v = make_video(2)
    a, b = signup(), signup()
    assert _upload(client, a, v).status_code == 201
    assert _upload(client, b, v).status_code == 201


def test_fourth_upload_in_24h_rejected_with_retry_after(client, signup, make_video, db):
    h = signup()
    v = make_video(2)
    for _ in range(3):
        assert _upload(client, h, v).status_code == 201
        _finish_all(db)
    r = _upload(client, h, v)
    assert r.status_code == 429 and "3 video uploads per 24 hours" in r.json()["detail"]
    assert 0 < int(r.headers["retry-after"]) <= 24 * 3600


def test_uploads_older_than_24h_do_not_count(client, signup, make_video, db):
    h = signup()
    uid = client.get("/me", headers=h).json()["id"]
    for _ in range(3):
        db.execute("INSERT INTO jobs(user_id,mode,kind,status,params,created_at) VALUES(?,'clip','transcribe','done','{}',"
                   "strftime('%Y-%m-%dT%H:%M:%fZ','now','-25 hours'))", (uid,))
    assert _upload(client, h, make_video(2)).status_code == 201


def test_daily_limit_is_configurable(client, signup, make_video, db, monkeypatch):
    from app import config

    monkeypatch.setenv("MAX_UPLOADS_PER_DAY", "1")
    config.get_settings.cache_clear()
    h = signup()
    assert _upload(client, h, make_video(2)).status_code == 201
    _finish_all(db)
    assert _upload(client, h, make_video(2)).status_code == 429


def test_render_blocked_while_another_job_is_active(client, signup, transcribed_job, db):
    h = signup()
    jid = transcribed_job(h, seconds=20)
    uid = client.get("/me", headers=h).json()["id"]
    db.execute("INSERT INTO jobs(user_id,mode,kind,params) VALUES(?,'clip','transcribe',?)", (uid, json.dumps({"credits": 1})))
    r = client.post(f"/jobs/{jid}/render", headers=h, json={"clips": [{"start": 0, "end": 4}]})
    assert r.status_code == 409


def test_one_render_at_a_time_then_next_allowed(client, signup, transcribed_job, db):
    h = signup()
    jid = transcribed_job(h, seconds=20)
    body = {"clips": [{"start": 0, "end": 4}]}
    assert client.post(f"/jobs/{jid}/render", headers=h, json=body).status_code == 201
    assert client.post(f"/jobs/{jid}/render", headers=h, json=body).status_code == 409
    worker.run_once(db)  # the render finishes
    assert client.post(f"/jobs/{jid}/render", headers=h, json=body).status_code == 201


def test_create_voice_and_render_respect_the_active_job_limit(client, signup, fake_llm, db, monkeypatch):
    from app import tts

    h = signup()
    fake_llm({"hook": "Kya aap bhi yeh galti karte ho?",
              "lines": ["yeh ek simple line hai jo script ko lamba banati hai"] * 7, "cta": "Follow karo aur share karo doston"})
    pid = client.post("/create/script", headers=h, json={"topic": "tips", "length_seconds": 45}).json()["project"]["id"]
    monkeypatch.setattr(tts, "available", lambda: (True, "ok"))
    uid = client.get("/me", headers=h).json()["id"]
    db.execute("INSERT INTO jobs(user_id,mode,kind,params) VALUES(?,'clip','transcribe','{}')", (uid,))
    r = client.post(f"/create/{pid}/tts", headers=h, json={})
    assert r.status_code == 409 and "in progress" in r.json()["detail"]
