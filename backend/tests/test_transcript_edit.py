"""PATCH /jobs/{id}/transcript: word texts only, word count per line fixed, owner-only."""
import json

from app.jobs import job_dir


def _t(client, h, jid):
    return client.get(f"/jobs/{jid}/transcript", headers=h).json()


def test_edit_words_keeps_timestamps_and_updates_srt(client, signup, transcribed_job):
    h = signup()
    jid = transcribed_job(h, seconds=30)
    before = _t(client, h, jid)
    seg = before["segments"][1]
    new = [f"नया{i}" for i in range(len(seg["words"]))]
    r = client.patch(f"/jobs/{jid}/transcript", headers=h, json={"segments": [{"id": 1, "words": new}]})
    assert r.status_code == 200, r.text
    after = _t(client, h, jid)
    s2 = after["segments"][1]
    assert [w["w"] for w in s2["words"]] == new and s2["text"] == " ".join(new)
    assert [(w["start"], w["end"]) for w in s2["words"]] == [(w["start"], w["end"]) for w in seg["words"]]
    assert after["segments"][0] == before["segments"][0]  # other lines untouched
    assert after["edited"] is True
    assert "नया0" in (job_dir(jid) / "transcript.srt").read_text(encoding="utf-8")
    orig = json.loads((job_dir(jid) / "transcript.orig.json").read_text(encoding="utf-8"))
    assert orig["segments"][1]["words"][0]["w"] == seg["words"][0]["w"]  # Whisper original kept


def test_whitespace_is_collapsed(client, signup, transcribed_job):
    h = signup()
    jid = transcribed_job(h, seconds=30)
    n = len(_t(client, h, jid)["segments"][0]["words"])
    words = ["  hello\n"] + ["x"] * (n - 1)
    assert client.patch(f"/jobs/{jid}/transcript", headers=h, json={"segments": [{"id": 0, "words": words}]}).status_code == 200
    assert _t(client, h, jid)["segments"][0]["words"][0]["w"] == "hello"


def test_word_count_change_rejected_and_nothing_written(client, signup, transcribed_job):
    h = signup()
    jid = transcribed_job(h, seconds=30)
    before = _t(client, h, jid)
    n = len(before["segments"][0]["words"])
    good = {"id": 1, "words": ["ok"] * len(before["segments"][1]["words"])}
    r = client.patch(f"/jobs/{jid}/transcript", headers=h,
                     json={"segments": [good, {"id": 0, "words": ["only", "two"]}]})
    assert r.status_code == 422 and f"exactly {n} words" in r.json()["detail"]
    assert _t(client, h, jid) == before  # all-or-nothing
    assert not (job_dir(jid) / "transcript.orig.json").exists()


def test_unknown_line_and_empty_word_rejected(client, signup, transcribed_job):
    h = signup()
    jid = transcribed_job(h, seconds=30)
    r = client.patch(f"/jobs/{jid}/transcript", headers=h, json={"segments": [{"id": 999, "words": ["a"]}]})
    assert r.status_code == 422 and "does not exist" in r.json()["detail"]
    n = len(_t(client, h, jid)["segments"][0]["words"])
    r = client.patch(f"/jobs/{jid}/transcript", headers=h, json={"segments": [{"id": 0, "words": ["  "] * n}]})
    assert r.status_code == 422
    r = client.patch(f"/jobs/{jid}/transcript", headers=h, json={"segments": [{"id": 0, "words": ["x" * 61] * n}]})
    assert r.status_code == 422
    assert client.patch(f"/jobs/{jid}/transcript", headers=h, json={"segments": []}).status_code == 422


def test_edit_wrong_owner_404(client, signup, transcribed_job):
    jid = transcribed_job(signup(), seconds=30)
    r = client.patch(f"/jobs/{jid}/transcript", headers=signup(), json={"segments": [{"id": 0, "words": ["a"]}]})
    assert r.status_code == 404


def test_edit_before_transcript_ready_409(client, signup, make_video):
    h = signup()
    with open(make_video(2), "rb") as f:
        jid = client.post("/jobs", headers=h, files={"file": ("a.mp4", f, "video/mp4")}).json()["id"]
    r = client.patch(f"/jobs/{jid}/transcript", headers=h, json={"segments": [{"id": 0, "words": ["a"]}]})
    assert r.status_code == 409
