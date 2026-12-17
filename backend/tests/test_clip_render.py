"""POST /jobs/{id}/render -> worker 'render' job -> owner-only clip downloads."""
import json

import worker
from app.jobs import job_dir
from app.media import probe
from app.render import output_path
from conftest import synth_transcript


def _render(client, h, jid, clips, script="original"):
    return client.post(f"/jobs/{jid}/render", headers=h, json={"clips": clips, "caption_script": script})


# ---------------------------------------------------------------- validation

def test_render_request_validation(client, signup, transcribed_job):
    h = signup()
    jid = transcribed_job(h, seconds=30)
    bad = [
        [{"start": 0, "end": 2}],                      # too short
        [{"start": 0, "end": 61}],                     # too long
        [{"start": 20, "end": 35}],                    # past the end of a 30 s video
        [{"start": -1, "end": 10}],                    # negative
        [{"start": 0, "end": 5}] * 4,                  # more than 3 clips
        [],                                            # none
    ]
    for clips in bad:
        assert _render(client, h, jid, clips).status_code == 422, clips
    assert _render(client, h, jid, [{"start": 0, "end": 5}], script="klingon").status_code == 422


def test_render_creates_queued_child_job_without_credit_reservation(client, signup, transcribed_job):
    h = signup()
    jid = transcribed_job(h, seconds=30)
    r = _render(client, h, jid, [{"start": 1, "end": 6, "title": "One"}, {"start": 10, "end": 20}])
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["kind"] == "render" and job["mode"] == "clip" and job["status"] == "queued"
    assert job["parent_id"] == jid and job["credits"] == 0
    me = client.get("/me", headers=h).json()
    assert me["credits"] == me["credits_available"] == 30


def test_render_wrong_owner_or_not_ready(client, signup, transcribed_job, make_video):
    jid = transcribed_job(signup(), seconds=30)
    assert _render(client, signup(), jid, [{"start": 0, "end": 5}]).status_code == 404
    h = signup()
    with open(make_video(2), "rb") as f:
        queued = client.post("/jobs", headers=h, files={"file": ("a.mp4", f, "video/mp4")}).json()["id"]
    assert _render(client, h, queued, [{"start": 0, "end": 1.9}]).status_code in (409, 422)


# ---------------------------------------------------------------- worker + download

