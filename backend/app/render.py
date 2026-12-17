"""Shared render engine: word-timed .ass captions + 1080x1920 vertical encode.

Used by CLIP mode (Phase 3) and CREATE mode (Phase 4). ffmpeg always via argument lists.
"""
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .config import BACKEND_DIR, get_settings
from .media import _NO_WINDOW, MediaError, probe

OUT_W, OUT_H = 1080, 1920
MAX_CHUNK_WORDS = 4
MAX_CHUNK_SECONDS = 1.2

FONT_LATIN = "Noto Sans"
FONT_DEVANAGARI = "Noto Sans Devanagari"
FONTS_DIR = BACKEND_DIR / "assets" / "fonts"  # optional bundled .ttf files; libass falls back to system fonts

# ASS colours are &HAABBGGRR
WHITE, YELLOW, BLACK = "&H00FFFFFF", "&H0000FFFF", "&H00000000"

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")


# ---------------------------------------------------------------- words / chunks

@dataclass
class Word:
    text: str
    start: float
    end: float


def words_from_transcript(transcript: dict) -> list[Word]:
    """Flatten transcript.json segments into Word objects (skips empty tokens)."""
    out = []
    for seg in transcript.get("segments", []):
        for w in seg.get("words", []):
            text = str(w.get("w", "")).strip()
            if text:
                out.append(Word(text, float(w["start"]), float(w["end"])))
    return out


def clip_words(words: Iterable[Word], start: float, end: float) -> list[Word]:
    """Words inside [start, end], shifted so the clip starts at 0 and clamped to its length."""
    dur = end - start
    out = []
    for w in words:
        if w.end <= start or w.start >= end:
            continue
        s, e = max(0.0, w.start - start), min(dur, w.end - start)
        if e > s:
            out.append(Word(w.text, s, e))
    return out


def chunk_words(words: list[Word], max_words: int = MAX_CHUNK_WORDS,
                max_seconds: float = MAX_CHUNK_SECONDS) -> list[list[Word]]:
    """Group consecutive words: at most max_words, and a chunk spans at most max_seconds
    (a single word longer than that still gets its own chunk)."""
    chunks: list[list[Word]] = []
    cur: list[Word] = []
    for w in words:
        if cur and (len(cur) >= max_words or w.end - cur[0].start > max_seconds):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


# ---------------------------------------------------------------- .ass

def ass_time(t: float) -> str:
    """Seconds -> H:MM:SS.cc (ASS uses centiseconds)."""
    cs = max(0, int(round(t * 100)))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def ass_escape(text: str) -> str:
    """Neutralise ASS override syntax in user text (braces, backslash) and newlines."""
    return (text.replace("\\", "\u29f5").replace("{", "(").replace("}", ")")
            .replace("\r", " ").replace("\n", " "))


def is_devanagari(text: str) -> bool:
    return bool(_DEVANAGARI.search(text))


def build_ass(words: list[Word], width: int = OUT_W, height: int = OUT_H) -> str:
    """Word-by-word karaoke captions. One Dialogue per word: the whole chunk is shown,
    the active word is yellow, the rest white with a black outline."""
    font_size = round(height * 0.045)  # ~86 px at 1920
    margin_v = round(height * 0.22)    # bottom third, below the centred 16:9 foreground
    style = (f"{font_size},{WHITE},{YELLOW},{BLACK},{BLACK},-1,0,0,0,100,100,0,0,1,"
             f"{max(3, font_size // 16)},0,2,80,80,{margin_v},1")
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Latin,{FONT_LATIN},{style}",
        f"Style: Deva,{FONT_DEVANAGARI},{style}",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for chunk in chunk_words(words):
        style_name = "Deva" if any(is_devanagari(w.text) for w in chunk) else "Latin"
        texts = [ass_escape(w.text) for w in chunk]
        for i, w in enumerate(chunk):
            # active word stays lit until the next word starts, so there is no flicker in short gaps
            end = chunk[i + 1].start if i + 1 < len(chunk) else w.end
            if end <= w.start:
                end = w.start + 0.01
            parts = [f"{{\\c{YELLOW}&}}{t}{{\\c{WHITE}&}}" if j == i else t for j, t in enumerate(texts)]
            lines.append(f"Dialogue: 0,{ass_time(w.start)},{ass_time(end)},{style_name},,0,0,0,,{_join(texts, parts)}")
    return "\n".join(lines) + "\n"


