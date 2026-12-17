"""Clip suggestions: LLM path (mocked), retry, heuristic fallback, constraints, endpoint."""
import pytest

from app import suggest
from conftest import synth_transcript

MIN, MAX = suggest.MIN_LEN, suggest.MAX_LEN


def _word_edges(t):
    ws = [w for s in t["segments"] for w in s["words"]]
    return {w["start"] for w in ws}, {w["end"] for w in ws}


def assert_valid(res, t, want=3):
    clips = res["clips"]
    assert len(clips) == want, res
    starts, ends = _word_edges(t)
    for c in clips:
        assert MIN - 1e-6 <= c["end"] - c["start"] <= MAX + 1e-6, c
        assert c["start"] in starts and c["end"] in ends, "not snapped to word boundaries"
        assert c["title"]
    for a, b in zip(clips, clips[1:]):
        assert a["end"] <= b["start"], "clips overlap or are unsorted"


# ---------------------------------------------------------------- heuristic

def test_heuristic_when_ollama_down(ollama_down):
    t = synth_transcript(300)
    res = suggest.suggest(t)
    assert res["method"] == "heuristic" and "Ollama request failed" in res["llm_error"]
    assert len(ollama_down) == 1  # unreachable: no pointless retry
    assert_valid(res, t)


def test_heuristic_prefers_hook_and_dense_speech(ollama_down):
    t = synth_transcript(240)
    # make the line around 120 s a question with a hook word, and slow down speech elsewhere
    seg = next(s for s in t["segments"] if s["start"] >= 120)
    seg["words"][0]["w"] = "kya"
    seg["words"][1]["w"] = "aapko?"
    res = suggest.suggest(t)
    assert any(c["start"] == seg["start"] for c in res["clips"]), res["clips"]


def test_short_video_returns_no_clips_with_note(ollama_down):
    res = suggest.suggest(synth_transcript(15))
    assert res["clips"] == [] and "Not enough speech" in res["note"]
    assert ollama_down == []  # LLM not even asked


def test_medium_video_returns_fewer_clips_with_note(ollama_down):
    t = synth_transcript(48)
    res = suggest.suggest(t)
    assert 1 <= len(res["clips"]) < 3 and "Only" in res["note"]
    assert_valid(res, t, want=len(res["clips"]))


def test_fit_window_extends_short_and_trims_long():
    ws = suggest.flat_words(synth_transcript(200))
    a, b = suggest.fit_window(ws, 0, 3)  # ~1.5 s -> extended
    assert MIN <= ws[b].end - ws[a].start <= MAX and ws[b].seg_end
    a, b = suggest.fit_window(ws, 0, len(ws) - 1)  # 200 s -> trimmed
    assert MIN <= ws[b].end - ws[a].start <= MAX


# ---------------------------------------------------------------- LLM (mocked)

def _lines(t, start_s, end_s):
    """Indices of the first/last transcript line inside [start_s, end_s]."""
    ids = [i for i, s in enumerate(t["segments"]) if s["start"] >= start_s and s["end"] <= end_s]
    return ids[0], ids[-1]


def test_llm_valid_reply_used(fake_llm):
    t = synth_transcript(300)
    picks = [_lines(t, 10, 45), _lines(t, 100, 140), _lines(t, 200, 250)]
    sent = fake_llm({"clips": [{"start_line": a, "end_line": b, "title": f"Title {i}", "reason": "r"}
                               for i, (a, b) in enumerate(picks)]})
    res = suggest.suggest(t)
    assert res["method"] == "llm" and len(sent) == 1
    assert [c["title"] for c in res["clips"]] == ["Title 0", "Title 1", "Title 2"]
    assert_valid(res, t)
    p = sent[0]
    assert p["format"] == "json" and p["keep_alive"] == "30s" and p["stream"] is False
    assert "word0" in p["messages"][1]["content"]  # only text is sent


