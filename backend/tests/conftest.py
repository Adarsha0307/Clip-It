"""Shared test setup. Every test is isolated: own SQLite DB, own storage dirs, env restored after."""
import os
import tempfile
from functools import lru_cache

import pytest

from app import config


@pytest.fixture(autouse=True)
def temp_env(tmp_path, monkeypatch):
    """Every test gets its own DB and storage dirs; never touches real data."""
    saved_env, saved_tempdir = dict(os.environ), tempfile.tempdir  # apply_runtime_dirs mutates both
    # Start from code defaults: ignore backend/.env and any settings vars set in the shell.
    monkeypatch.setitem(config.Settings.model_config, "env_file", None)
    for field in config.Settings.model_fields:
        monkeypatch.delenv(field.upper(), raising=False)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("RAW_DIR", str(tmp_path / "raw"))
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setenv("TMP_DIR", str(tmp_path / "tmp"))
    monkeypatch.setenv("JWT_SECRET", "test-only-secret-" + "x" * 32)  # never the real .env secret
    config.get_settings.cache_clear()
    from app import throttle  # in-memory failure counters are process-wide: start every test clean

    for t in (throttle.login_by_email, throttle.login_by_ip, throttle.signup_by_ip, throttle.open_signup_by_ip):
        t.clear()
    yield
    os.environ.clear()
    os.environ.update(saved_env)
    tempfile.tempdir = saved_tempdir
    config.get_settings.cache_clear()


@pytest.fixture
def db():
    """Fresh schema in the per-test DB; yields an open connection."""
    from app.db import connect, init_db

    init_db()
    conn = connect()
    yield conn
    conn.close()


@pytest.fixture
def make_user(db):
    """make_user(email=...) -> user id. Inserts a minimal valid user row."""
    counter = iter(range(1, 10_000))

    def _make(email: str | None = None) -> int:
        email = email or f"user{next(counter)}@test.local"
        return db.execute(
            "INSERT INTO users(email,password_hash,age_confirmed) VALUES(?,?,1)", (email, "hash")
        ).lastrowid

    return _make


# ---- API fixtures ----

@pytest.fixture
def client(db):
    """TestClient with lifespan (creates dirs, schema) against the per-test DB."""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def invite(db):
    """invite() -> a fresh unused invite code."""
    counter = iter(range(1, 10_000))

    def _make() -> str:
        code = f"invite-{next(counter)}"
        db.execute("INSERT INTO invite_codes(code) VALUES(?)", (code,))
        return code

    return _make


@pytest.fixture
def signup(client, invite):
    """signup(email=None) -> auth headers for a brand-new user (30 signup credits)."""
    counter = iter(range(1, 10_000))

    def _signup(email: str | None = None, password: str = "correct-horse-1") -> dict:
        email = email or f"member{next(counter)}@test.local"
        r = client.post("/auth/signup", json={"email": email, "password": password,
                                              "invite_code": invite(), "age_confirmed": True})
        assert r.status_code == 201, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    return _signup


# ---- media fixtures (generated on the fly; no media is committed) ----

@pytest.fixture
def make_video(tmp_path):
    """make_video(seconds=3, audio=True, name='v.mp4') -> Path of a tiny real video."""
    import subprocess

    def _make(seconds: float = 3, audio: bool = True, name: str = "v.mp4"):
        out = tmp_path / "media" / name
        out.parent.mkdir(exist_ok=True)
        args = ["ffmpeg", "-nostdin", "-y", "-v", "error",
                "-f", "lavfi", "-i", f"color=c=black:s=160x90:r=5:d={seconds}"]
        if audio:
            args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:a", "aac"]
        args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-shortest", str(out)]
        subprocess.run(args, check=True, capture_output=True)
        return out

    return _make


@pytest.fixture
def fake_mp4(tmp_path):
    p = tmp_path / "media" / "fake.mp4"
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(os.urandom(64 * 1024))
    return p