def _join(texts: list[str], parts: list[str]) -> str:
    """Words with spaces, except before a word Whisper split off with a leading hyphen ('50', '-30', '-20'
    shows as 50-30-20, not '50 -30 -20')."""
    out = parts[0] if parts else ""
    for t, p in zip(texts[1:], parts[1:]):
        out += ("" if t.startswith("-") else " ") + p
    return out


# ---------------------------------------------------------------- ffmpeg

def escape_filter_path(path: Path) -> str:
    """Path -> value safe inside an ffmpeg filtergraph option (e.g. subtitles=<here>).

    Forward slashes (ffmpeg accepts them on Windows), then two escaping levels per the ffmpeg docs:
    1) option value: \\ ' :   2) filtergraph: \\ ' [ ] , ;   -> 'D:/a b/x.ass' becomes D\\\\:/a b/x.ass
    """
    s = str(Path(path).resolve()).replace("\\", "/")
    s = re.sub(r"([\\':])", r"\\\1", s)        # level 1
    s = re.sub(r"([\\'\[\],;])", r"\\\1", s)   # level 2
    return s


MIN_FPS = 24     # below this, word-by-word captions visibly lag (a 1 fps source updated them once a second)
LOW_FPS_OUT = 30


def output_fps(source_fps: float | None) -> int | None:
    """Frame rate to force, or None to keep the source's (re-timing 24/25 fps footage to 30 would judder)."""
    return LOW_FPS_OUT if source_fps is None or source_fps < MIN_FPS else None


FRAMINGS = ("fit", "left", "center", "right")
CROP_X = {"left": "0", "center": "(in_w-out_w)/2", "right": "in_w-out_w"}


def build_filtergraph(ass_path: Path, fonts_dir: Path | None, out_fps: int | None = None,
                      framing: str = "fit") -> str:
    """fit: blurred full-frame background + the whole source scaled to fit, centred.
    left/center/right: fill the 9:16 frame and keep that part of a wider source (e.g. one podcast speaker).
    Captions on top either way."""
    subs = f"subtitles=filename={escape_filter_path(ass_path)}"
    if fonts_dir and fonts_dir.is_dir():
        subs += f":fontsdir={escape_filter_path(fonts_dir)}"
    fps = f"fps={out_fps}," if out_fps else ""
    if framing in CROP_X:
        return (f"[0:v]{fps}scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,"
                f"crop={OUT_W}:{OUT_H}:{CROP_X[framing]}:(in_h-out_h)/2,setsar=1,{subs},format=yuv420p[v]")
    # blur at quarter size: same look, ~16x cheaper than gblur at 1080x1920
    return (
        f"[0:v]{fps}split=2[bg][fg];"
        f"[bg]scale={OUT_W // 4}:{OUT_H // 4}:force_original_aspect_ratio=increase,"
        f"crop={OUT_W // 4}:{OUT_H // 4},boxblur=12:2,scale={OUT_W}:{OUT_H},setsar=1[bgb];"
        f"[fg]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=decrease,setsar=1[fgs];"
        f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,{subs},format=yuv420p[v]"
    )


ENCODER_ARGS = {
    "h264_nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", "21",
                   "-b:v", "0", "-profile:v", "high"],
    "libx264": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-profile:v", "high"],
}


def ffmpeg_args(src: Path, start: float, duration: float, ass_path: Path, out: Path,
                encoder: str, fonts_dir: Path | None = None, out_fps: int | None = None,
                framing: str = "fit") -> list[str]:
    return [
        "ffmpeg", "-nostdin", "-y", "-v", "error", "-progress", "pipe:1", "-nostats",
        "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(src),  # input seek: fast, timestamps start at 0
        "-filter_complex", build_filtergraph(ass_path, fonts_dir, out_fps, framing),
        "-map", "[v]", "-map", "0:a:0?",
        *ENCODER_ARGS[encoder],
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
        "-movflags", "+faststart",
        str(out),
    ]