def test_llm_invalid_json_retried_once_then_heuristic(fake_llm):
    t = synth_transcript(300)
    sent = fake_llm("not json at all", "{still broken")
    res = suggest.suggest(t)
    assert len(sent) == 2 and res["method"] == "heuristic" and "invalid JSON twice" in res["llm_error"]
    assert "invalid" in sent[1]["messages"][-1]["content"]  # retry tells the model what went wrong
    assert_valid(res, t)


def test_llm_invalid_then_valid(fake_llm):
    t = synth_transcript(300)
    a, b = _lines(t, 10, 45)
    sent = fake_llm('{"clips": "nope"}', {"clips": [{"start_line": a, "end_line": b, "title": "Ok", "reason": ""}]})
    res = suggest.suggest(t)
    assert len(sent) == 2 and res["method"] == "llm+heuristic"  # 1 from LLM, 2 filled by heuristic
    assert_valid(res, t)
    assert any(c["title"] == "Ok" for c in res["clips"])


def test_llm_bad_picks_are_repaired_or_dropped(fake_llm):
    t = synth_transcript(300)
    a, b = _lines(t, 10, 45)
    fake_llm({"clips": [
        {"start_line": a, "end_line": b, "title": "Good"},
        {"start_line": a + 1, "end_line": b + 1, "title": "Overlaps"},   # dropped
        {"start_line": 9999, "end_line": 10000, "title": "Hallucinated"},  # dropped
        {"start_line": 30, "end_line": 30, "title": "Too short"},          # one ~6 s line -> extended to >= 20 s
    ]})
    res = suggest.suggest(t)
    titles = [c["title"] for c in res["clips"]]
    assert "Good" in titles and "Too short" in titles
    assert "Overlaps" not in titles and "Hallucinated" not in titles
    assert_valid(res, t)


def test_long_transcript_prompt_stays_within_budget(fake_llm):
    t = synth_transcript(3600, wps=3.0)  # 60 min
    sent = fake_llm("x", "x")
    suggest.suggest(t)
    prompt = sent[0]["messages"][1]["content"]
    assert len(prompt) < suggest.PROMPT_CHAR_BUDGET * 1.6
    assert sent[0]["options"]["num_ctx"] >= 8192


# ---------------------------------------------------------------- endpoint

