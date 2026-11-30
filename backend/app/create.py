"""CREATE mode: topic -> AI script -> voice (own recording or Kokoro) -> visuals (uploads or Pexels) -> Short.

A CREATE project is a jobs row (mode='create', kind='create_script', status='done'); its files live in
work/job_<id>/. Voice and render steps are child jobs (create_voice / create_render) run by the worker.
Owner-only everywhere (wrong owner = 404).
"""
import json
import re
import shutil
import unicodedata
import sqlite3
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

from . import credits, llm, pexels, tts
from .config import get_settings
from .db import db_dep
from .jobs import ALLOWED_EXT as VIDEO_EXT
from .jobs import CHUNK, get_owned_job, job_dir, serialize
from .media import MediaError, probe
from .security import current_user, media_user

router = APIRouter()

VOICE_EXT = {".webm", ".mp3", ".wav", ".m4a", ".ogg", ".mp4"}  # .webm = Chrome MediaRecorder, .mp4/.m4a = Safari
MAX_VOICE_MB = 25
WORDS_PER_MINUTE = 150  # 150 words max for a 60 s Short
DEVA = re.compile(r"[ऀ-ॿ]")
Tone = Literal["informative", "funny", "motivational", "storytelling", "dramatic", "casual"]


# ---------------------------------------------------------------- script model + rules

def max_words(length_seconds: int) -> int:
    return round(WORDS_PER_MINUTE * length_seconds / 60)


def _wc(s: str) -> int:
    return len(s.split())


# very common Roman-Hindi function words; real Hinglish has plenty, English text has almost none
HINDI_WORDS = set("""hai hain ho tha thi the ka ki ke ko se mein me par aur ya bhi toh to nahi nahin na kya kyun
kaise kab kaun yeh ye woh wo is us iss uss aap tum hum main mera meri mere tera apna apni apne karo karna kar
karte karta karti raha rahi rahe hota hoti hote ho jata jati jaate hoga hogi sab kuch bahut bas ab abhi phir
jab tab agar lekin matlab yaar doston dosto chahiye sakte sakta sakti wala wali wale liye diya liya gaya""".split())
MIN_HINDI_RATIO = 0.12


def hindi_ratio(text: str) -> float:
    words = [re.sub(r"[^a-z]", "", w.lower()) for w in text.split()]
    words = [w for w in words if w]
    return sum(w in HINDI_WORDS for w in words) / max(1, len(words))


PACKED = re.compile(r"[\"”]\s*,\s*[\"“]")  # '..., "' -> the model stuffed several lines into one
STRAY = set('"{}[]“”')


def _no_symbols(s: str) -> str:
    """Drop emoji/pictographs (no glyph in the caption fonts, TTS reads them oddly) and stray JSON punctuation."""
    keep = (ch for ch in s if unicodedata.category(ch) not in ("So", "Cs", "Co", "Cf")  # Cf: zero-width joiners
            and not "︀" <= ch <= "️" and ch not in STRAY)  # emoji variation selectors
    return " ".join("".join(keep).split())


class Script(BaseModel):
    hook: str = Field(min_length=1, max_length=300)
    lines: list[str] = Field(min_length=1, max_length=15)
    cta: str = Field("", max_length=300)

    @field_validator("hook", "cta")
    @classmethod
    def _clean(cls, v: str) -> str:
        return _no_symbols(v)

    @field_validator("lines")
    @classmethod
    def _clean_lines(cls, v: list[str]) -> list[str]:
        out = [_no_symbols(x) for x in v]
        if any(not x or len(x) > 300 for x in out):
            raise ValueError("each line must be 1-300 characters")
        return out

    def words(self) -> int:
        return _wc(self.hook) + sum(_wc(x) for x in self.lines) + _wc(self.cta)

    def text(self) -> str:
        return " ".join([self.hook, *self.lines, self.cta]).strip()


