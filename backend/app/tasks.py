"""Worker job handlers. Each takes (conn, job_row) and returns the result dict, or raises a readable error."""
import json
import sqlite3
import time
from pathlib import Path

from . import credits, render, transcribe, translit
from .jobs import job_dir
from .media import extract_wav


def set_progress(conn: sqlite3.Connection, job_id: int, pct: float) -> None:
    conn.execute(
        "UPDATE jobs SET progress=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
        (round(max(0.0, min(100.0, pct)), 1), job_id),
    )


class _Throttle:
    """Write progress at most once a second (or on +2%) so SQLite isn't hammered."""

    def __init__(self, conn, job_id, lo, hi):
        self.conn, self.job_id, self.lo, self.hi = conn, job_id, lo, hi
        self.last_t, self.last_p = 0.0, -1.0

    def __call__(self, frac: float) -> None:
        pct = self.lo + (self.hi - self.lo) * frac
        now = time.monotonic()
        if now - self.last_t >= 1.0 or pct - self.last_p >= 2:
            set_progress(self.conn, self.job_id, pct)
            self.last_t, self.last_p = now, pct


def transcribe_job(conn: sqlite3.Connection, job: sqlite3.Row) -> dict:
    params = json.loads(job["params"])
    src = Path(params.get("source_path", ""))
    if not src.is_file():
        raise RuntimeError("Source video is missing on the server")
    d = job_dir(job["id"])
    d.mkdir(parents=True, exist_ok=True)
    wav = d / "audio.wav"

    set_progress(conn, job["id"], 2)
    extract_wav(src, wav)
    set_progress(conn, job["id"], 5)
    try:
        t = transcribe.transcribe(wav, on_progress=_Throttle(conn, job["id"], 5, 95))
    finally:
        wav.unlink(missing_ok=True)  # only needed for Whisper; source video stays for rendering

    words = sum(len(s["words"]) for s in t["segments"])
    if words == 0:
        raise RuntimeError("No speech detected in this video")
    (d / "transcript.json").write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")
    (d / "transcript.srt").write_text(transcribe.to_srt(t), encoding="utf-8")

    credits.charge_job(conn, job["user_id"], job["id"], int(params["credits"]))  # only on success, once
    return {
        "language": t["language"], "duration": t["duration"], "word_count": words,
        "segment_count": len(t["segments"]), "model": t["model"], "device": t["device"],
        "transcribe_seconds": t["transcribe_seconds"],
        "transcript_path": str(d / "transcript.json"),
    }


def render_job(conn: sqlite3.Connection, job: sqlite3.Row) -> dict:
    """Render 1-3 captioned vertical clips from a transcribed job (current, possibly edited, transcript)."""
    params = json.loads(job["params"])
    src = Path(params.get("source_path", ""))
    if not src.is_file():
        raise RuntimeError("Source video is missing on the server (files are deleted after 48 h)")
    tpath = job_dir(job["parent_id"]) / "transcript.json"
    if not tpath.is_file():
        raise RuntimeError("Transcript is missing on the server")
    words = render.words_from_transcript(json.loads(tpath.read_text(encoding="utf-8")))
    clips = params["clips"]

    translit_method = None
    if params.get("caption_script") == "roman":
        used = [i for i, w in enumerate(words) if any(w.end > c["start"] and w.start < c["end"] for c in clips)]
        set_progress(conn, job["id"], 1)
        roman, translit_method = translit.to_roman([words[i].text for i in used])
        for i, r in zip(used, roman):  # same count, same order -> timestamps untouched
            words[i] = render.Word(r, words[i].start, words[i].end)

    lo, span = 5.0, 95.0 / len(clips)
    out, t0 = [], time.monotonic()
    for n, c in enumerate(clips, 1):
        res = render.render_clip(src, words, c["start"], c["end"], render.output_path(job["id"], f"clip_{n}.mp4"),
                                 on_progress=_Throttle(conn, job["id"], lo + span * (n - 1), lo + span * n))
        out.append({**c, "duration": round(c["end"] - c["start"], 2), "file": res.path.name,
                    "encoder": res.encoder, "render_seconds": res.seconds, "size_bytes": res.path.stat().st_size,
                    **({"fallback_reason": res.fallback_reason} if res.fallback_reason else {})})
    return {"clips": out, "caption_script": params.get("caption_script", "original"),
            "translit_method": translit_method, "render_seconds": round(time.monotonic() - t0, 2)}


# ---------------------------------------------------------------- CREATE mode

