"""Job endpoints: upload (creates a 'transcribe' job), list, get, transcript. Owner-only (else 404)."""
import json
import shutil
import sqlite3
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from . import credits, limits
from .config import get_settings
from .db import db_dep
from .media import MediaError, probe
from .security import current_user, media_user

router = APIRouter()

ALLOWED_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
CHUNK = 1024 * 1024
STILL_FPS = 5
PUBLIC_RESULT_KEYS = {"language", "duration", "word_count", "segment_count", "model", "device", "transcribe_seconds",
                      "caption_script", "translit_method", "render_seconds",
                      "attribution", "source", "voice", "warning", "cuts", "visuals_mode", "headlines",
                      "headline_method"}
PUBLIC_CLIP_KEYS = {"start", "end", "duration", "title", "encoder", "render_seconds", "size_bytes", "framing"}


def job_dir(job_id: int) -> Path:
    return get_settings().work_dir / f"job_{job_id}"


def serialize(row: sqlite3.Row) -> dict:
    params, result = json.loads(row["params"]), json.loads(row["result"])
    return {
        "id": row["id"],
        "mode": row["mode"],
        "kind": row["kind"],
        "status": row["status"],
        "progress": round(row["progress"], 1),
        "error": row["error"],
        "source_name": params.get("source_name"),
        "duration": params.get("duration"),
        "credits": params.get("credits"),
        "width": params.get("width"),
        "height": params.get("height"),
        "still_video": params.get("still_video", False),
        "parent_id": row["parent_id"],
        "result": _public_result(row["id"], result),
        "created_at": row["created_at"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
    }


def _public_result(job_id: int, result: dict) -> dict:
    """Never leak server paths: whitelisted keys only; clips get an API download URL instead of a file name."""
    out = {k: v for k, v in result.items() if k in PUBLIC_RESULT_KEYS}
    if isinstance(result.get("clips"), list):
        out["clips"] = [{**{k: v for k, v in c.items() if k in PUBLIC_CLIP_KEYS}, "url": f"/jobs/{job_id}/clips/{i}"}
                        for i, c in enumerate(result["clips"], 1)]
    return out


def get_owned_job(conn: sqlite3.Connection, job_id: int, user_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM jobs WHERE id=? AND user_id=?", (job_id, user_id)).fetchone()
    if row is None:  # wrong owner and missing look identical
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return row


@router.post("/jobs", status_code=201)
async def upload(
    request: Request,
    file: UploadFile = File(...),
    user=Depends(current_user),
    conn: sqlite3.Connection = Depends(db_dep),
):
    s = get_settings()
    limits.check_can_queue(conn, user["id"], upload=True)  # fail fast, before receiving a large file
    max_bytes = s.max_upload_mb * 1024 * 1024
    declared = int(request.headers.get("content-length") or 0)
    if declared > max_bytes + CHUNK:  # multipart overhead allowance
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"File larger than {s.max_upload_mb} MB")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unsupported file type. Allowed: {', '.join(sorted(ALLOWED_EXT))}")

    s.tmp_dir.mkdir(parents=True, exist_ok=True)
    part = s.tmp_dir / f"upload_{uuid.uuid4().hex}{ext}"  # client filename never touches the filesystem
    try:
        size = 0
        with part.open("wb") as out:
            while chunk := await file.read(CHUNK):
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"File larger than {s.max_upload_mb} MB")
                out.write(chunk)
        try:
            info = await run_in_threadpool(probe, part)  # don't block the event loop on ffprobe
        except MediaError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
        if not info.has_audio:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "The video has no audio track")
        if info.duration <= 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Could not read the video duration")
        if info.duration > s.max_video_minutes * 60:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Video longer than {s.max_video_minutes} minutes")

        cost = credits.clip_cost(info.duration)
        source_name = Path(file.filename or "video").name[:200]
        conn.execute("BEGIN IMMEDIATE")  # check + insert atomically so parallel uploads can't overspend
        try:
            limits.check_can_queue(conn, user["id"], upload=True)  # again, atomically with the insert
            have = credits.available(conn, user["id"])
            if have < cost:
                raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, f"Not enough credits: this video needs {cost}, you have {have}")
            params = {"source_name": source_name, "duration": round(info.duration, 2), "credits": cost,
                      "width": info.width, "height": info.height, "size_bytes": size,
                      # under 5 fps = a still picture or black screen (e.g. a voice note saved as .mp4)
                      "still_video": bool(info.fps is not None and info.fps < STILL_FPS)}
            job_id = conn.execute(
                "INSERT INTO jobs(user_id,mode,kind,params) VALUES(?,'clip','transcribe',?)",
                (user["id"], json.dumps(params)),
            ).lastrowid
            dest = s.raw_dir / f"job_{job_id}{ext}"
            s.raw_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(part, dest)
            params["source_path"] = str(dest)
            conn.execute("UPDATE jobs SET params=? WHERE id=?", (json.dumps(params), job_id))
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        part.unlink(missing_ok=True)
        await file.close()
    return serialize(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())


@router.get("/jobs")
def list_jobs(user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    rows = conn.execute("SELECT * FROM jobs WHERE user_id=? ORDER BY id DESC LIMIT 200", (user["id"],)).fetchall()
    return [serialize(r) for r in rows]


@router.get("/jobs/{job_id}")
def get_job(job_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    return serialize(get_owned_job(conn, job_id, user["id"]))


@router.get("/jobs/{job_id}/transcript")
def get_transcript(job_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    get_owned_job(conn, job_id, user["id"])
    path = job_dir(job_id) / "transcript.json"
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Transcript not ready")
    return json.loads(path.read_text(encoding="utf-8"))


@router.get("/jobs/{job_id}/transcript.srt")
def get_srt(job_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    get_owned_job(conn, job_id, user["id"])
    path = job_dir(job_id) / "transcript.srt"
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Transcript not ready")
    return FileResponse(path, media_type="application/x-subrip", filename=f"job_{job_id}.srt")


SOURCE_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm",
                ".mkv": "video/x-matroska", ".avi": "video/x-msvideo"}


@router.get("/jobs/{job_id}/source")
def get_source(job_id: int, user=Depends(media_user), conn: sqlite3.Connection = Depends(db_dep)):
    """The uploaded video, for previewing suggested clips in the browser (Range requests supported)."""
    job = get_owned_job(conn, job_id, user["id"])
    if job["kind"] != "transcribe":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No source video for this job")
    path = Path(json.loads(job["params"]).get("source_path", ""))
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source video is gone (files are deleted after 48 h)")
    return FileResponse(path, media_type=SOURCE_TYPES.get(path.suffix.lower(), "video/mp4"),
                        content_disposition_type="inline")