FIXTURE_VIDEO = r"D:\clips\raw\test-5min.mp4"


@pytest.fixture
def fixture_video():
    from pathlib import Path

    p = Path(FIXTURE_VIDEO)
    if not p.is_file():
        pytest.skip(f"fixture video missing: {FIXTURE_VIDEO}")
    return p


# ---- markers: tests needing real hardware/services skip (with a reason) when unavailable ----

@lru_cache
def _gpu_reason() -> str | None:
    from app.health import whisper_device

    w = whisper_device()
    return None if w["device"] == "cuda" else f"no usable CUDA ({w['reason']})"


@lru_cache
def _ollama_reason() -> str | None:
    from app.health import ollama_status

    s = ollama_status()
    if not s["reachable"]:
        return "Ollama not reachable"
    return None if s["model_available"] else f"Ollama model {s['model']} not pulled"


def pytest_runtest_setup(item):
    for marker, check in (("gpu", _gpu_reason), ("ollama", _ollama_reason)):
        if item.get_closest_marker(marker) and (reason := check()):
            pytest.skip(reason)


# ---- CLIP-mode fixtures (suggest / transcript edit / render tests) ----

def synth_transcript(seconds: float, wps: float = 2.5, seg_seconds: float = 6.0, gap: float = 0.4,
                     word: str = "word") -> dict:
    """Deterministic transcript: segments of ~seg_seconds speech separated by `gap` s pauses."""
    segs, t, i = [], 0.0, 0
    step = 1.0 / wps
    while t + step <= seconds:
        words, seg_start = [], t
        while t + step <= seconds and t - seg_start < seg_seconds - 1e-9:
            words.append({"w": f"{word}{i}", "start": round(t, 3), "end": round(t + step * 0.9, 3), "p": 0.9})
            t += step
            i += 1
        segs.append({"id": len(segs), "start": words[0]["start"], "end": words[-1]["end"],
                     "text": " ".join(w["w"] for w in words), "words": words})
        t += gap
    return {"language": "hi", "duration": seconds, "segments": segs}


@pytest.fixture
def transcribed_job(client, db, make_video):
    """transcribed_job(headers, seconds=70, transcript=None) -> job id of a finished transcribe job
    (real tiny source video + transcript.json on disk), owned by the user of `headers`."""
    import json

    from app.jobs import job_dir

    def _make(headers: dict, seconds: float = 70, transcript: dict | None = None) -> int:
        uid = client.get("/me", headers=headers).json()["id"]
        src = make_video(seconds=seconds, name=f"src_{uid}_{seconds}.mp4")
        t = transcript or synth_transcript(seconds)
        params = {"source_name": "talk.mp4", "source_path": str(src), "duration": seconds, "credits": 2}
        jid = db.execute("INSERT INTO jobs(user_id,mode,kind,status,progress,params) VALUES(?,?,?,?,?,?)",
                         (uid, "clip", "transcribe", "done", 100, json.dumps(params))).lastrowid
        d = job_dir(jid)
        d.mkdir(parents=True, exist_ok=True)
        (d / "transcript.json").write_text(json.dumps(t, ensure_ascii=False), encoding="utf-8")
        return jid

    return _make


@pytest.fixture
def ollama_down(monkeypatch):
    """Make every LLM call fail as if Ollama were not running. Returns a call counter list."""
    import httpx

    from app import llm

    calls = []

    def _fail(payload, timeout):
        calls.append(payload)
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(llm, "_post", _fail)
    return calls


@pytest.fixture
def fake_llm(monkeypatch):
    """fake_llm(*replies) -> list of payloads sent. Each reply is a str (raw content) or a dict (JSON-encoded)."""
    import json

    from app import llm

    def _install(*replies):
        sent, queue = [], list(replies)

        def _post(payload, timeout):
            sent.append(payload)
            r = queue.pop(0) if queue else "{}"
            return {"message": {"content": r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)}}

        monkeypatch.setattr(llm, "_post", _post)
        return sent

    return _install