def _script_text(project_id: int) -> str:
    p = job_dir(project_id) / "script.json"
    if not p.is_file():
        return ""
    sc = json.loads(p.read_text(encoding="utf-8"))
    return " ".join([sc.get("hook", ""), *sc.get("lines", []), sc.get("cta", "")]).strip()


def create_voice_job(conn: sqlite3.Connection, job: sqlite3.Row) -> dict:
    """Own recording or Kokoro TTS -> loudness-normalised voice WAV -> Whisper word timestamps."""
    from .config import get_settings
    from .media import extract_wav, normalize_voice, probe
    from . import tts

    params = json.loads(job["params"])
    pid, jid = job["parent_id"], job["id"]
    d = job_dir(pid)
    script = _script_text(pid)
    extra: dict = {"source": params["mode"]}
    set_progress(conn, jid, 2)
    if params["mode"] == "tts":
        if not script:
            raise RuntimeError("The project has no script to read")
        raw = d / f"voice_tts_{jid}.wav"
        info = tts.synthesize(script, raw, voice=params.get("voice"))
        extra.update(voice=info["voice"], tts_lang=info["lang"], tts_input=info["input_script"],
                     synth_seconds=info["synth_seconds"], warning=info["warning"])
    else:
        raw = Path(params["input_path"])
        if not raw.is_file():
            raise RuntimeError("The uploaded recording is missing on the server")
    set_progress(conn, jid, 30)
    voice = d / f"voice_{jid}.wav"
    normalize_voice(raw, voice)
    duration = probe(voice).duration
    limit = get_settings().max_voice_seconds
    if duration < 1.0:
        raise RuntimeError("The voice is empty after removing silence")
    if duration > limit + 1:
        raise RuntimeError(f"The voice is {duration:.0f} s long; a Short can be at most {limit} s")
    w16 = d / f"voice_{jid}_16k.wav"
    extract_wav(voice, w16)
    set_progress(conn, jid, 40)
    try:
        t = transcribe.transcribe(w16, on_progress=_Throttle(conn, jid, 40, 98), initial_prompt=script[:800] or None)
    finally:
        w16.unlink(missing_ok=True)
    words = sum(len(s["words"]) for s in t["segments"])
    if words == 0:
        raise RuntimeError("No speech detected in the voice recording")
    (d / f"voice_{jid}.json").write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"duration": round(duration, 2), "word_count": words, **extra}


def create_render_job(conn: sqlite3.Connection, job: sqlite3.Row) -> dict:
    """Visuals + voice + shared caption engine -> one 1080x1920 Short. Charges credits on success only."""
    params = json.loads(job["params"])
    pid, jid = job["parent_id"], job["id"]
    d = job_dir(pid)
    vj = params["voice_job_id"]
    voice, tpath = d / f"voice_{vj}.wav", d / f"voice_{vj}.json"
    if not voice.is_file() or not tpath.is_file():
        raise RuntimeError("The voice track is missing on the server (files are deleted after 48 h)")
    t = json.loads(tpath.read_text(encoding="utf-8"))
    words = render.words_from_transcript(t)
    from .media import probe
    duration = probe(voice).duration

    translit_method = None
    if params.get("caption_script") == "roman":
        set_progress(conn, jid, 1)
        roman, translit_method = translit.to_roman([w.text for w in words])
        words = [render.Word(r, w.start, w.end) for r, w in zip(roman, words)]

    segs = t["segments"]
    boundaries = [(a["end"] + b["start"]) / 2 for a, b in zip(segs, segs[1:])]  # pauses between lines
    visuals = [render.Visual(d / v["file"], v["width"], v["height"]) for v in params["visuals"]]
    set_progress(conn, jid, 5)
    res, pieces = render.render_short(visuals, voice, duration, words, boundaries,
                                      render.output_path(jid, "short.mp4"),
                                      on_progress=_Throttle(conn, jid, 5, 99))
    credits.charge_job(conn, job["user_id"], jid, int(params["credits"]))  # only on success, once
    attribution = [v["attribution"] for v in params["visuals"] if v.get("attribution")]
    return {
        "clips": [{"file": res.path.name, "start": 0.0, "end": round(duration, 2), "duration": round(duration, 2),
                   "title": params.get("source_name", ""), "encoder": res.encoder, "render_seconds": res.seconds,
                   "size_bytes": res.path.stat().st_size,
                   **({"fallback_reason": res.fallback_reason} if res.fallback_reason else {})}],
        "caption_script": params.get("caption_script"), "translit_method": translit_method,
        "render_seconds": res.seconds, "attribution": attribution,
        "cuts": [{"start": a, "end": b} for a, b in pieces],
    }