def check_script(sc: Script, length_seconds: int, *, generated: bool) -> None:
    """Shared limits. Generated scripts are held to the full brief; user edits only to hard limits."""
    limit = max_words(length_seconds)
    if sc.words() > limit:
        raise ValueError(f"script has {sc.words()} words; max {limit} for {length_seconds} s")
    if _wc(sc.hook) > 12:
        raise ValueError("hook must be at most 12 words so it lands in the first 3 seconds")
    if generated:
        if sc.words() < limit * 0.5:
            raise ValueError(f"script has only {sc.words()} words; aim for {int(limit * 0.7)}-{limit}")
        if DEVA.search(sc.text()):
            raise ValueError("write Hindi words in Roman letters, not Devanagari")
        if hindi_ratio(sc.text()) < MIN_HINDI_RATIO:
            raise ValueError("this is English; write Hinglish - mostly Hindi sentences (hai, ka, ki, mein, aur, "
                             "karo...) with some English words")
        if not sc.cta:
            raise ValueError("cta must not be empty")


SYSTEM = (
    "You write viral YouTube Shorts scripts in Hinglish: Hindi and English mixed the way young Indian "
    "creators speak, written ONLY in Roman (Latin) letters, never Devanagari. The first line is a hook "
    "that grabs attention within 3 seconds (a bold claim, a question or a surprising fact). Lines are "
    "short and punchy, one idea each, easy to say aloud. End with a short call to action. Reply with JSON only."
)


def _script_plan(length_seconds: int) -> tuple[int, int]:
    """(number of lines, target words per line). Small local models ignore a total word count but follow
    a per-line count, so the brief is expressed that way (aiming at ~80% of the word limit)."""
    body = max_words(length_seconds) * 0.8 - 16  # minus hook + cta
    n = max(4, min(10, round(body / 12)))
    return n, round(body / n)


def _script_prompt(topic: str, tone: str, length_seconds: int) -> str:
    n, per = _script_plan(length_seconds)
    limit = max_words(length_seconds)
    return "\n".join([
        f"Topic: {topic}",
        f"Tone: {tone}",
        f"Spoken length: {length_seconds} seconds.",
        "",
        "Rules:",
        "- hook: one line, 6-10 words, makes the viewer stop scrolling.",
        f"- lines: EXACTLY {n} lines, each {per - 2}-{per + 3} words, one concrete idea per line.",
        "- cta: one line, 5-10 words.",
        f"- Total words (hook + lines + cta) between {int(limit * 0.7)} and {limit}.",
        # style hint without a full sample sentence: the model copied a full example verbatim as its hook
        "- Write mostly Hindi sentences with common English words mixed in, the way people really talk in "
        "Indian YouTube videos. Style only, do not copy: 'Aaj main aapko batata hoon', 'yeh galti mat karna', "
        "'simple hai, bas yeh karo'.",
        "- Plain text in each string: no emoji, no quotes, no lists inside a line.",
        "",
        'Return exactly: {"hook": "...", "lines": ["...", "..."], "cta": "..."}',
    ])


CHARS_PER_WORD = 5.5  # average Roman Hinglish word incl. the space


def script_schema(length_seconds: int) -> dict:
    """Ollama structured-output schema. Enforced while decoding: required keys, exact line count, and line
    lengths in characters (a schema can't count words; without this the 7B model wrote 6-word lines)."""
    n, per = _script_plan(length_seconds)
    line = {"type": "string", "minLength": int((per - 2) * CHARS_PER_WORD), "maxLength": int((per + 3) * CHARS_PER_WORD)}
    return {"type": "object", "required": ["hook", "lines", "cta"], "properties": {
        "hook": {"type": "string", "minLength": 25, "maxLength": 70},
        "lines": {"type": "array", "items": line, "minItems": n, "maxItems": n},
        "cta": {"type": "string", "minLength": 20, "maxLength": 70}}}


# Few-shot example on an unrelated topic: small models imitate a demonstrated style far better than a described
# one (measured: without it qwen2.5:7b wrote plain English on the first try almost every time).
EXAMPLE_TOPIC = ("Topic: ghar mein plants zinda kaise rakhein\nTone: casual\nSpoken length: 30 seconds.\n\n"
                 "Rules: as before.")