def _run_ffmpeg(args: list[str], duration: float, on_progress: Callable[[float], None] | None) -> tuple[int, str]:
    """Run ffmpeg, report progress (0..1) from -progress output. Returns (returncode, stderr tail)."""
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as err:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=err, text=True, encoding="utf-8",
                                errors="replace", creationflags=_NO_WINDOW)
        assert proc.stdout is not None
        for line in proc.stdout:
            if on_progress and line.startswith("out_time_us=") and duration > 0:
                try:
                    on_progress(min(1.0, max(0.0, int(line.split("=", 1)[1]) / 1e6 / duration)))
                except ValueError:
                    pass  # "N/A" before the first frame
        rc = proc.wait()
        err.seek(0)
        return rc, err.read().strip()[-500:]


@dataclass
class RenderResult:
    path: Path
    encoder: str
    seconds: float
    fallback_reason: str | None = None


def render_clip(src: Path, words: list[Word], start: float, end: float, out: Path, *,
                force_x264: bool = False, fonts_dir: Path | None = FONTS_DIR, framing: str = "fit",
                on_progress: Callable[[float], None] | None = None) -> RenderResult:
    """Render [start, end] of src as a 1080x1920 captioned clip. `words` use source timestamps.

    Tries h264_nvenc first; on any failure retries once with libx264 (reason kept in the result).
    """
    duration = end - start
    if duration <= 0:
        raise MediaError("Clip end must be after its start")
    if not Path(src).is_file():
        raise MediaError("Source video is missing on the server")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ass_path = out.with_suffix(".ass")
    ass_path.write_text(build_ass(clip_words(words, start, end)), encoding="utf-8")
    if framing not in FRAMINGS:
        raise MediaError(f"Unknown framing {framing!r}")
    out_fps = output_fps(probe(src).fps)
    return _encode(lambda enc: ffmpeg_args(src, start, duration, ass_path, out, enc, fonts_dir, out_fps, framing),
                   out, duration, on_progress, force_x264)


def _encode(build_args: Callable[[str], list[str]], out: Path, duration: float,
            on_progress: Callable[[float], None] | None, force_x264: bool) -> RenderResult:
    """Shared by CLIP and CREATE: h264_nvenc first, one retry with libx264 (reason kept in the result)."""
    encoders = ["libx264"] if force_x264 else ["h264_nvenc", "libx264"]
    t0 = time.monotonic()
    fallback_reason = None
    for enc in encoders:
        out.unlink(missing_ok=True)
        rc, err = _run_ffmpeg(build_args(enc), duration, on_progress)
        if rc == 0 and out.is_file() and out.stat().st_size > 0:
            return RenderResult(out, enc, round(time.monotonic() - t0, 2), fallback_reason)
        fallback_reason = f"{enc} failed: {err or f'exit code {rc}'}"
    out.unlink(missing_ok=True)
    raise MediaError(f"Render failed ({fallback_reason})")


# ---------------------------------------------------------------- CREATE: visuals + voice -> Short

PORTRAIT_MAX_ASPECT = 0.75  # w/h at or below this: crop to fill 9:16 (little is lost); wider: blur-fill
MIN_PIECE = 1.0


@dataclass
class Visual:
    path: Path
    width: int
    height: int


def plan_cuts(duration: float, n: int, boundaries: list[float]) -> list[tuple[float, float]]:
    """Split [0, duration] into n pieces, cutting on the line boundary nearest each even split point
    (within half a piece) so visuals change between sentences, not mid-word."""
    if n <= 1:
        return [(0.0, duration)]
    piece = duration / n
    min_piece = min(MIN_PIECE, piece)  # very short voice + many visuals: shrink the minimum so pieces still fit
    cuts, last = [], 0.0
    for k in range(1, n):
        target = piece * k
        hi = duration - min_piece * (n - k)  # leave room for the remaining pieces
        near = [b for b in boundaries if abs(b - target) <= piece / 2 and last + min_piece <= b <= hi]
        cut = min(near, key=lambda b: abs(b - target)) if near else min(max(target, last + min_piece), hi)
        cuts.append(cut)
        last = cut
    edges = [0.0, *cuts, duration]
    return [(round(a, 3), round(b, 3)) for a, b in zip(edges, edges[1:])]


