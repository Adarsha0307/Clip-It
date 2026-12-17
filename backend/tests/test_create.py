"""CREATE mode API: script (LLM mocked), voice (Whisper mocked), visuals, Pexels picks (mocked), render."""
import json
import subprocess
from pathlib import Path

import pytest

import worker
from app import config, pexels, transcribe, tts
from app.jobs import job_dir
from app.media import probe
from conftest import synth_transcript

LINE = "yeh ek simple line hai jo script ko lamba banati hai"  # 11 words
SCRIPT = {"hook": "Kya aap bhi yeh galti karte ho?", "lines": [LINE] * 7, "cta": "Follow karo aur share karo doston"}


def _make_audio(tmp_path, seconds=4.0, name="voice.wav"):
    out = tmp_path / "media" / name
    out.parent.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"sine=frequency=300:duration={seconds}", "-af", "volume=0.3", str(out)], check=True)
    return out


def _make_clip(tmp_path, w, h, seconds=2.0, name=None):
    out = tmp_path / "media" / (name or f"clip_{w}x{h}.mp4")
    out.parent.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"testsrc2=s={w}x{h}:r=10:d={seconds}", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", str(out)], check=True)
    return out


@pytest.fixture
def project(client, signup, fake_llm):
    """-> (headers, project id) with a generated script."""
    h = signup()
    fake_llm(SCRIPT)
    r = client.post("/create/script", headers=h, json={"topic": "YouTube Shorts tips", "tone": "funny",
                                                       "length_seconds": 45})
    assert r.status_code == 201, r.text
    return h, r.json()["project"]["id"]


@pytest.fixture
def fake_whisper(monkeypatch):
    """Worker's Whisper call returns a synthetic transcript sized to the audio."""
    calls = []

    def _tr(wav, on_progress=None, initial_prompt=None):
        calls.append(initial_prompt)
        dur = probe(Path(wav)).duration
        t = synth_transcript(max(1.0, dur - 0.2), seg_seconds=1.5)
        t.update(model="fake", device="cpu", transcribe_seconds=0.01)
        return t

    monkeypatch.setattr(transcribe, "transcribe", _tr)
    return calls


def _upload(client, h, url, path, name=None, mime="application/octet-stream"):
    with open(path, "rb") as f:
        return client.post(url, headers=h, files={"file": (name or path.name, f, mime)})


def _with_voice(client, db, h, pid, tmp_path, seconds=4.0):
    r = _upload(client, h, f"/create/{pid}/voice", _make_audio(tmp_path, seconds))
    assert r.status_code == 201, r.text
    worker.run_once(db)
    job = client.get(f"/jobs/{r.json()['id']}", headers=h).json()
    assert job["status"] == "done", job["error"]
    return job


# ---------------------------------------------------------------- script

def test_generate_script_creates_project(client, project, db):
    h, pid = project
    st = client.get(f"/create/{pid}", headers=h).json()
    assert st["script"] == SCRIPT and st["topic"] == "YouTube Shorts tips" and st["tone"] == "funny"
    assert st["script_words"] == 7 + 77 + 6 and st["max_words"] == 112
    assert st["voice"]["ready"] is False and st["visuals"] == [] and st["credits_per_short"] == 5
    job = client.get(f"/jobs/{pid}", headers=h).json()
    assert job["mode"] == "create" and job["kind"] == "create_script" and job["status"] == "done"
    assert worker.run_once(db) is False  # a project is never picked up by the worker
    assert client.get("/me", headers=h).json()["credits"] == 30  # scripts are free


def test_script_prompt_is_json_mode_roman_and_sized(client, signup, fake_llm):
    sent = fake_llm(SCRIPT)
    client.post("/create/script", headers=signup(), json={"topic": "chai ke fayde", "length_seconds": 60})
    p = sent[0]
    assert p["format"]["type"] == "object" and "Roman" in p["messages"][0]["content"]
    assert "chai ke fayde" in p["messages"][-1]["content"] and "105 and 150" in p["messages"][-1]["content"]


def test_devanagari_script_rejected_twice_gives_clear_error(client, signup, fake_llm, db):
    deva = dict(SCRIPT, hook="क्या आप भी यह गलती करते हो?")
    sent = fake_llm(deva, deva)
    r = client.post("/create/script", headers=signup(), json={"topic": "tips", "length_seconds": 45})
    assert r.status_code == 502 and "valid script" in r.json()["detail"] and len(sent) == 2
    assert db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0  # nothing half-created


