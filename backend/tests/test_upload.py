"""POST /jobs upload validation, credits check, GET /jobs, ownership."""
import os

from app import config


def _upload(client, headers, path, name=None):
    with open(path, "rb") as f:
        return client.post("/jobs", headers=headers, files={"file": (name or path.name, f, "video/mp4")})


def _dir_files(env_key):
    d = os.environ[env_key]
    return os.listdir(d) if os.path.isdir(d) else []


def test_valid_upload_creates_queued_transcribe_job(client, signup, make_video):
    h = signup()
    r = _upload(client, h, make_video(3), "My Talk.mp4")
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["status"] == "queued" and job["kind"] == "transcribe" and job["mode"] == "clip"
    assert job["source_name"] == "My Talk.mp4" and job["credits"] == 1 and 2.5 < job["duration"] < 3.5
    assert _dir_files("RAW_DIR") == [f"job_{job['id']}.mp4"]  # stored under a server-chosen name
    assert not [f for f in _dir_files("TMP_DIR") if f.startswith("upload_")]  # temp part cleaned
    me = client.get("/me", headers=h).json()
    assert me["credits"] == 30 and me["credits_available"] == 29  # reserved, not charged yet


def test_fake_mp4_rejected_and_nothing_kept(client, signup, fake_mp4, db):
    r = _upload(client, signup(), fake_mp4)
    assert r.status_code == 400 and "readable" in r.json()["detail"]
    assert db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    assert _dir_files("RAW_DIR") == [] and not [f for f in _dir_files("TMP_DIR") if f.startswith("upload_")]


def test_unsupported_extension_rejected(client, signup, make_video):
    r = _upload(client, signup(), make_video(2), "clip.exe")
    assert r.status_code == 400 and "Unsupported" in r.json()["detail"]


def test_video_without_audio_rejected(client, signup, make_video):
    r = _upload(client, signup(), make_video(2, audio=False))
    assert r.status_code == 400 and "no audio" in r.json()["detail"]


def test_too_long_rejected(client, signup, make_video, monkeypatch):
    monkeypatch.setenv("MAX_VIDEO_MINUTES", "1")
    config.get_settings.cache_clear()
    r = _upload(client, signup(), make_video(61))
    assert r.status_code == 400 and "longer than 1 minutes" in r.json()["detail"]


def test_too_large_rejected(client, signup, tmp_path, monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    config.get_settings.cache_clear()
    big = tmp_path / "big.mp4"
    big.write_bytes(os.urandom(3 * 1024 * 1024))
    assert _upload(client, signup(), big).status_code == 413


def test_insufficient_credits_rejected(client, signup, make_video, db, monkeypatch):
    monkeypatch.setenv("CLIP_CREDITS_PER_MINUTE", "31")  # a 3 s video now costs 31 > 30
    config.get_settings.cache_clear()
    r = _upload(client, signup(), make_video(3))
    assert r.status_code == 402 and "needs 31" in r.json()["detail"]
    assert db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0


def test_reserved_credits_block_parallel_overspend(client, signup, make_video, monkeypatch):
    monkeypatch.setenv("CLIP_CREDITS_PER_MINUTE", "20")
    monkeypatch.setenv("MAX_ACTIVE_JOBS", "5")  # isolate the credit check from the one-active-job limit
    config.get_settings.cache_clear()
    h = signup()
    v = make_video(2)
    assert _upload(client, h, v).status_code == 201  # reserves 20 of 30
    assert _upload(client, h, v).status_code == 402  # only 10 available


def test_wrong_owner_gets_404(client, signup, make_video):
    alice, bob = signup(), signup()
    jid = _upload(client, alice, make_video(2)).json()["id"]
    assert client.get(f"/jobs/{jid}", headers=alice).status_code == 200
    for path in (f"/jobs/{jid}", f"/jobs/{jid}/transcript", f"/jobs/{jid}/transcript.srt"):
        r = client.get(path, headers=bob)
        assert r.status_code == 404 and r.json()["detail"] == "Job not found"
    assert client.get("/jobs/999999", headers=alice).json()["detail"] == "Job not found"  # same as missing


def test_list_shows_only_own_jobs_newest_first(client, signup, make_video, monkeypatch):
    monkeypatch.setenv("MAX_ACTIVE_JOBS", "5")  # two queued uploads for one user
    config.get_settings.cache_clear()
    alice, bob = signup(), signup()
    v = make_video(2)
    a1 = _upload(client, alice, v).json()["id"]
    a2 = _upload(client, alice, v).json()["id"]
    _upload(client, bob, v)
    assert [j["id"] for j in client.get("/jobs", headers=alice).json()] == [a2, a1]


def test_job_api_never_leaks_server_paths(client, signup, make_video):
    h = signup()
    job = _upload(client, h, make_video(2)).json()
    text = client.get(f"/jobs/{job['id']}", headers=h).text + client.get("/jobs", headers=h).text
    assert "source_path" not in text and os.environ["RAW_DIR"].replace("\\", "\\\\") not in text


def test_upload_requires_auth(client, make_video):
    with open(make_video(2), "rb") as f:
        assert client.post("/jobs", files={"file": ("v.mp4", f, "video/mp4")}).status_code == 401


def test_still_picture_upload_is_flagged(client, signup, make_video, monkeypatch, tmp_path):
    """A voice note saved as MP4 (1 fps black picture) is accepted but flagged, so the page can explain
    that the clips will be captions on a still picture."""
    import subprocess

    monkeypatch.setenv("MAX_ACTIVE_JOBS", "5")
    config.get_settings.cache_clear()
    h = signup()
    still = tmp_path / "voice_note.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=320x240:r=1:d=4",
                    "-f", "lavfi", "-i", "sine=d=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", str(still)], check=True)
    j = _upload(client, h, still).json()
    assert j["still_video"] is True and (j["width"], j["height"]) == (320, 240)
    normal = _upload(client, h, make_video(2)).json()
    assert normal["still_video"] is False
