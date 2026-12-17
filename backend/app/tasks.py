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
                                 framing=c.get("framing", "fit"),  # jobs queued before this field existed: fit
                                 on_progress=_Throttle(conn, job["id"], lo + span * (n - 1), lo + span * n))
        out.append({**c, "duration": round(c["end"] - c["start"], 2), "file": res.path.name,
                    "encoder": res.encoder, "render_seconds": res.seconds, "size_bytes": res.path.stat().st_size,
                    **({"fallback_reason": res.fallback_reason} if res.fallback_reason else {})})
    return {"clips": out, "caption_script": params.get("caption_script", "original"),
            "translit_method": translit_method, "render_seconds": round(time.monotonic() - t0, 2)}


# ---------------------------------------------------------------- CREATE mode

def _script_lines(project_id: int) -> list[str]:
    """[hook, *lines, cta] without empties: the order the Short speaks them in."""
    p = job_dir(project_id) / "script.json"
    if not p.is_file():
        return []
    sc = json.loads(p.read_text(encoding="utf-8"))
    return [x.strip() for x in [sc.get("hook", ""), *sc.get("lines", []), sc.get("cta", "")] if x and x.strip()]


def _script_text(project_id: int) -> str:
    return " ".join(_script_lines(project_id))


class _Span:
    """Map a step's own 0-100 progress into [lo, hi] of the job's bar (an auto job runs several steps)."""

    def __init__(self, conn, job_id, lo, hi):
        self.conn, self.job_id, self.lo, self.hi = conn, job_id, lo, hi

    def at(self, pct: float) -> None:
        set_progress(self.conn, self.job_id, self.lo + (self.hi - self.lo) * pct / 100)

    def throttle(self, a: float, b: float) -> "_Throttle":
        return _Throttle(self.conn, self.job_id, self.lo + (self.hi - self.lo) * a / 100,
                         self.lo + (self.hi - self.lo) * b / 100)


def make_voice(conn, jid: int, pid: int, mode: str, *, input_path: str | None = None, voice: str | None = None,
               span: "_Span") -> dict:
    """Own recording or Kokoro TTS -> loudness-normalised voice_<jid>.wav -> Whisper words voice_<jid>.json."""
    from . import tts
    from .config import get_settings
    from .media import extract_wav, normalize_voice, probe

    d = job_dir(pid)
    lines = _script_lines(pid)
    script = " ".join(lines)
    extra: dict = {"source": mode}
    span.at(2)
    if mode == "tts":
        if not lines:
            raise RuntimeError("The project has no script to read")
        raw = d / f"voice_tts_{jid}.wav"
        info = tts.synthesize(lines, raw, voice=voice)  # line by line, with a pause between lines
        extra.update(voice=info["voice"], tts_lang=info["lang"], tts_input=info["input_script"],
                     synth_seconds=info["synth_seconds"], warning=info["warning"])
    else:
        raw = Path(input_path or "")
        if not raw.is_file():
            raise RuntimeError("The uploaded recording is missing on the server")
    span.at(30)
    out = d / f"voice_{jid}.wav"
    normalize_voice(raw, out)
    duration = probe(out).duration
    limit = get_settings().max_voice_seconds
    if duration < 1.0:
        raise RuntimeError("The voice is empty after removing silence")
    if duration > limit + 1:
        raise RuntimeError(f"The voice is {duration:.0f} s long; a Short can be at most {limit} s")
    w16 = d / f"voice_{jid}_16k.wav"
    extract_wav(out, w16)
    span.at(40)
    try:
        t = transcribe.transcribe(w16, on_progress=span.throttle(40, 98), initial_prompt=script[:800] or None)
    finally:
        w16.unlink(missing_ok=True)
    words = sum(len(s["words"]) for s in t["segments"])
    if words == 0:
        raise RuntimeError("No speech detected in the voice recording")
    (d / f"voice_{jid}.json").write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"duration": round(duration, 2), "word_count": words, **extra}