def test_too_long_then_valid_script(client, signup, fake_llm):
    sent = fake_llm(dict(SCRIPT, lines=[LINE] * 14), SCRIPT)
    r = client.post("/create/script", headers=signup(), json={"topic": "tips", "length_seconds": 45})
    assert r.status_code == 201 and len(sent) == 2
    assert "max 112" in sent[1]["messages"][-1]["content"]  # retry explains the problem


def test_ollama_down_gives_503(client, signup, ollama_down):
    r = client.post("/create/script", headers=signup(), json={"topic": "tips", "length_seconds": 45})
    assert r.status_code == 503 and "Ollama" in r.json()["detail"]


@pytest.mark.parametrize("body", [{"topic": "ab"}, {"topic": "tips", "length_seconds": 20},
                                  {"topic": "tips", "length_seconds": 61}, {"topic": "tips", "tone": "angry"},
                                  {"topic": "x" * 201}])
def test_script_input_validation(client, signup, fake_llm, body):
    fake_llm(SCRIPT)
    assert client.post("/create/script", headers=signup(), json=body).status_code == 422


def test_edit_script(client, project):
    h, pid = project
    new = {"hook": "Seedha point pe aate hain", "lines": ["Pehli baat", "Doosri baat"], "cta": ""}
    r = client.patch(f"/create/{pid}/script", headers=h, json=new)
    assert r.status_code == 200 and r.json()["script"] == new
    too_long = dict(new, lines=[LINE] * 12)
    r = client.patch(f"/create/{pid}/script", headers=h, json=too_long)
    assert r.status_code == 422 and "max 112" in r.json()["detail"]
    r = client.patch(f"/create/{pid}/script", headers=h, json=dict(new, hook=" ".join(["word"] * 13)))
    assert r.status_code == 422 and "hook" in r.json()["detail"]
    assert client.patch(f"/create/{pid}/script", headers=h, json=dict(new, lines=[])).status_code == 422


def test_project_endpoints_owner_only(client, project, signup, transcribed_job, tmp_path):
    h, pid = project
    other = signup()
    assert client.get(f"/create/{pid}", headers=other).status_code == 404
    assert client.patch(f"/create/{pid}/script", headers=other, json=SCRIPT).status_code == 404
    assert _upload(client, other, f"/create/{pid}/voice", _make_audio(tmp_path)).status_code == 404
    assert client.post(f"/create/{pid}/render", headers=other, json={}).status_code == 404
    assert client.get(f"/create/{pid}/visuals/1", headers=other).status_code == 404
    clip_job = transcribed_job(h, seconds=20)
    assert client.get(f"/create/{clip_job}", headers=h).status_code == 404  # a CLIP job is not a project


# ---------------------------------------------------------------- voice