EXAMPLE_SCRIPT = {
    "hook": "Aapke plants baar baar sookh jaate hain? Suno.",
    "lines": [
        "Sabse badi galti hai roz paani dena, isse roots sad jaati hain.",
        "Ungli mitti mein daalo, upar se sookhi lage tabhi paani do.",
        "Plant ko khidki ke paas rakho, kyunki indirect sunlight sabse best hai.",
        "Aur har mahine thoda sa compost daal do, growth double ho jayegi.",
    ],
    "cta": "Aise aur tips ke liye follow kar lo.",
}


def generate_script(topic: str, tone: str, length_seconds: int) -> Script:
    def validate(obj) -> Script:
        if any(PACKED.search(str(x)) for x in obj.get("lines", [])):  # on the raw reply: cleaning strips quotes
            raise ValueError("each line must be plain text: several lines were packed into one string")
        sc = Script.model_validate(obj)  # pydantic ValidationError is a ValueError
        check_script(sc, length_seconds, generated=True)
        return sc

    try:
        return llm.chat_json(SYSTEM, _script_prompt(topic, tone, length_seconds), validate, temperature=0.7,
                             schema=script_schema(length_seconds),
                             examples=[(EXAMPLE_TOPIC, json.dumps(EXAMPLE_SCRIPT, ensure_ascii=False))])
    except llm.LLMError as e:
        if "request failed" in str(e):
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                                "The local AI (Ollama) is not running. Start Ollama and try again.")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY,
                            "The local AI did not return a valid script (tried twice). Try again or rephrase the topic.")


# ---------------------------------------------------------------- project helpers

def _project(conn: sqlite3.Connection, pid: int, user_id: int) -> sqlite3.Row:
    row = get_owned_job(conn, pid, user_id)
    if row["kind"] != "create_script":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    return row


def _read(pid: int, name: str, default):
    p = job_dir(pid) / name
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else default


def _write(pid: int, name: str, data) -> None:
    p = job_dir(pid) / name
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def latest_voice(conn: sqlite3.Connection, pid: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM jobs WHERE parent_id=? AND kind='create_voice' ORDER BY id DESC LIMIT 1",
                        (pid,)).fetchone()


def ready_voice(conn: sqlite3.Connection, pid: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM jobs WHERE parent_id=? AND kind='create_voice' AND status='done' "
                        "ORDER BY id DESC LIMIT 1", (pid,)).fetchone()


def _public_visual(n: int, v: dict) -> dict:
    return {"n": n, "kind": v["kind"], "width": v["width"], "height": v["height"], "duration": v["duration"],
            "portrait": v["height"] > v["width"], "attribution": v.get("attribution"),
            "url": None}  # filled by caller


def _state(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    pid = row["id"]
    params = json.loads(row["params"])
    sc = _read(pid, "script.json", None)
    v = latest_voice(conn, pid)
    rv = ready_voice(conn, pid)
    visuals = []
    for n, vis in enumerate(_read(pid, "visuals.json", []), 1):
        pv = _public_visual(n, vis)
        pv["url"] = f"/create/{pid}/visuals/{n}"
        visuals.append(pv)
    renders = conn.execute("SELECT * FROM jobs WHERE parent_id=? AND kind='create_render' ORDER BY id DESC",
                           (pid,)).fetchall()
    ok, reason = tts.available()
    return {
        "project": serialize(row),
        "topic": params["topic"], "tone": params["tone"], "length_seconds": params["length_seconds"],
        "script": sc, "script_words": Script.model_validate(sc).words() if sc else 0,
        "max_words": max_words(params["length_seconds"]),
        "voice": {"latest": serialize(v) if v else None, "ready": rv is not None,
                  "ready_job_id": rv["id"] if rv else None,
                  "url": f"/create/{pid}/voice" if rv else None},
        "visuals": visuals, "max_visuals": get_settings().max_visuals,
        "renders": [serialize(r) for r in renders],
        "credits_per_short": get_settings().create_credits_per_short,
        "tts": {"available": ok, "reason": reason},
        "stock": {"available": pexels.configured()},  # no key (Pexels paused new keys): UI offers uploads only
    }


async def _spool(file: UploadFile, allowed: set[str], max_mb: int) -> Path:
    """Stream an upload to TMP under a server-chosen name. Caller deletes it."""
    s = get_settings()
    ext = Path(file.filename or "").suffix.lower()
    if ext not in allowed:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unsupported file type. Allowed: {', '.join(sorted(allowed))}")
    s.tmp_dir.mkdir(parents=True, exist_ok=True)
    part = s.tmp_dir / f"upload_{uuid.uuid4().hex}{ext}"
    size, limit = 0, max_mb * 1024 * 1024
    try:
        with part.open("wb") as out:
            while chunk := await file.read(CHUNK):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"File larger than {max_mb} MB")
                out.write(chunk)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
    return part