def make_short(conn, jid: int, pid: int, *, voice_job_id: int, visuals: list[dict], caption_script: str | None,
               title: str, span: "_Span") -> dict:
    """Visuals (own clips, or automatic title graphics when there are none) + voice + captions -> short.mp4."""
    from . import motion
    from .media import probe

    d = job_dir(pid)
    voice, tpath = d / f"voice_{voice_job_id}.wav", d / f"voice_{voice_job_id}.json"
    if not voice.is_file() or not tpath.is_file():
        raise RuntimeError("The voice track is missing on the server (files are deleted after 48 h)")
    t = json.loads(tpath.read_text(encoding="utf-8"))
    words = render.words_from_transcript(t)
    duration = probe(voice).duration
    extra: dict = {}

    if visuals:
        clips = [render.Visual(d / v["file"], v["width"], v["height"]) for v in visuals]
        segs = t["segments"]
        boundaries = [(a["end"] + b["start"]) / 2 for a, b in zip(segs, segs[1:])]  # pauses between lines
        extra["visuals_mode"] = "own"
    else:  # nothing uploaded: animate the script, one title scene per line, timed to this voice
        lines = _script_lines(pid) or [title]
        span.at(2)
        heads, method = motion.headlines(lines)
        times = motion.line_times(lines, words, duration)
        span.at(10)
        auto = motion.render_motion(lines, heads, times, render.output_path(jid, "graphics.mp4"))
        clips, boundaries = [render.Visual(auto, motion.W, motion.H)], []
        extra.update(visuals_mode="auto", headlines=heads, headline_method=method)
    span.at(30)

    translit_method = None
    if caption_script == "roman":
        roman, translit_method = translit.to_roman([w.text for w in words])
        words = [render.Word(r, w.start, w.end) for r, w in zip(roman, words)]
    span.at(35)
    res, pieces = render.render_short(clips, voice, duration, words, boundaries, render.output_path(jid, "short.mp4"),
                                      on_progress=span.throttle(35, 99))
    attribution = [v["attribution"] for v in visuals if v.get("attribution")]
    return {
        "clips": [{"file": res.path.name, "start": 0.0, "end": round(duration, 2), "duration": round(duration, 2),
                   "title": title, "encoder": res.encoder, "render_seconds": res.seconds,
                   "size_bytes": res.path.stat().st_size,
                   **({"fallback_reason": res.fallback_reason} if res.fallback_reason else {})}],
        "caption_script": caption_script, "translit_method": translit_method,
        "render_seconds": res.seconds, "attribution": attribution,
        "cuts": [{"start": a, "end": b} for a, b in pieces], **extra,
    }


def create_voice_job(conn: sqlite3.Connection, job: sqlite3.Row) -> dict:
    params = json.loads(job["params"])
    return make_voice(conn, job["id"], job["parent_id"], params["mode"], input_path=params.get("input_path"),
                      voice=params.get("voice"), span=_Span(conn, job["id"], 0, 100))


def create_render_job(conn: sqlite3.Connection, job: sqlite3.Row) -> dict:
    """Charges credits on success only."""
    params = json.loads(job["params"])
    res = make_short(conn, job["id"], job["parent_id"], voice_job_id=params["voice_job_id"],
                     visuals=params["visuals"], caption_script=params.get("caption_script"),
                     title=params.get("source_name", ""), span=_Span(conn, job["id"], 0, 100))
    credits.charge_job(conn, job["user_id"], job["id"], int(params["credits"]))  # only on success, once
    return res


def create_auto_job(conn: sqlite3.Connection, job: sqlite3.Row) -> dict:
    """The one-click path: AI voice from the script -> graphics (or the user's clips) -> captions -> Short.
    The voice is stored under this job's id, so it becomes the project's current voice for later edits."""
    params = json.loads(job["params"])
    jid, pid = job["id"], job["parent_id"]
    v = make_voice(conn, jid, pid, "tts", voice=params.get("voice"), span=_Span(conn, jid, 0, 40))
    visuals = json.loads((job_dir(pid) / "visuals.json").read_text(encoding="utf-8")) \
        if (job_dir(pid) / "visuals.json").is_file() else []
    res = make_short(conn, jid, pid, voice_job_id=jid, visuals=visuals, caption_script=params.get("caption_script"),
                     title=params.get("source_name", ""), span=_Span(conn, jid, 40, 100))
    credits.charge_job(conn, job["user_id"], jid, int(params["credits"]))  # only on success, once
    return {**res, **v}  # voice fields (duration, source, voice, warning) at the top, like a voice job