def test_voice_upload_normalised_and_transcribed(client, project, db, tmp_path, fake_whisper):
    h, pid = project
    job = _with_voice(client, db, h, pid, tmp_path, seconds=4)
    assert job["kind"] == "create_voice" and job["parent_id"] == pid
    assert job["result"]["source"] == "upload" and job["result"]["word_count"] > 0
    assert "Kya aap bhi" in fake_whisper[0]  # the script biases Whisper's spelling
    st = client.get(f"/create/{pid}", headers=h).json()
    assert st["voice"]["ready"] and st["voice"]["url"] == f"/create/{pid}/voice"
    r = client.get(st["voice"]["url"], headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    v = probe(job_dir(pid) / f"voice_{job['id']}.wav")
    assert v.has_audio and 3.0 < v.duration < 4.5


@pytest.mark.parametrize("kind", ["txt", "fake", "silent_video", "too_long"])
def test_voice_upload_rejections(client, project, tmp_path, monkeypatch, make_video, fake_mp4, kind):
    h, pid = project
    if kind == "txt":
        p = tmp_path / "notes.txt"
        p.write_text("hi")
    elif kind == "fake":
        p = fake_mp4.rename(fake_mp4.with_suffix(".wav"))
    elif kind == "silent_video":
        p = make_video(2, audio=False)
    else:
        monkeypatch.setenv("MAX_VOICE_SECONDS", "2")
        config.get_settings.cache_clear()
        p = _make_audio(tmp_path, 4)
    r = _upload(client, h, f"/create/{pid}/voice", p)
    assert r.status_code == 400, r.text


def test_only_one_voice_job_at_a_time(client, project, tmp_path):
    h, pid = project
    a = _make_audio(tmp_path, 2)
    assert _upload(client, h, f"/create/{pid}/voice", a).status_code == 201
    r = _upload(client, h, f"/create/{pid}/voice", a)
    assert r.status_code == 409


def test_failed_voice_is_readable(client, project, db, tmp_path, monkeypatch):
    h, pid = project
    monkeypatch.setattr(transcribe, "transcribe", lambda *a, **k: {"segments": []})
    r = _upload(client, h, f"/create/{pid}/voice", _make_audio(tmp_path, 2))
    worker.run_once(db)
    job = client.get(f"/jobs/{r.json()['id']}", headers=h).json()
    assert job["status"] == "failed" and "No speech" in job["error"]
    assert client.get(f"/create/{pid}", headers=h).json()["voice"]["ready"] is False


def test_tts_unavailable_503(client, project, monkeypatch):
    h, pid = project
    monkeypatch.setattr(tts, "available", lambda: (False, "Kokoro model files are not installed"))
    r = client.post(f"/create/{pid}/tts", headers=h, json={})
    assert r.status_code == 503 and "not installed" in r.json()["detail"]


def test_tts_voice_job_uses_script_and_warns(client, project, db, tmp_path, monkeypatch, fake_whisper):
    h, pid = project
    seen = {}

    def fake_synth(text, out_wav, voice=None, speed=1.0):
        seen.update(text=text, voice=voice)
        Path(out_wav).write_bytes(_make_audio(tmp_path, 3, name="tts.wav").read_bytes())
        return {"voice": voice, "lang": "hi", "input_script": "devanagari", "seconds": 3.0,
                "synth_seconds": 0.1, "warning": tts.QUALITY_NOTE}

    monkeypatch.setattr(tts, "available", lambda: (True, "ok"))
    monkeypatch.setattr(tts, "synthesize", fake_synth)
    r = client.post(f"/create/{pid}/tts", headers=h, json={"voice": "hm_omega"})
    assert r.status_code == 201
    worker.run_once(db)
    job = client.get(f"/jobs/{r.json()['id']}", headers=h).json()
    assert job["status"] == "done", job["error"]
    assert seen["voice"] == "hm_omega" and isinstance(seen["text"], list)  # read line by line
    assert seen["text"][0].startswith("Kya aap bhi") and len(seen["text"]) == 9  # hook + 7 lines + cta
    assert job["result"]["source"] == "tts" and "robotic" in job["result"]["warning"]
    assert client.post(f"/create/{pid}/tts", headers=h, json={"voice": "af_heart"}).status_code == 422


# ---------------------------------------------------------------- visuals

def test_visual_upload_limit_and_delete(client, project, tmp_path, monkeypatch):
    h, pid = project
    monkeypatch.setenv("MAX_VISUALS", "2")
    config.get_settings.cache_clear()
    clip = _make_clip(tmp_path, 320, 180)
    for _ in range(2):
        r = _upload(client, h, f"/create/{pid}/visuals", clip)
        assert r.status_code == 201, r.text
    assert _upload(client, h, f"/create/{pid}/visuals", clip).status_code == 409
    st = client.get(f"/create/{pid}", headers=h).json()
    assert [v["n"] for v in st["visuals"]] == [1, 2] and st["visuals"][0]["kind"] == "upload"
    assert client.get(st["visuals"][0]["url"], headers=h).status_code == 200
    files_before = {p.name for p in job_dir(pid).glob("visual_*")}
    r = client.delete(f"/create/{pid}/visuals/1", headers=h)
    assert r.status_code == 200 and len(r.json()["visuals"]) == 1
    assert len({p.name for p in job_dir(pid).glob("visual_*")}) == len(files_before) - 1  # file removed
    assert client.delete(f"/create/{pid}/visuals/5", headers=h).status_code == 404


def test_visual_upload_rejections(client, project, tmp_path, fake_mp4):
    h, pid = project
    assert _upload(client, h, f"/create/{pid}/visuals", fake_mp4).status_code == 400
    audio_only = _make_audio(tmp_path, 2).rename(tmp_path / "media" / "audio.mp4")
    assert _upload(client, h, f"/create/{pid}/visuals", audio_only).status_code == 400
    p = tmp_path / "pic.png"
    p.write_bytes(b"\x89PNG")
    assert _upload(client, h, f"/create/{pid}/visuals", p).status_code == 400


def _pexels_video(vid, w=1080, h=1920, author="Asha Rao"):
    return {"id": vid, "width": w, "height": h, "duration": 8, "url": f"https://www.pexels.com/video/{vid}/",
            "image": f"https://images.pexels.com/videos/{vid}/pic.jpg", "user": {"name": author, "url": "https://www.pexels.com/@asha"},
            "video_files": [
                {"file_type": "video/mp4", "width": 2160, "height": 3840, "link": f"https://videos.pexels.com/{vid}/uhd.mp4"},
                {"file_type": "video/mp4", "width": 1080, "height": 1920, "link": f"https://videos.pexels.com/{vid}/hd.mp4"},
                {"file_type": "video/mp4", "width": 360, "height": 640, "link": f"https://videos.pexels.com/{vid}/sd.mp4"},
            ]}


def test_stock_search_without_key_is_503(client, signup):
    r = client.get("/create/stock?q=chai", headers=signup())
    assert r.status_code == 503 and "PEXELS_API_KEY" in r.json()["detail"]


def test_stock_pick_downloads_with_attribution(client, project, tmp_path, monkeypatch):
    h, pid = project
    src = _make_clip(tmp_path, 360, 640)
    links = []
    monkeypatch.setattr(pexels, "get_video", lambda vid: _pexels_video(vid))
    monkeypatch.setattr(pexels, "download", lambda url, dest: links.append(url) or dest.write_bytes(src.read_bytes()))
    r = client.post(f"/create/{pid}/stock", headers=h, json={"ids": [11, 22, 11]})
    assert r.status_code == 201, r.text
    vis = r.json()["visuals"]
    assert len(vis) == 2  # duplicate id ignored
    assert links == ["https://videos.pexels.com/11/hd.mp4", "https://videos.pexels.com/22/hd.mp4"]  # not 4K
    assert vis[0]["kind"] == "pexels" and vis[0]["attribution"]["text"] == "Video by Asha Rao on Pexels"
    assert vis[0]["attribution"]["pexels_url"] == "https://www.pexels.com/video/11/"


def test_stock_pick_errors(client, project, monkeypatch):
    h, pid = project

    def missing(vid):
        raise pexels.PexelsError("That Pexels video does not exist")

    monkeypatch.setattr(pexels, "get_video", missing)
    r = client.post(f"/create/{pid}/stock", headers=h, json={"ids": [99]})
    assert r.status_code == 502 and "does not exist" in r.json()["detail"]
    assert client.post(f"/create/{pid}/stock", headers=h, json={"ids": list(range(6))}).status_code == 422
    assert not list(job_dir(pid).glob("visual_px*"))


# ---------------------------------------------------------------- render

def test_render_needs_a_voice_but_not_visuals(client, project, db, tmp_path, fake_whisper):
    h, pid = project
    r = client.post(f"/create/{pid}/render", headers=h, json={})
    assert r.status_code == 409 and "voice" in r.json()["detail"]
    _with_voice(client, db, h, pid, tmp_path)
    r = client.post(f"/create/{pid}/render", headers=h, json={})
    assert r.status_code == 201  # no visuals is allowed now: the script is animated automatically


def test_render_insufficient_credits_402(client, project, db, tmp_path, fake_whisper):
    h, pid = project
    _with_voice(client, db, h, pid, tmp_path)
    _upload(client, h, f"/create/{pid}/visuals", _make_clip(tmp_path, 320, 180))
    uid = client.get("/me", headers=h).json()["id"]
    db.execute("INSERT INTO credit_ledger(user_id,delta,reason) VALUES(?,?,?)", (uid, -27, "admin"))
    r = client.post(f"/create/{pid}/render", headers=h, json={})
    assert r.status_code == 402 and "needs 5" in r.json()["detail"]


def test_full_create_render_charges_once_and_downloads(client, project, db, tmp_path, fake_whisper, monkeypatch,
                                                       ollama_down):
    h, pid = project
    _with_voice(client, db, h, pid, tmp_path, seconds=5)
    _upload(client, h, f"/create/{pid}/visuals", _make_clip(tmp_path, 320, 180, seconds=1.5))  # loops
    src = _make_clip(tmp_path, 360, 640, name="px.mp4")
    monkeypatch.setattr(pexels, "get_video", lambda vid: _pexels_video(vid))
    monkeypatch.setattr(pexels, "download", lambda url, dest: dest.write_bytes(src.read_bytes()))
    client.post(f"/create/{pid}/stock", headers=h, json={"ids": [7]})

    r = client.post(f"/create/{pid}/render", headers=h, json={"caption_script": "original"})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    me = client.get("/me", headers=h).json()
    assert me["credits"] == 30 and me["credits_available"] == 25  # reserved while queued

    worker.run_once(db)
    job = client.get(f"/jobs/{rid}", headers=h).json()
    assert job["status"] == "done", job["error"]
    res = job["result"]
    assert res["attribution"][0]["text"] == "Video by Asha Rao on Pexels"
    assert len(res["cuts"]) == 2 and res["cuts"][-1]["end"] == pytest.approx(res["clips"][0]["duration"], abs=0.01)
    assert client.get("/me", headers=h).json()["credits"] == 25  # charged exactly once, on success
    assert db.execute("SELECT COUNT(*) FROM credit_ledger WHERE job_id=?", (rid,)).fetchone()[0] == 1

    dl = client.get(f"/jobs/{rid}/clips/1", headers=h)
    assert dl.status_code == 200 and dl.headers["content-type"] == "video/mp4"
    out = tmp_path / "short.mp4"
    out.write_bytes(dl.content)
    info = probe(out)
    voice_len = client.get(f"/create/{pid}", headers=h).json()["renders"][0]["duration"]
    assert (info.width, info.height) == (1080, 1920) and info.has_audio
    assert abs(info.duration - voice_len) < 0.3  # visuals fitted to the voice length
    assert client.get(f"/jobs/{rid}/clips/1", headers=signup_other(client)).status_code == 404


def signup_other(client):
    from app.db import connect

    conn = connect()
    conn.execute("INSERT INTO invite_codes(code) VALUES('other-invite')")
    conn.close()
    r = client.post("/auth/signup", json={"email": "other@test.local", "password": "correct-horse-1",
                                          "invite_code": "other-invite", "age_confirmed": True})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_failed_render_charges_nothing(client, project, db, tmp_path, fake_whisper):
    h, pid = project
    voice = _with_voice(client, db, h, pid, tmp_path)
    _upload(client, h, f"/create/{pid}/visuals", _make_clip(tmp_path, 320, 180))
    rid = client.post(f"/create/{pid}/render", headers=h, json={}).json()["id"]
    (job_dir(pid) / f"voice_{voice['id']}.wav").unlink()
    worker.run_once(db)
    job = client.get(f"/jobs/{rid}", headers=h).json()
    assert job["status"] == "failed" and "voice track is missing" in job["error"]
    me = client.get("/me", headers=h).json()
    assert me["credits"] == me["credits_available"] == 30


def test_roman_captions_for_create(client, project, db, tmp_path, monkeypatch, ollama_down):
    h, pid = project

    def deva_whisper(wav, on_progress=None, initial_prompt=None):
        t = synth_transcript(max(1.0, probe(Path(wav)).duration - 0.2), seg_seconds=1.5, word="नमस्ते")
        for s in t["segments"]:
            for w in s["words"]:
                w["w"] = "नमस्ते"
        return t

    monkeypatch.setattr(transcribe, "transcribe", deva_whisper)
    _with_voice(client, db, h, pid, tmp_path, seconds=3)
    _upload(client, h, f"/create/{pid}/visuals", _make_clip(tmp_path, 320, 180))
    rid = client.post(f"/create/{pid}/render", headers=h, json={"caption_script": "roman"}).json()["id"]
    worker.run_once(db)
    job = client.get(f"/jobs/{rid}", headers=h).json()
    assert job["status"] == "done" and job["result"]["translit_method"] == "rules"
    from app.render import output_path
    ass = output_path(rid, "short.ass").read_text(encoding="utf-8")
    assert "namaste" in ass and "नमस्ते" not in ass


def test_create_jobs_listed_on_dashboard(client, project, db, tmp_path, fake_whisper):
    h, pid = project
    _with_voice(client, db, h, pid, tmp_path)
    kinds = [(j["mode"], j["kind"]) for j in client.get("/jobs", headers=h).json()]
    assert ("create", "create_script") in kinds and ("create", "create_voice") in kinds
    assert all("path" not in json.dumps(j) for j in client.get("/jobs", headers=h).json())


@pytest.mark.ollama
def test_real_ollama_writes_valid_hinglish_script():
    import time

    from app.create import generate_script

    t0 = time.monotonic()
    sc = generate_script("3 tips to save money as a college student", "casual", 45)
    print(f"\n  {sc.words()} words in {time.monotonic() - t0:.1f}s\n  hook: {sc.hook}\n  line1: {sc.lines[0]}\n  cta: {sc.cta}")
    assert 56 <= sc.words() <= 112 and len(sc.hook.split()) <= 12


def test_english_script_rejected_then_hinglish_accepted(client, signup, fake_llm):
    """Bug: qwen2.5:7b wrote plain English 'Hinglish' scripts; generated scripts now need common Hindi words."""
    english = {"hook": "Save big and spend small today", "lines": ["Track every single rupee you spend this month, friend."] * 7,
               "cta": "Follow for more money tips now"}
    sent = fake_llm(english, SCRIPT)
    r = client.post("/create/script", headers=signup(), json={"topic": "money", "length_seconds": 45})
    assert r.status_code == 201 and len(sent) == 2
    assert "Hinglish" in sent[1]["messages"][-1]["content"]


def test_script_request_uses_schema_and_few_shot(client, signup, fake_llm):
    """Bug: in plain JSON mode the model often returned only {"hook": ...} and wrote 6-word lines; the
    schema now enforces keys, exact line count and line length in characters."""
    sent = fake_llm(SCRIPT)
    client.post("/create/script", headers=signup(), json={"topic": "money", "length_seconds": 45})
    p = sent[0]
    fmt = p["format"]
    assert fmt["required"] == ["hook", "lines", "cta"]
    assert fmt["properties"]["lines"]["minItems"] == fmt["properties"]["lines"]["maxItems"] == 6
    assert fmt["properties"]["lines"]["items"]["minLength"] >= 50
    roles = [m["role"] for m in p["messages"]]
    assert roles == ["system", "user", "assistant", "user"]  # one demonstrated example, then the real topic
    assert "plants" in p["messages"][1]["content"]


def test_emoji_and_invisible_joiners_stripped():
    """Bug: emoji (and the zero-width joiners left behind) came through in scripts; caption fonts have no glyph."""
    from app.create import Script

    sc = Script(hook="Chai \U0001F375 pe charcha! \u200d\ufe0f", lines=["Yeh \U0001F525 hai"], cta="Follow karo \U0001F64F")
    assert sc.hook == "Chai pe charcha!" and sc.lines == ["Yeh hai"] and sc.cta == "Follow karo"
    assert Script(hook="a", lines=["“Smart” banna hai"]).lines == ["Smart banna hai"]


def test_packed_lines_with_quotes_rejected(client, signup, fake_llm):
    packed = dict(SCRIPT, lines=[LINE + '", "' + LINE] + [LINE] * 6)
    sent = fake_llm(packed, packed)
    r = client.post("/create/script", headers=signup(), json={"topic": "x tips", "length_seconds": 60})
    assert r.status_code == 502 and "plain text" in sent[1]["messages"][-1]["content"]


# ---------------------------------------------------------------- one-click auto Short

PASTED = """Salary aate hi gayab? Yeh 50-30-20 rule aapko bacha lega.
Salary ka 50 percent zaroorat pe: rent, khana, bills.
30 percent apne shauk pe: shopping, movies, bahar khana.
Aise money hacks ke liye abhi follow karo!"""


def test_parse_pasted_script_lines_and_paragraph():
    from app.create import parse_script, seconds_for

    sc = parse_script(PASTED)
    assert sc.hook.startswith("Salary aate hi gayab?") and len(sc.lines) == 2 and sc.cta.startswith("Aise money")
    para = parse_script("Pehli baat yeh hai. Doosri baat yeh hai! Teesri baat? Follow karo.")
    assert para.hook == "Pehli baat yeh hai." and para.lines == ["Doosri baat yeh hai!", "Teesri baat?"]
    assert para.cta == "Follow karo."
    assert seconds_for(sc) == 30  # 36 words -> about 14 s, but a Short is at least 30 s


def test_pasted_script_needs_no_ai(client, signup, ollama_down):
    h = signup()
    r = client.post("/create/script", headers=h, json={"script": PASTED})
    assert r.status_code == 201, r.text
    st = r.json()
    assert st["script"]["cta"].startswith("Aise money") and ollama_down == []  # Ollama never called
    assert st["renders"] == []  # auto not requested


def test_pasted_script_too_long_rejected(client, signup):
    r = client.post("/create/script", headers=signup(), json={"script": " ".join(["shabd"] * 151) + "."})
    assert r.status_code == 422 and "150" in r.json()["detail"]


def test_short_text_is_treated_as_a_topic(client, signup, fake_llm):
    sent = fake_llm(SCRIPT)
    r = client.post("/create/script", headers=signup(), json={"script": "chai ke fayde"})
    assert r.status_code == 201 and len(sent) == 1 and "chai ke fayde" in sent[0]["messages"][-1]["content"]


def _auto_fakes(monkeypatch, tmp_path):
    def fake_synth(text, out_wav, voice=None, speed=1.0):
        assert isinstance(text, list)
        Path(out_wav).write_bytes(_make_audio(tmp_path, 6, name="auto_tts.wav").read_bytes())
        return {"voice": voice, "lang": "hi", "input_script": "devanagari", "seconds": 6.0, "synth_seconds": 0.1,
                "warning": tts.QUALITY_NOTE}

    monkeypatch.setattr(tts, "available", lambda: (True, "ok"))
    monkeypatch.setattr(tts, "synthesize", fake_synth)


def test_one_click_auto_short(client, signup, db, tmp_path, monkeypatch, fake_whisper, ollama_down):
    """Script in -> voice + graphics + captions + video out, as one job, charged once."""
    _auto_fakes(monkeypatch, tmp_path)
    h = signup()
    st = client.post("/create/script", headers=h, json={"script": PASTED, "auto": True, "voice": "hm_omega"}).json()
    pid = st["project"]["id"]
    assert len(st["renders"]) == 1 and st["renders"][0]["kind"] == "create_auto"
    me = client.get("/me", headers=h).json()
    assert me["credits"] == 30 and me["credits_available"] == 25  # reserved while it runs

    worker.run_once(db)
    st = client.get(f"/create/{pid}", headers=h).json()
    job = st["renders"][0]
    assert job["status"] == "done", job["error"]
    res = job["result"]
    assert res["visuals_mode"] == "auto" and len(res["headlines"]) == 4  # hook + 2 lines + cta
    assert res["source"] == "tts" and res["voice"] == "hm_omega" and "robotic" in res["warning"]
    assert st["voice"]["ready"] and st["voice"]["ready_job_id"] == job["id"]  # becomes the project's voice
    assert client.get("/me", headers=h).json()["credits"] == 25
    assert db.execute("SELECT COUNT(*) FROM credit_ledger WHERE job_id=?", (job["id"],)).fetchone()[0] == 1

    dl = client.get(res["clips"][0]["url"], headers=h)
    assert dl.status_code == 200
    out = tmp_path / "auto.mp4"
    out.write_bytes(dl.content)
    info = probe(out)
    assert (info.width, info.height) == (1080, 1920) and info.has_audio and 5 < info.duration < 7


def test_auto_uses_own_clips_when_added(client, signup, db, tmp_path, monkeypatch, fake_whisper, ollama_down):
    _auto_fakes(monkeypatch, tmp_path)
    h = signup()
    pid = client.post("/create/script", headers=h, json={"script": PASTED}).json()["project"]["id"]
    _upload(client, h, f"/create/{pid}/visuals", _make_clip(tmp_path, 360, 640))
    rid = client.post(f"/create/{pid}/auto", headers=h, json={}).json()["id"]
    worker.run_once(db)
    job = client.get(f"/jobs/{rid}", headers=h).json()
    assert job["status"] == "done", job["error"]
    assert job["result"]["visuals_mode"] == "own"


def test_update_video_without_clips_animates_the_script(client, project, db, tmp_path, fake_whisper, ollama_down):
    h, pid = project
    _with_voice(client, db, h, pid, tmp_path, seconds=5)
    rid = client.post(f"/create/{pid}/render", headers=h, json={}).json()["id"]
    worker.run_once(db)
    job = client.get(f"/jobs/{rid}", headers=h).json()
    assert job["status"] == "done", job["error"] and job["result"]["visuals_mode"] == "auto"


def test_auto_start_problems_are_reported_not_fatal(client, signup, db, tmp_path, monkeypatch):
    _auto_fakes(monkeypatch, tmp_path)
    h = signup()
    uid = client.get("/me", headers=h).json()["id"]
    db.execute("INSERT INTO credit_ledger(user_id,delta,reason) VALUES(?,?,?)", (uid, -28, "admin_grant"))
    r = client.post("/create/script", headers=h, json={"script": PASTED, "auto": True})
    assert r.status_code == 201 and "Not enough credits" in r.json()["auto_error"]  # project kept, reason shown


def test_auto_endpoint_owner_only_and_needs_tts(client, signup, monkeypatch):
    h = signup()
    pid = client.post("/create/script", headers=h, json={"script": PASTED}).json()["project"]["id"]
    monkeypatch.setattr(tts, "available", lambda: (True, "ok"))
    assert client.post(f"/create/{pid}/auto", headers=signup(), json={}).status_code == 404
    monkeypatch.setattr(tts, "available", lambda: (False, "Kokoro model files are not installed"))
    r = client.post(f"/create/{pid}/auto", headers=h, json={})
    assert r.status_code == 503 and "not installed" in r.json()["detail"]


def test_overlong_line_gives_a_clear_message(client, signup):
    """Bug: a pasted line over 300 characters returned pydantic's raw 'String should have at most 300
    characters' text instead of telling the user what to do."""
    long_line = " ".join(["bahut lamba vakya"] * 30)  # 90 words, one 'sentence', ~530 characters
    r = client.post("/create/script", headers=signup(), json={"script": long_line})
    assert r.status_code == 422 and "own line" in r.json()["detail"] and "pydantic" not in r.json()["detail"]


# ---------------------------------------------------------------- caption editing

def test_captions_need_a_voice(client, project):
    h, pid = project
    r = client.get(f"/create/{pid}/captions", headers=h)
    assert r.status_code == 409 and "voice" in r.json()["detail"]


def test_fix_caption_word_is_burned_into_the_next_render(client, project, db, tmp_path, fake_whisper, ollama_down):
    """Bug-class from real use: Whisper mis-hears ('Ties' for 'Tees', 'kama' for 'kaam') and CREATE had no way
    to fix it. Edited words keep their timestamps and appear in the next Update video."""
    h, pid = project
    voice = _with_voice(client, db, h, pid, tmp_path, seconds=5)
    cap = client.get(f"/create/{pid}/captions", headers=h).json()
    assert cap["voice_job_id"] == voice["id"] and cap["segments"]
    seg = cap["segments"][0]
    words = ["SAHI"] + [w["w"] for w in seg["words"][1:]]
    r = client.patch(f"/create/{pid}/captions", headers=h, json={"segments": [{"id": seg["id"], "words": words}]})
    assert r.status_code == 200 and r.json()["segments"][0]["words"][0]["w"] == "SAHI"
    assert r.json()["segments"][0]["words"][0]["start"] == seg["words"][0]["start"]  # timing unchanged
    assert (job_dir(pid) / f"voice_{voice['id']}.orig.json").is_file()  # Whisper's original kept

    rid = client.post(f"/create/{pid}/render", headers=h, json={"caption_script": "original"}).json()["id"]
    worker.run_once(db)
    assert client.get(f"/jobs/{rid}", headers=h).json()["status"] == "done"
    from app.render import output_path
    assert "SAHI" in output_path(rid, "short.ass").read_text(encoding="utf-8")


def test_caption_edit_rules(client, project, db, tmp_path, fake_whisper):
    h, pid = project
    _with_voice(client, db, h, pid, tmp_path, seconds=4)
    seg = client.get(f"/create/{pid}/captions", headers=h).json()["segments"][0]
    n = len(seg["words"])
    r = client.patch(f"/create/{pid}/captions", headers=h, json={"segments": [{"id": seg["id"], "words": ["one"]}]})
    assert r.status_code == 422 and f"exactly {n} words" in r.json()["detail"]
    r = client.patch(f"/create/{pid}/captions", headers=h, json={"segments": [{"id": 999, "words": ["x"]}]})
    assert r.status_code == 422
    assert client.get(f"/create/{pid}/captions", headers=signup_other(client)).status_code == 404
    assert client.patch(f"/create/{pid}/captions", headers=signup_other_2(client),
                        json={"segments": [{"id": 0, "words": ["x"]}]}).status_code == 404


def signup_other_2(client):
    from app.db import connect

    conn = connect()
    conn.execute("INSERT INTO invite_codes(code) VALUES('other-invite-2')")
    conn.close()
    r = client.post("/auth/signup", json={"email": "other2@test.local", "password": "correct-horse-1",
                                          "invite_code": "other-invite-2", "age_confirmed": True})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_captions_follow_the_newest_voice(client, project, db, tmp_path, fake_whisper):
    h, pid = project
    first = _with_voice(client, db, h, pid, tmp_path, seconds=4)
    second = _with_voice(client, db, h, pid, tmp_path, seconds=3)
    assert client.get(f"/create/{pid}/captions", headers=h).json()["voice_job_id"] == second["id"] != first["id"]
