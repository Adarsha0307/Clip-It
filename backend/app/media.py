"""ffprobe / ffmpeg helpers. Always argument lists, never shell=True."""
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

# CREATE_NO_WINDOW: no console flash when the API/worker run windowless on Windows
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class MediaError(Exception):
    """Readable, user-safe media problem."""


@dataclass
class ProbeResult:
    duration: float
    has_audio: bool
    has_video: bool
    width: int | None
    height: int | None
    fps: float | None = None  # average frame rate of the video stream


def _rate(text: str | None) -> float | None:
    """ffprobe rates look like '30000/1001' or '25/1'; '0/0' means unknown."""
    try:
        num, _, den = (text or "").partition("/")
        value = float(num) / float(den or 1)
        return value if value > 0 else None
    except (ValueError, ZeroDivisionError):
        return None


def _rotation(stream: dict) -> int:
    """Clockwise display rotation in degrees (0/90/180/270) from the display matrix or the old 'rotate' tag."""
    deg = 0.0
    for sd in stream.get("side_data_list") or []:
        if "rotation" in sd:
            deg = float(sd["rotation"])
            break
    else:
        try:
            deg = float((stream.get("tags") or {}).get("rotate", 0))
        except ValueError:
            deg = 0.0
    return int(round(deg)) % 360


def run(args: list[str], timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        args, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, creationflags=_NO_WINDOW,
    )


def probe(path: Path) -> ProbeResult:
    try:
        p = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)], timeout=60)
    except subprocess.TimeoutExpired:
        raise MediaError("Could not read the file (probe timed out)")
    if p.returncode != 0:
        raise MediaError("Not a readable video file")
    try:
        data = json.loads(p.stdout or "{}")
        streams = data.get("streams", [])
        duration = float(data.get("format", {}).get("duration") or 0)
    except (ValueError, TypeError):
        raise MediaError("Not a readable video file")
    video = next((s for s in streams if s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic") != 1), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    width, height = (video.get("width"), video.get("height")) if video else (None, None)
    if video and _rotation(video) in (90, 270):  # phone filmed upright: stored landscape + a rotate flag
        width, height = height, width               # ffmpeg applies the flag when decoding, so report what it shows
    return ProbeResult(
        duration=duration,
        has_audio=audio is not None,
        has_video=video is not None,
        width=width,
        height=height,
        fps=(_rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate"))) if video else None,
    )


def extract_wav(src: Path, dst: Path) -> None:
    """16 kHz mono PCM WAV for Whisper."""
    p = run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
             "-c:a", "pcm_s16le", str(dst)])
    if p.returncode != 0 or not dst.exists():
        raise MediaError(f"Audio extraction failed: {p.stderr.strip()[-300:]}")


def normalize_voice(src: Path, dst: Path) -> None:
    """Voice track for a Short: trim leading silence (the hook must start at 0 s), EBU R128 loudness
    to -16 LUFS (the usual target for mobile/social video), 48 kHz mono WAV."""
    af = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,"
          "loudnorm=I=-16:TP=-1.5:LRA=11")
    p = run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(src), "-vn", "-af", af,
             "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(dst)])
    if p.returncode != 0 or not dst.exists():
        raise MediaError(f"Voice processing failed: {p.stderr.strip()[-300:]}")