def _fit_chain(i: int, v: Visual) -> str:
    """[i:v] -> [v{i}] at 1080x1920/30 fps: crop-fill for portrait-ish sources, blur-fill for the rest."""
    W4, H4 = OUT_W // 4, OUT_H // 4
    if v.width and v.height and v.width / v.height <= PORTRAIT_MAX_ASPECT:
        return (f"[{i}:v]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,crop={OUT_W}:{OUT_H},"
                f"setsar=1,fps=30,format=yuv420p,setpts=PTS-STARTPTS[v{i}]")
    return (f"[{i}:v]split=2[b{i}][f{i}];"
            f"[b{i}]scale={W4}:{H4}:force_original_aspect_ratio=increase,crop={W4}:{H4},boxblur=12:2,"
            f"scale={OUT_W}:{OUT_H},setsar=1[bb{i}];"
            f"[f{i}]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=decrease,setsar=1[ff{i}];"
            f"[bb{i}][ff{i}]overlay=(W-w)/2:(H-h)/2,fps=30,format=yuv420p,setpts=PTS-STARTPTS[v{i}]")


def short_args(visuals: list[Visual], pieces: list[tuple[float, float]], voice: Path, ass_path: Path,
               out: Path, encoder: str, fonts_dir: Path | None) -> list[str]:
    args = ["ffmpeg", "-nostdin", "-y", "-v", "error", "-progress", "pipe:1", "-nostats"]
    for v, (a, b) in zip(visuals, pieces):
        args += ["-stream_loop", "-1", "-t", f"{b - a:.3f}", "-i", str(v.path)]  # loops footage shorter than its piece
    args += ["-i", str(voice)]
    n = len(visuals)
    subs = f"subtitles=filename={escape_filter_path(ass_path)}"
    if fonts_dir and fonts_dir.is_dir():
        subs += f":fontsdir={escape_filter_path(fonts_dir)}"
    graph = ";".join(_fit_chain(i, v) for i, v in enumerate(visuals))
    graph += ";" + "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[cat];[cat]{subs},format=yuv420p[v]"
    duration = pieces[-1][1]
    return args + ["-filter_complex", graph, "-map", "[v]", "-map", f"{n}:a:0", "-t", f"{duration:.3f}",
                   *ENCODER_ARGS[encoder], "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                   "-movflags", "+faststart", str(out)]


def render_short(visuals: list[Visual], voice: Path, voice_duration: float, words: list[Word],
                 boundaries: list[float], out: Path, *, force_x264: bool = False,
                 fonts_dir: Path | None = FONTS_DIR,
                 on_progress: Callable[[float], None] | None = None) -> tuple[RenderResult, list[tuple[float, float]]]:
    """Fit 1-5 visuals to the voice length (cuts on line boundaries), mix the voice, burn word captions."""
    if not visuals:
        raise MediaError("Add at least one visual")
    if voice_duration <= 0 or not Path(voice).is_file():
        raise MediaError("The voice track is missing")
    for v in visuals:
        if not Path(v.path).is_file():
            raise MediaError("A visual file is missing on the server")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ass_path = out.with_suffix(".ass")
    ass_path.write_text(build_ass(clip_words(words, 0.0, voice_duration)), encoding="utf-8")
    pieces = plan_cuts(voice_duration, len(visuals), boundaries)
    res = _encode(lambda enc: short_args(visuals, pieces, voice, ass_path, out, enc, fonts_dir),
                  out, voice_duration, on_progress, force_x264)
    return res, pieces


def output_path(job_id: int, name: str) -> Path:
    return get_settings().output_dir / f"job_{job_id}" / name