# ---------------------------------------------------------------- endpoints (static paths first)

class ScriptIn(BaseModel):
    topic: str = Field(min_length=3, max_length=200)
    tone: Tone = "informative"
    length_seconds: int = Field(45, ge=30, le=60)


@router.post("/create/script", status_code=201)
def create_script(body: ScriptIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    topic = " ".join(body.topic.split())
    sc = generate_script(topic, body.tone, body.length_seconds)  # sync def: LLM runs in the threadpool
    params = {"topic": topic, "tone": body.tone, "length_seconds": body.length_seconds,
              "source_name": topic[:80], "credits": 0}
    pid = conn.execute("INSERT INTO jobs(user_id,mode,kind,status,progress,params,finished_at) "
                       "VALUES(?,'create','create_script','done',100,?,strftime('%Y-%m-%dT%H:%M:%fZ','now'))",
                       (user["id"], json.dumps(params))).lastrowid
    job_dir(pid).mkdir(parents=True, exist_ok=True)
    _write(pid, "script.json", sc.model_dump())
    return _state(conn, conn.execute("SELECT * FROM jobs WHERE id=?", (pid,)).fetchone())


@router.get("/create/stock")
def stock_search(q: str = Query(min_length=2, max_length=100), page: int = Query(1, ge=1, le=20),
                 user=Depends(current_user)):
    try:
        return pexels.search(" ".join(q.split()), page)
    except pexels.PexelsError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))


@router.get("/create/tts/voices")
def tts_voices(user=Depends(current_user)):
    ok, reason = tts.available()
    return {"available": ok, "reason": reason, "voices": list(tts.HINDI_VOICES),
            "default": get_settings().kokoro_voice, "note": tts.QUALITY_NOTE}


@router.get("/create/{pid}")
def get_project(pid: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    return _state(conn, _project(conn, pid, user["id"]))


@router.patch("/create/{pid}/script")
def edit_script(pid: int, body: Script, user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    row = _project(conn, pid, user["id"])
    try:
        check_script(body, json.loads(row["params"])["length_seconds"], generated=False)
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e))
    _write(pid, "script.json", body.model_dump())
    return _state(conn, row)


def _voice_job(conn: sqlite3.Connection, row: sqlite3.Row, params: dict) -> dict:
    active = conn.execute("SELECT 1 FROM jobs WHERE parent_id=? AND kind='create_voice' AND status IN "
                          "('queued','running')", (row["id"],)).fetchone()
    if active:
        raise HTTPException(status.HTTP_409_CONFLICT, "A voice is already being processed for this project")
    params = {"source_name": json.loads(row["params"])["source_name"], "credits": 0, **params}
    jid = conn.execute("INSERT INTO jobs(user_id,mode,kind,params,parent_id) VALUES(?,'create','create_voice',?,?)",
                       (row["user_id"], json.dumps(params), row["id"])).lastrowid
    return serialize(conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())


