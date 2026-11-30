"""Worker 'transcribe' job: WAV extraction, transcript files, progress, credits on success only."""
import json
import os
import subprocess
from pathlib import Path

import pytest

import worker
from app import credits, transcribe

FAKE = {
    "language": "hi", "duration": 3.0, "model": "fake", "device": "cpu", "compute_type": "int8",
    "transcribe_seconds": 0.01,
    "segments": [{"id": 0, "start": 0.0, "end": 1.2, "text": "नमस्ते दोस्तों",
                  "words": [{"w": "नमस्ते", "start": 0.0, "end": 0.6, "p": 0.9},
                            {"w": "दोस्तों", "start": 0.6, "end": 1.2, "p": 0.9}]}],
}


def _upload(client, headers, path):
    with open(path, "rb") as f:
        r = client.post("/jobs", headers=headers, files={"file": (path.name, f, "video/mp4")})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _fake_transcribe(result):
    def fake(wav, on_progress=None):
        assert Path(wav).is_file() and Path(wav).stat().st_size > 1000  # real 16 kHz WAV was extracted
        if on_progress:
            on_progress(0.5)
            on_progress(1.0)
        return result
    return fake


def test_transcribe_job_writes_files_and_charges_once(client, signup, make_video, db, monkeypatch):
    monkeypatch.setattr(transcribe, "transcribe", _fake_transcribe(FAKE))
    h = signup()
    jid = _upload(client, h, make_video(3))
    assert worker.run_once(db) is True

    job = client.get(f"/jobs/{jid}", headers=h).json()
    assert job["status"] == "done" and job["progress"] == 100 and job["error"] is None
    assert job["result"]["word_count"] == 2 and job["result"]["segment_count"] == 1

    d = Path(os.environ["WORK_DIR"]) / f"job_{jid}"
    assert not (d / "audio.wav").exists()  # temp WAV removed
    t = client.get(f"/jobs/{jid}/transcript", headers=h).json()
    assert t["segments"][0]["words"][1] == {"w": "दोस्तों", "start": 0.6, "end": 1.2, "p": 0.9}
    srt = client.get(f"/jobs/{jid}/transcript.srt", headers=h).text
    assert "00:00:00,000 --> 00:00:01,200" in srt and "नमस्ते दोस्तों" in srt

    me = client.get("/me", headers=h).json()
    assert me["credits"] == 29 and me["credits_available"] == 29
    uid = db.execute("SELECT user_id FROM jobs WHERE id=?", (jid,)).fetchone()[0]
    assert credits.charge_job(db, uid, jid, 1) is False  # a re-run cannot charge twice


def test_no_speech_fails_without_charge(client, signup, make_video, db, monkeypatch):
    monkeypatch.setattr(transcribe, "transcribe", _fake_transcribe({**FAKE, "segments": []}))
    h = signup()
    jid = _upload(client, h, make_video(3))
    worker.run_once(db)
    job = client.get(f"/jobs/{jid}", headers=h).json()
    assert job["status"] == "failed" and job["error"] == "No speech detected in this video"
    me = client.get("/me", headers=h).json()
    assert me["credits"] == 30 and me["credits_available"] == 30  # reservation released too


def test_missing_source_fails_readably(client, signup, make_video, db):
    h = signup()
    jid = _upload(client, h, make_video(2))
    for f in Path(os.environ["RAW_DIR"]).iterdir():
        f.unlink()
    worker.run_once(db)
    job = client.get(f"/jobs/{jid}", headers=h).json()
    assert job["status"] == "failed" and "missing" in job["error"]


def test_model_loads_from_local_cache_first(monkeypatch):
    """Bug: every model load hit Hugging Face first; on a flaky network the load took minutes."""
    import faster_whisper

    calls = []

    class FakeModel:
        def __init__(self, name, device, compute_type, local_files_only=False):
            calls.append(local_files_only)
            if local_files_only and name == "uncached":
                raise RuntimeError("Cannot find an appropriate cached snapshot folder")

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeModel)
    transcribe._load("cached", "cpu", "int8")
    assert calls == [True]  # no network round-trip when cached
    calls.clear()
    transcribe._load("uncached", "cpu", "int8")
    assert calls == [True, False]  # download only when not cached


def test_model_load_real_errors_are_not_masked_as_download(monkeypatch):
    import faster_whisper

    class Broken:
        def __init__(self, *a, **k):
            raise RuntimeError("Library cublas64_12.dll is not found")

    monkeypatch.setattr(faster_whisper, "WhisperModel", Broken)
    with pytest.raises(RuntimeError, match="cublas"):
        transcribe._load("x", "cuda", "int8_float16")


def test_srt_timestamp_format():
    assert transcribe._ts(3725.5) == "01:02:05,500"
    assert transcribe.to_srt(FAKE).startswith("1\n00:00:00,000 --> 00:00:01,200\n")


# ---- real Whisper on the GPU ----

def _speech_video(tmp_path) -> Path:
    """~8 s English speech (Windows SAPI voice) muxed with a black video."""
    wav, mp4 = tmp_path / "speech.wav", tmp_path / "speech.mp4"
    text = "Hello friends, today we are testing the clipper. Please like and subscribe to the channel."
    ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          f"$s.SetOutputToWaveFile('{wav}'); $s.Speak('{text}'); $s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, capture_output=True)
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=160x90:r=5",
                    "-i", str(wav), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(mp4)], check=True, capture_output=True)
    return mp4


@pytest.mark.gpu
def test_real_whisper_full_flow_on_gpu(client, signup, db, tmp_path):
    h = signup()
    jid = _upload(client, h, _speech_video(tmp_path))
    worker.run_once(db)
    job = client.get(f"/jobs/{jid}", headers=h).json()
    assert job["status"] == "done", job["error"]
    assert job["result"]["device"] == "cuda" and job["result"]["model"] == "large-v3-turbo"
    assert job["result"]["word_count"] >= 8
    words = [w for s in client.get(f"/jobs/{jid}/transcript", headers=h).json()["segments"] for w in s["words"]]
    assert all(0 <= w["start"] <= w["end"] <= job["duration"] + 0.5 for w in words)
    assert all(a["start"] <= b["start"] for a, b in zip(words, words[1:]))  # monotonic timestamps
    print(f"\n  {job['duration']}s audio transcribed in {job['result']['transcribe_seconds']}s on cuda")


@pytest.mark.gpu
@pytest.mark.e2e
def test_e2e_fixture_video_upload_and_transcribe(client, signup, db, fixture_video):
    h = signup()
    jid = _upload(client, h, fixture_video)
    worker.run_once(db)
    job = client.get(f"/jobs/{jid}", headers=h).json()
    assert job["status"] == "done", job["error"]
    t = client.get(f"/jobs/{jid}/transcript", headers=h).json()
    assert t["segments"] and job["result"]["word_count"] > 100
    me = client.get("/me", headers=h).json()
    assert me["credits"] == 30 - job["credits"]
    rtf = job["result"]["transcribe_seconds"] / job["duration"]
    print(f"\n  {job['duration']:.0f}s video: {job['result']['transcribe_seconds']}s on "
          f"{job['result']['device']} (x{1 / rtf:.1f} realtime, ~{rtf * 60:.1f} min per hour of footage)")
    print("  first line:", json.dumps(t["segments"][0]["text"], ensure_ascii=False))