def test_full_render_and_download(client, signup, transcribed_job, db):
    h = signup()
    jid = transcribed_job(h, seconds=30)
    rid = _render(client, h, jid, [{"start": 2, "end": 7, "title": "First"}, {"start": 12, "end": 16}]).json()["id"]
    assert worker.run_once(db)
    job = client.get(f"/jobs/{rid}", headers=h).json()
    assert job["status"] == "done", job["error"]
    clips = job["result"]["clips"]
    assert [c["url"] for c in clips] == [f"/jobs/{rid}/clips/1", f"/jobs/{rid}/clips/2"]
    assert clips[0]["title"] == "First" and clips[0]["encoder"] in ("h264_nvenc", "libx264")
    assert "file" not in clips[0] and "D:" not in json.dumps(job) and "\\" not in json.dumps(job)  # no server paths
    assert job["result"]["caption_script"] == "original" and job["result"]["translit_method"] is None

    r = client.get(clips[0]["url"], headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4"
    assert r.headers["content-disposition"].startswith("attachment") and f"job{rid}_clip1.mp4" in r.headers["content-disposition"]
    p = output_path(rid, "dl.mp4")
    p.write_bytes(r.content)
    info = probe(p)
    assert (info.width, info.height) == (1080, 1920) and info.has_audio and 4.5 <= info.duration <= 5.5

    inline = client.get(clips[1]["url"] + "?download=false", headers=h)
    assert inline.headers["content-disposition"].startswith("inline")
    part = client.get(clips[1]["url"], headers={**h, "Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100  # seeking in <video> previews

    me = client.get("/me", headers=h).json()
    assert me["credits"] == 30  # rendering is included in the per-minute CLIP price


def test_download_owner_only_and_bounds(client, signup, transcribed_job, db):
    h = signup()
    jid = transcribed_job(h, seconds=20)
    rid = _render(client, h, jid, [{"start": 0, "end": 4}]).json()["id"]
    assert client.get(f"/jobs/{rid}/clips/1", headers=h).status_code == 404  # not rendered yet
    worker.run_once(db)
    assert client.get(f"/jobs/{rid}/clips/1", headers=h).status_code == 200
    assert client.get(f"/jobs/{rid}/clips/1", headers=signup()).status_code == 404  # wrong owner
    assert client.get(f"/jobs/{rid}/clips/2", headers=h).status_code == 404
    assert client.get(f"/jobs/{rid}/clips/0", headers=h).status_code == 404
    assert client.get(f"/jobs/{jid}/clips/1", headers=h).status_code == 404  # transcribe job has no clips
    client.cookies.clear()  # signup set a media cookie for the last user
    assert client.get(f"/jobs/{rid}/clips/1").status_code == 401


def test_download_refuses_tampered_file_name(client, signup, transcribed_job, db):
    """A file name in the stored result must never point outside the job's output folder."""
    h = signup()
    jid = transcribed_job(h, seconds=20)
    rid = _render(client, h, jid, [{"start": 0, "end": 4}]).json()["id"]
    worker.run_once(db)
    res = json.loads(db.execute("SELECT result FROM jobs WHERE id=?", (rid,)).fetchone()[0])
    res["clips"][0]["file"] = "../../work/job_%d/transcript.json" % jid
    db.execute("UPDATE jobs SET result=? WHERE id=?", (json.dumps(res), rid))
    assert client.get(f"/jobs/{rid}/clips/1", headers=h).status_code == 404


def test_roman_captions_use_transliterated_words(client, signup, transcribed_job, db, ollama_down):
    h = signup()
    t = synth_transcript(20)
    for s in t["segments"]:
        for w in s["words"]:
            w["w"] = "नमस्ते"
        s["text"] = " ".join(w["w"] for w in s["words"])
    jid = transcribed_job(h, seconds=20, transcript=t)
    rid = _render(client, h, jid, [{"start": 0, "end": 5}], script="roman").json()["id"]
    worker.run_once(db)
    job = client.get(f"/jobs/{rid}", headers=h).json()
    assert job["status"] == "done", job["error"]
    assert job["result"]["caption_script"] == "roman" and job["result"]["translit_method"] == "rules"
    ass = output_path(rid, "clip_1.ass").read_text(encoding="utf-8")
    assert "namaste" in ass and "नमस्ते" not in ass
    n_words = sum(1 for w in t["segments"][0]["words"] if w["start"] < 5)
    assert ass.count("Dialogue:") == n_words  # one caption event per original word: count unchanged
    # the transcript itself is untouched
    assert "नमस्ते" in (job_dir(jid) / "transcript.json").read_text(encoding="utf-8")


def test_edited_transcript_is_what_gets_burned(client, signup, transcribed_job, db):
    h = signup()
    jid = transcribed_job(h, seconds=20)
    seg0 = client.get(f"/jobs/{jid}/transcript", headers=h).json()["segments"][0]
    words = ["EDITED"] + [w["w"] for w in seg0["words"][1:]]
    client.patch(f"/jobs/{jid}/transcript", headers=h, json={"segments": [{"id": 0, "words": words}]})
    rid = _render(client, h, jid, [{"start": 0, "end": 4}]).json()["id"]
    worker.run_once(db)
    assert "EDITED" in output_path(rid, "clip_1.ass").read_text(encoding="utf-8")


def test_missing_source_fails_readably(client, signup, transcribed_job, db):
    h = signup()
    jid = transcribed_job(h, seconds=20)
    rid = _render(client, h, jid, [{"start": 0, "end": 4}]).json()["id"]
    src = json.loads(db.execute("SELECT params FROM jobs WHERE id=?", (rid,)).fetchone()[0])["source_path"]
    import os
    os.remove(src)
    worker.run_once(db)
    job = client.get(f"/jobs/{rid}", headers=h).json()
    assert job["status"] == "failed" and "Source video is missing" in job["error"]


def test_framing_is_stored_rendered_and_reported(client, signup, transcribed_job, db):
    h = signup()
    jid = transcribed_job(h, seconds=20)
    r = client.post(f"/jobs/{jid}/render", headers=h, json={"clips": [{"start": 0, "end": 4, "framing": "left"}]})
    assert r.status_code == 201
    params = json.loads(db.execute("SELECT params FROM jobs WHERE id=?", (r.json()["id"],)).fetchone()[0])
    assert params["clips"][0]["framing"] == "left"
    worker.run_once(db)
    job = client.get(f"/jobs/{r.json()['id']}", headers=h).json()
    assert job["status"] == "done" and job["result"]["clips"][0]["framing"] == "left"
    bad = client.post(f"/jobs/{jid}/render", headers=h, json={"clips": [{"start": 0, "end": 4, "framing": "zoom"}]})
    assert bad.status_code == 422