@router.post("/create/{pid}/voice", status_code=201)
async def upload_voice(pid: int, file: UploadFile = File(...), user=Depends(current_user),
                       conn: sqlite3.Connection = Depends(db_dep)):
    row = _project(conn, pid, user["id"])
    part = await _spool(file, VOICE_EXT, MAX_VOICE_MB)
    try:
        try:
            info = await run_in_threadpool(probe, part)
        except MediaError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e).replace("video", "audio"))
        limit = get_settings().max_voice_seconds
        if not info.has_audio:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "The file has no audio")
        if not 1.0 <= info.duration <= limit:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"The recording must be 1-{limit} seconds long")
        dest = job_dir(pid) / f"voice_upload_{uuid.uuid4().hex[:12]}{part.suffix}"
        shutil.move(part, dest)
    finally:
        part.unlink(missing_ok=True)
    return _voice_job(conn, row, {"mode": "upload", "input_path": str(dest)})


class TTSIn(BaseModel):
    voice: Literal["hf_alpha", "hf_beta", "hm_omega", "hm_psi"] | None = None


@router.post("/create/{pid}/tts", status_code=201)
def request_tts(pid: int, body: TTSIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    row = _project(conn, pid, user["id"])
    ok, reason = tts.available()
    if not ok:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Text-to-speech is not available: {reason}")
    return _voice_job(conn, row, {"mode": "tts", "voice": body.voice or get_settings().kokoro_voice})


@router.get("/create/{pid}/voice")
def get_voice(pid: int, user=Depends(media_user), conn: sqlite3.Connection = Depends(db_dep)):
    _project(conn, pid, user["id"])
    v = ready_voice(conn, pid)
    path = job_dir(pid) / f"voice_{v['id']}.wav" if v else None
    if not path or not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No voice yet")
    return FileResponse(path, media_type="audio/wav", filename=f"voice_{pid}.wav", content_disposition_type="inline")


def _add_visual(conn: sqlite3.Connection, pid: int, entry: dict) -> None:
    """Append under a DB write lock so parallel adds can't exceed the limit or lose an entry."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        vis = _read(pid, "visuals.json", [])
        if len(vis) >= get_settings().max_visuals:
            raise HTTPException(status.HTTP_409_CONFLICT, f"At most {get_settings().max_visuals} visuals per Short")
        vis.append(entry)
        _write(pid, "visuals.json", vis)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _room(pid: int) -> int:
    return get_settings().max_visuals - len(_read(pid, "visuals.json", []))


@router.post("/create/{pid}/visuals", status_code=201)
async def upload_visual(pid: int, request: Request, file: UploadFile = File(...), user=Depends(current_user),
                        conn: sqlite3.Connection = Depends(db_dep)):
    row = _project(conn, pid, user["id"])
    if _room(pid) <= 0:
        raise HTTPException(status.HTTP_409_CONFLICT, f"At most {get_settings().max_visuals} visuals per Short")
    part = await _spool(file, VIDEO_EXT, get_settings().max_upload_mb)
    try:
        try:
            info = await run_in_threadpool(probe, part)
        except MediaError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
        if not info.has_video or not info.width or not info.height or info.duration < 0.5:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Not a usable video clip")
        name = f"visual_{uuid.uuid4().hex[:12]}{part.suffix}"
        shutil.move(part, job_dir(pid) / name)
    finally:
        part.unlink(missing_ok=True)
    try:
        _add_visual(conn, pid, {"kind": "upload", "file": name, "width": info.width, "height": info.height,
                                "duration": round(info.duration, 2), "source_name": Path(file.filename or "").name[:120]})
    except HTTPException:
        (job_dir(pid) / name).unlink(missing_ok=True)
        raise
    return _state(conn, row)


class StockPick(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5)


@router.post("/create/{pid}/stock", status_code=201)
def pick_stock(pid: int, body: StockPick, user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    """Server re-fetches each id from the Pexels API (never a client URL), downloads the best file."""
    row = _project(conn, pid, user["id"])
    ids = list(dict.fromkeys(body.ids))
    if len(ids) > _room(pid):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Only {_room(pid)} more visual(s) fit (max {get_settings().max_visuals})")
    for vid in ids:
        name = f"visual_px{vid}_{uuid.uuid4().hex[:8]}.mp4"
        dest = job_dir(pid) / name
        try:
            v = pexels.get_video(vid)
            pexels.download(pexels.choose_file(v)["link"], dest)
            info = probe(dest)
            if not info.has_video or not info.width:
                raise pexels.PexelsError("Downloaded file is not a usable video")
            summary = pexels.summarize(v)
            _add_visual(conn, pid, {
                "kind": "pexels", "file": name, "width": info.width, "height": info.height,
                "duration": round(info.duration, 2),
                "attribution": {"pexels_id": vid, "author": summary["author"], "author_url": summary["author_url"],
                                "pexels_url": summary["pexels_url"],
                                "text": f"Video by {summary['author']} on Pexels"}})
        except (pexels.PexelsError, MediaError) as e:
            dest.unlink(missing_ok=True)
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Pexels video {vid}: {e}")
        except HTTPException:
            dest.unlink(missing_ok=True)
            raise
    return _state(conn, row)


def _visual_or_404(pid: int, n: int) -> tuple[list, dict, Path]:
    vis = _read(pid, "visuals.json", [])
    if not 1 <= n <= len(vis):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Visual not found")
    base = job_dir(pid).resolve()
    path = (base / vis[n - 1]["file"]).resolve()
    if path.parent != base:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Visual not found")
    return vis, vis[n - 1], path


@router.get("/create/{pid}/visuals/{n}")
def get_visual(pid: int, n: int, user=Depends(media_user), conn: sqlite3.Connection = Depends(db_dep)):
    _project(conn, pid, user["id"])
    _, _, path = _visual_or_404(pid, n)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Visual file is gone")
    return FileResponse(path, media_type="video/mp4", content_disposition_type="inline")


@router.delete("/create/{pid}/visuals/{n}")
def delete_visual(pid: int, n: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(db_dep)):
    row = _project(conn, pid, user["id"])
    conn.execute("BEGIN IMMEDIATE")
    try:
        vis, _, path = _visual_or_404(pid, n)
        vis.pop(n - 1)
        _write(pid, "visuals.json", vis)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    # a queued render keeps its own snapshot, so only delete the file when no render still needs it
    busy = conn.execute("SELECT params FROM jobs WHERE parent_id=? AND kind='create_render' AND status IN "
                        "('queued','running')", (pid,)).fetchall()
    if not any(path.name in json.loads(r["params"]).get("visual_files", []) for r in busy):
        path.unlink(missing_ok=True)
    return _state(conn, row)


class CreateRenderIn(BaseModel):
    caption_script: Literal["original", "roman"] = "roman"  # the script is Roman Hinglish


@router.post("/create/{pid}/render", status_code=201)
def create_render(pid: int, body: CreateRenderIn, user=Depends(current_user),
                  conn: sqlite3.Connection = Depends(db_dep)):
    row = _project(conn, pid, user["id"])
    v = ready_voice(conn, pid)
    vis = _read(pid, "visuals.json", [])
    if v is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Add a voice first")
    if not vis:
        raise HTTPException(status.HTTP_409_CONFLICT, "Add at least one visual first")
    cost = get_settings().create_credits_per_short
    vparams = json.loads(v["result"])
    params = {"source_name": json.loads(row["params"])["source_name"], "credits": cost,
              "duration": vparams.get("duration"), "caption_script": body.caption_script,
              "voice_job_id": v["id"], "visuals": vis, "visual_files": [x["file"] for x in vis]}
    conn.execute("BEGIN IMMEDIATE")  # credit check + insert atomically
    try:
        have = credits.available(conn, user["id"])
        if have < cost:
            raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, f"Not enough credits: a Short needs {cost}, you have {have}")
        jid = conn.execute("INSERT INTO jobs(user_id,mode,kind,params,parent_id) VALUES(?,'create','create_render',?,?)",
                           (user["id"], json.dumps(params), pid)).lastrowid
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return serialize(conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())