def test_suggest_endpoint_saves_and_returns(client, signup, transcribed_job, ollama_down):
    h = signup()
    jid = transcribed_job(h, seconds=90)
    r = client.post(f"/jobs/{jid}/suggest", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["method"] == "heuristic" and len(body["clips"]) == 3
    assert client.get(f"/jobs/{jid}/suggestions", headers=h).json() == body


def test_suggest_wrong_owner_404(client, signup, transcribed_job, ollama_down):
    jid = transcribed_job(signup())
    other = signup()
    assert client.post(f"/jobs/{jid}/suggest", headers=other).status_code == 404
    assert client.get(f"/jobs/{jid}/suggestions", headers=other).status_code == 404


def test_suggest_before_transcript_ready_409(client, signup, make_video):
    h = signup()
    with open(make_video(2), "rb") as f:
        jid = client.post("/jobs", headers=h, files={"file": ("a.mp4", f, "video/mp4")}).json()["id"]
    assert client.post(f"/jobs/{jid}/suggest", headers=h).status_code == 409
    assert client.get(f"/jobs/{jid}/suggestions", headers=h).status_code == 404


def test_suggest_requires_auth(client):
    assert client.post("/jobs/1/suggest").status_code == 401


# ---------------------------------------------------------------- real LLM

@pytest.mark.ollama
def test_real_ollama_suggestions():
    import time

    t = synth_transcript(240)
    for i, s in enumerate(t["segments"]):  # give it real text to judge
        s["text"] = f"Point number {i}: aaj hum baat karenge ki YouTube pe grow kaise karein, tip {i}."
    t0 = time.monotonic()
    res = suggest.suggest(t)
    print(f"\n  method={res['method']} in {time.monotonic() - t0:.1f}s  titles={[c['title'] for c in res['clips']]}"
          + (f"  llm_error={res.get('llm_error')}" if res.get("llm_error") else ""))
    assert res["method"] in ("llm", "llm+heuristic"), res.get("llm_error")
    assert_valid(res, t)


def test_heuristic_fits_three_clips_when_room_is_tight(ollama_down):
    """Bug: greedy best-score picking chose two ~31 s clips on a 90 s video and left no room for a
    third, although 3 x 20 s fit. Selection now maximises the clip count first (interval DP)."""
    t = synth_transcript(90)
    res = suggest.suggest(t)
    assert_valid(res, t, want=3)


def test_heuristic_is_fast_on_a_60_minute_transcript(ollama_down):
    import time

    t = synth_transcript(3600, wps=3.0)
    t0 = time.monotonic()
    res = suggest.suggest(t)
    assert time.monotonic() - t0 < 5, "heuristic too slow for a max-length video"
    assert_valid(res, t)


def test_context_sized_to_prompt():
    """Bug: a fixed 16k num_ctx next to Whisper overflowed 6 GB VRAM; Ollama spilled to CPU (21 s -> 81 s)."""
    from app.llm import fit_ctx

    assert fit_ctx("x" * 1000) == 2048
    assert fit_ctx("x" * 9000) == 6144
    assert fit_ctx("x" * 100_000) == 16384


def test_retry_gets_bigger_context_when_needed(fake_llm):
    t = synth_transcript(300)
    sent = fake_llm("x" * 9000, "x")
    suggest.suggest(t)
    assert sent[1]["options"]["num_ctx"] >= sent[0]["options"]["num_ctx"]


def test_ollama_http_error_counts_as_a_retryable_attempt(monkeypatch):
    """Bug: an Ollama HTTP 500 mid-run was reported as 'Ollama is not running' and not retried."""
    import httpx

    from app import llm

    calls = []

    def flaky(payload, timeout):
        calls.append(1)
        if len(calls) == 1:
            req = httpx.Request("POST", "http://localhost:11434/api/chat")
            raise httpx.HTTPStatusError("boom", request=req, response=httpx.Response(500, request=req))
        return {"message": {"content": '{"ok": 1}'}}

    monkeypatch.setattr(llm, "_post", flaky)
    assert llm.chat_json("s", "u", lambda o: o["ok"]) == 1 and len(calls) == 2


def _punctuated(lines):
    """Transcript from (text, start) lines; words 0.3 s apart, punctuation kept on the words."""
    segs = []
    for i, (text, t) in enumerate(lines):
        words = [{"w": w, "start": round(t + k * 0.3, 2), "end": round(t + k * 0.3 + 0.25, 2)} for k, w in enumerate(text.split())]
        segs.append({"id": i, "start": words[0]["start"], "end": words[-1]["end"], "text": text, "words": words})
    return {"segments": segs}


def test_clip_start_moves_from_mid_sentence_to_sentence_start():
    """Bug: a clip opened on 'the shh button? None. Okay...' - the tail of the previous sentence - because
    Whisper's line breaks fall mid-sentence. Starts now move to the nearest real sentence start."""
    lines = [("So I asked her what about the shh", 0.0), ("button? None. Okay, it's off.", 2.5),
             ("Scenario one, your phone is in another room.", 5.0)]
    lines += [(f"This is sentence number {i} and it keeps going.", 8.0 + i * 3.0) for i in range(30)]
    ws = suggest.flat_words(_punctuated(lines))
    seg1_start = next(i for i, w in enumerate(ws) if w.text == "button?")
    a, b = suggest.fit_window(ws, seg1_start, seg1_start + 60)
    assert ws[a].text == "None."  # first real sentence start after the tail 'button?'
    assert ws[b].sent_end and suggest.MIN_LEN <= ws[b].end - ws[a].start <= suggest.MAX_LEN


def test_unpunctuated_transcripts_still_use_line_starts():
    t = synth_transcript(200)  # no punctuation at all (typical Hindi output)
    ws = suggest.flat_words(t)
    starts = {s["words"][0]["start"] for s in t["segments"]}
    assert all(ws[i].start in starts for i in range(len(ws)) if ws[i].sent_start)
    assert sum(w.sent_start for w in ws) == len(t["segments"])
