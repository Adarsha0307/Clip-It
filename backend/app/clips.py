"""CLIP mode: suggestions, transcript edits, render jobs, clip downloads. Owner-only (else 404)."""
import json
import os
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

from . import limits
from . import suggest as suggest_mod
from . import transcribe
from .db import db_dep
from .jobs import get_owned_job, job_dir, serialize
from .render import output_path
from .security import current_user, media_user

router = APIRouter()

MIN_RENDER_LEN, MAX_RENDER_LEN = 3.0, 60.0
TOLERANCE = 0.5  # seconds of slack for float rounding from the UI
MAX_WORD_CHARS = 60


def _done_transcript(conn: sqlite3.Connection, job_id: int, user_id: int) -> tuple[sqlite3.Row, dict]:
    job = get_owned_job(conn, job_id, user_id)
    path = job_dir(job_id) / "transcript.json"
    if job["kind"] != "transcribe" or job["status"] != "done" or not path.is_file():
        raise HTTPException(status.HTTP_409_CONFLICT, "Transcript not ready")
    return job, json.loads(path.read_text(encoding="utf-8"))


def _write_atomic(path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)  # a reader (render job) never sees a half-written file


# ---------------------------------------------------------------- suggestions

@router.post("/jobs/{job_id}/suggest")
def suggest_clips(job_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    """Synchronous (LLM ~10-60 s); sync def -> runs in the threadpool, not the event loop."""
    _, transcript = _done_transcript(conn, job_id, user["id"])
    res = suggest_mod.suggest(transcript)
    out = {"job_id": job_id, **res}
    _write_atomic(job_dir(job_id) / "suggestions.json", json.dumps(out, ensure_ascii=False, indent=1))
    return out


@router.get("/jobs/{job_id}/suggestions")
def get_suggestions(job_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    get_owned_job(conn, job_id, user["id"])
    path = job_dir(job_id) / "suggestions.json"
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No suggestions yet")
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- transcript edit

class SegmentEdit(BaseModel):
    id: int = Field(ge=0)
    words: list[str] = Field(max_length=2000)

    @field_validator("words")
    @classmethod
    def clean_words(cls, v: list[str]) -> list[str]:
        out = []
        for w in v:
            w = " ".join(w.split())  # collapse newlines/tabs
            if not w:
                raise ValueError("words cannot be empty")
            if len(w) > MAX_WORD_CHARS:
                raise ValueError(f"a word can be at most {MAX_WORD_CHARS} characters")
            out.append(w)
        return out


class TranscriptEdit(BaseModel):
    segments: list[SegmentEdit] = Field(min_length=1, max_length=5000)


def apply_word_edits(t: dict, body: TranscriptEdit) -> dict:
    """Shared by CLIP transcripts and CREATE captions: replace word texts line by line. The word count per
    line is fixed, so every word keeps its timestamp. Validates every line before changing anything."""
    segs = {s["id"]: s for s in t["segments"]}
    for e in body.segments:
        if e.id not in segs:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Line {e.id} does not exist")
        n = len(segs[e.id]["words"])
        if len(e.words) != n:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                f"Line {e.id} must keep exactly {n} words (got {len(e.words)})")
    for e in body.segments:
        seg = segs[e.id]
        for w, text in zip(seg["words"], e.words):
            w["w"] = text
        seg["text"] = " ".join(e.words)
    t["edited"] = True
    return t


def keep_original(path, orig) -> None:
    """Keep Whisper's original once, before the first edit."""
    if not orig.exists():
        orig.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")


@router.patch("/jobs/{job_id}/transcript")
def edit_transcript(job_id: int, body: TranscriptEdit, user=Depends(current_user),
                    conn: sqlite3.Connection = Depends(db_dep)):
    """Replace word texts line by line. Word count per line is fixed so every timestamp stays valid."""
    _, t = _done_transcript(conn, job_id, user["id"])
    d = job_dir(job_id)
    t = apply_word_edits(t, body)  # raises 422 before anything is written
    keep_original(d / "transcript.json", d / "transcript.orig.json")
    _write_atomic(d / "transcript.json", json.dumps(t, ensure_ascii=False, indent=1))
    _write_atomic(d / "transcript.srt", transcribe.to_srt(t))
    return t


# ---------------------------------------------------------------- render

class ClipIn(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    title: str = Field("", max_length=80)
    framing: Literal["fit", "left", "center", "right"] = "fit"  # fit = blurred background; others crop to fill


class RenderIn(BaseModel):
    clips: list[ClipIn] = Field(min_length=1, max_length=3)
    caption_script: Literal["original", "roman"] = "original"


@router.post("/jobs/{job_id}/render", status_code=201)
def create_render(job_id: int, body: RenderIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    job, _ = _done_transcript(conn, job_id, user["id"])
    params = json.loads(job["params"])
    duration = float(params.get("duration") or 0)
    clips = []
    for i, c in enumerate(body.clips, 1):
        length = c.end - c.start
        if not (MIN_RENDER_LEN - TOLERANCE <= length <= MAX_RENDER_LEN + TOLERANCE):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                f"Clip {i} must be {MIN_RENDER_LEN:g}-{MAX_RENDER_LEN:g} s long (is {length:.1f} s)")
        if c.end > duration + TOLERANCE:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Clip {i} ends after the video ({duration:.1f} s)")
        clips.append({"start": round(c.start, 3), "end": round(min(c.end, duration), 3), "title": c.title.strip(),
                      "framing": c.framing})
    rparams = {
        "source_name": params.get("source_name"), "source_path": params["source_path"],
        "duration": round(sum(c["end"] - c["start"] for c in clips), 2),
        "credits": 0,  # CLIP is billed per source minute at transcription; rendering is included
        "clips": clips, "caption_script": body.caption_script,
    }
    conn.execute("BEGIN IMMEDIATE")  # limit check + insert atomically
    try:
        limits.check_can_queue(conn, user["id"])
        rid = conn.execute("INSERT INTO jobs(user_id,mode,kind,params,parent_id) VALUES(?,'clip','render',?,?)",
                           (user["id"], json.dumps(rparams), job_id)).lastrowid
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return serialize(conn.execute("SELECT * FROM jobs WHERE id=?", (rid,)).fetchone())


# ---------------------------------------------------------------- download

@router.get("/jobs/{job_id}/clips/{n}")
def download_clip(job_id: int, n: int, download: bool = True, user=Depends(media_user),
                  conn: sqlite3.Connection = Depends(db_dep)):
    """n is 1-based. download=false serves inline (for <video> previews); Range requests supported."""
    job = get_owned_job(conn, job_id, user["id"])
    if job["kind"] not in ("render", "create_render", "create_auto") or job["status"] != "done":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Clip not found")
    clips = json.loads(job["result"]).get("clips", [])
    if not 1 <= n <= len(clips):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Clip not found")
    base = output_path(job_id, "").resolve()
    path = (base / clips[n - 1]["file"]).resolve()
    if base not in path.parents or not path.is_file():  # stored names only, never outside the job folder
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Clip file is gone (files are deleted after 48 h)")
    return FileResponse(path, media_type="video/mp4", filename=f"job{job_id}_clip{n}.mp4",
                        content_disposition_type="attachment" if download else "inline")
