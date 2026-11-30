"""Render one captioned 1080x1920 clip from a transcribed job.

Usage (from backend\\):
  .\\venv\\Scripts\\python.exe scripts\\render_clip.py --job 1 [--start 0] [--end 30] [--force-x264] [--out path.mp4]

--end defaults to min(start + 60, video length). Prints the encoder used and the render time.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import render  # noqa: E402
from app.config import apply_runtime_dirs  # noqa: E402
from app.db import connect, init_db  # noqa: E402
from app.jobs import job_dir  # noqa: E402
from app.media import MediaError, probe  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--job", type=int, required=True, help="id of a finished transcribe job")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--end", type=float, default=None)
    ap.add_argument("--force-x264", action="store_true", help="skip NVENC, encode with libx264")
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args(argv)

    apply_runtime_dirs()  # ffmpeg temp files on D:, not C:
    init_db()
    conn = connect()
    row = conn.execute("SELECT * FROM jobs WHERE id=?", (a.job,)).fetchone()
    conn.close()
    if row is None:
        print(f"error: job {a.job} not found", file=sys.stderr)
        return 2
    tpath = job_dir(a.job) / "transcript.json"
    if not tpath.is_file():
        print(f"error: job {a.job} has no transcript yet (status: {row['status']})", file=sys.stderr)
        return 2
    src = Path(json.loads(row["params"]).get("source_path", ""))
    words = render.words_from_transcript(json.loads(tpath.read_text(encoding="utf-8")))

    try:
        length = probe(src).duration
        end = min(a.end if a.end is not None else a.start + 60, length)
        tag = "x264" if a.force_x264 else "auto"
        out = a.out or render.output_path(a.job, f"clip_{a.start:g}-{end:g}_{tag}.mp4")
        res = render.render_clip(src, words, a.start, end, out, force_x264=a.force_x264)
        p = probe(res.path)
    except MediaError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    if res.fallback_reason:
        print(f"note: fell back to libx264 ({res.fallback_reason})")
    print(f"output:   {res.path}")
    print(f"clip:     {a.start:g}s -> {end:g}s ({end - a.start:.1f}s)  {p.width}x{p.height}  audio={p.has_audio}")
    print(f"encoder:  {res.encoder}")
    print(f"render:   {res.seconds:.2f}s  ({(end - a.start) / max(res.seconds, 0.01):.1f}x realtime)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
