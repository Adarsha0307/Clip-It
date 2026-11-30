"""End-to-end runs against the REAL running API + worker.

CLIP:   upload -> transcribe -> suggest -> render
CREATE: topic -> script -> voice -> 2 Pexels clips -> rendered Short

Start the API and the worker first, then (from backend\\):
  .\\venv\\Scripts\\python.exe scripts\\e2e.py [--video D:\\clips\\raw\\test-5min.mp4] [--caption original|roman]
  .\\venv\\Scripts\\python.exe scripts\\e2e.py --make-sample      # no Hindi footage? synthesise a ~3 min talk
  .\\venv\\Scripts\\python.exe scripts\\e2e.py --mode create [--topic "chai ke fayde"] [--voice-file my.webm]
  .\\venv\\Scripts\\python.exe scripts\\e2e.py --mode both --make-sample

Each run creates a throwaway user (fresh invite code from the local DB) and prints every stage time,
the methods/encoders used, the downloaded output paths and the total time.
"""
import argparse
import secrets
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from app.config import apply_runtime_dirs, get_settings  # noqa: E402
from app.db import connect, init_db  # noqa: E402

DEFAULT_VIDEO = Path(r"D:\clips\raw\test-5min.mp4")

SAMPLE_TEXT = [
    "Namaste doston, welcome back to the channel. Aaj hum baat karenge YouTube Shorts ke baare mein.",
    "Kya aapko pata hai ki pehle teen second sabse important hote hain? Agar hook strong nahi hai, viewer chala jaata hai.",
    "Pehla tip: video ki shuruaat ek sawaal se karo. Sawaal curiosity create karta hai aur log end tak dekhte hain.",
    "Doosra tip: lambi intro mat do. Seedha point pe aao, kyunki Shorts mein har second keemti hai.",
    "Teesra tip: captions zaroor lagao. Zyaadatar log bina awaaz ke video dekhte hain, toh captions se message pahunchta hai.",
    "Chautha tip: consistency. Har hafte kam se kam teen Shorts daalo, tabhi algorithm aapko samajhta hai.",
    "Ab ek galti jo sab karte hain: trending audio ke peeche bhaagna bina apni identity ke. Apna style banao.",
    "Paanchva tip: comments ka jawaab do. Community banti hai jab aap apne viewers se baat karte ho.",
    "Aur last mein, analytics dekho. Kaunsa video kyun chala, yeh samajhna growth ka asli secret hai.",
    "Toh doston, yeh the meri tips. Video pasand aaya ho toh like karo, share karo aur channel subscribe karo. Milte hain agle video mein.",
]


def make_sample(out: Path) -> Path:
    """~3 min speech with the Windows SAPI voice + a moving test pattern (English voice, Hinglish text)."""
    tmp = get_settings().tmp_dir
    wav = tmp / "e2e_sample.wav"
    text = " ".join(SAMPLE_TEXT * 2).replace("'", "")
    ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          f"$s.Rate = -1; $s.SetOutputToWaveFile('{wav}'); $s.Speak('{text}'); $s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, capture_output=True)
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=25",
                    "-i", str(wav), "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(out)], check=True, capture_output=True)
    wav.unlink(missing_ok=True)
    return out


def make_test_clip(out: Path, w: int, h: int, pattern: str) -> Path:
    """Stand-in visual when no Pexels key is set."""
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", f"{pattern}=s={w}x{h}:r=30:d=8",
                    "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(out)],
                   check=True, capture_output=True)
    return out


def invite_code() -> str:
    init_db()
    conn = connect()
    code = "e2e-" + secrets.token_urlsafe(8)
    conn.execute("INSERT INTO invite_codes(code) VALUES(?)", (code,))
    conn.close()
    return code


def new_user(c: httpx.Client) -> None:
    email = f"e2e-{int(time.time() * 1000)}@test.local"
    tok = c.post("/auth/signup", json={"email": email, "password": secrets.token_urlsafe(16),
                                       "invite_code": invite_code(), "age_confirmed": True}).raise_for_status()
    c.headers["Authorization"] = f"Bearer {tok.json()['access_token']}"


def wait_job(c: httpx.Client, jid: int, label: str, timeout: float = 3600) -> dict:
    t0, last = time.monotonic(), None
    while time.monotonic() - t0 < timeout:
        j = c.get(f"/jobs/{jid}").raise_for_status().json()
        if (j["status"], j["progress"]) != last:
            print(f"    {label}: {j['status']} {j['progress']:.0f}%", flush=True)
            last = (j["status"], j["progress"])
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(1)
    raise SystemExit(f"{label} timed out after {timeout:.0f} s (is the worker running?)")


class Fail(Exception):
    pass


def _ok(r: httpx.Response, what: str) -> dict:
    if r.status_code >= 400:
        raise Fail(f"{what} failed {r.status_code}: {r.text[:300]}")
    return r.json()


def summary(title: str, stages: dict, total: float, extra: list[str]) -> None:
    print(f"\n=== {title} summary ===")
    for k, v in stages.items():
        print(f"  {k:<11}{v:7.1f}s")
    print(f"  {'TOTAL':<11}{total:7.1f}s")
    for line in extra:
        print("  " + line)


# ---------------------------------------------------------------- CLIP

def run_clip(c: httpx.Client, video: Path, caption: str) -> None:
    new_user(c)
    stages, t_all = {}, time.monotonic()
    print(f"\n[CLIP] 1/4 upload {video.name} ({video.stat().st_size / 1e6:.1f} MB)")
    t = time.monotonic()
    with video.open("rb") as f:
        job = _ok(c.post("/jobs", files={"file": (video.name, f, "video/mp4")}), "upload")
    stages["upload"] = time.monotonic() - t

    print(f"[CLIP] 2/4 transcribe job {job['id']} ({job['duration']:.0f}s video, {job['credits']} credits)")
    t = time.monotonic()
    job = wait_job(c, job["id"], "transcribe")
    if job["status"] != "done":
        raise Fail(f"transcription failed: {job['error']}")
    stages["transcribe"] = time.monotonic() - t
    res = job["result"]
    print(f"    {res['word_count']} words on {res['device']} ({res['model']}) in {res['transcribe_seconds']}s")

    print("[CLIP] 3/4 suggest")
    t = time.monotonic()
    sug = _ok(c.post(f"/jobs/{job['id']}/suggest"), "suggest")
    stages["suggest"] = time.monotonic() - t
    print(f"    method={sug['method']}" + (f"  ({sug['llm_error']})" if sug.get("llm_error") else "")
          + (f"  note: {sug['note']}" if sug.get("note") else ""))
    for i, cl in enumerate(sug["clips"], 1):
        print(f"    {i}. {cl['start']:7.2f}-{cl['end']:7.2f}s ({cl['duration']:.1f}s)  {cl['title']}")
    if not sug["clips"]:
        raise Fail("no clips suggested (video too short?)")

    print(f"[CLIP] 4/4 render {len(sug['clips'])} clip(s), captions={caption}")
    t = time.monotonic()
    clips = [{"start": cl["start"], "end": cl["end"], "title": cl["title"]} for cl in sug["clips"]]
    rjob = _ok(c.post(f"/jobs/{job['id']}/render", json={"clips": clips, "caption_script": caption}), "render")
    rjob = wait_job(c, rjob["id"], "render")
    if rjob["status"] != "done":
        raise Fail(f"render failed: {rjob['error']}")
    stages["render"] = time.monotonic() - t

    out_dir = get_settings().output_dir / f"e2e_job{rjob['id']}"
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, cl in enumerate(rjob["result"]["clips"], 1):
        p = out_dir / f"clip_{i}.mp4"
        p.write_bytes(c.get(cl["url"]).raise_for_status().content)  # through the owner-only endpoint
        paths.append(p)
        print(f"    clip {i}: {cl['encoder']}, {cl['render_seconds']}s, {cl['size_bytes'] / 1e6:.1f} MB")
    if rjob["result"].get("translit_method"):
        print(f"    transliteration: {rjob['result']['translit_method']}")
    me = c.get("/me").json()
    total = time.monotonic() - t_all
    summary("CLIP", stages, total, [
        f"for a {job['duration']:.0f}s video (~{total / job['duration'] * 60:.1f} min per hour of footage)",
        f"credits left: {me['credits']} (charged {job['credits']})", "clips:", *[f"  {p}" for p in paths]])


# ---------------------------------------------------------------- CREATE

def run_create(c: httpx.Client, topic: str, voice_file: Path | None, caption: str) -> None:
    new_user(c)
    stages, t_all = {}, time.monotonic()
    print(f"\n[CREATE] 1/5 script for {topic!r}")
    t = time.monotonic()
    st = _ok(c.post("/create/script", json={"topic": topic, "tone": "casual", "length_seconds": 30}), "script")
    stages["script"] = time.monotonic() - t
    pid, sc = st["project"]["id"], st["script"]
    print(f"    project {pid}: {st['script_words']}/{st['max_words']} words")
    print(f"    hook: {sc['hook']}")
    for line in sc["lines"]:
        print(f"      {line}")
    print(f"    cta:  {sc['cta']}")

    t = time.monotonic()
    if voice_file:
        print(f"[CREATE] 2/5 voice: upload {voice_file.name}")
        with voice_file.open("rb") as f:
            vj = _ok(c.post(f"/create/{pid}/voice", files={"file": (voice_file.name, f, "audio/wav")}), "voice upload")
    else:
        print("[CREATE] 2/5 voice: Kokoro TTS (no --voice-file given)")
        vj = _ok(c.post(f"/create/{pid}/tts", json={}), "tts")
    vj = wait_job(c, vj["id"], "voice")
    if vj["status"] != "done":
        raise Fail(f"voice failed: {vj['error']}")
    stages["voice"] = time.monotonic() - t
    vr = vj["result"]
    print(f"    {vr['duration']}s voice, {vr['word_count']} words, source={vr['source']}"
          + (f", voice={vr['voice']}" if vr.get("voice") else ""))
    if vr.get("warning"):
        print(f"    WARNING: {vr['warning']}")

    print("[CREATE] 3/5 visuals: 2 Pexels clips")
    t = time.monotonic()
    query = " ".join(topic.split()[:3])
    r = c.get("/create/stock", params={"q": query})
    if r.status_code == 503:
        print(f"    Pexels unavailable ({r.json()['detail']}); uploading 2 generated test clips instead")
        tmp = get_settings().tmp_dir
        for name, (w, h, pat) in {"e2e_v1.mp4": (1080, 1920, "testsrc2"), "e2e_v2.mp4": (1280, 720, "smptebars")}.items():
            p = make_test_clip(tmp / name, w, h, pat)
            with p.open("rb") as f:
                _ok(c.post(f"/create/{pid}/visuals", files={"file": (name, f, "video/mp4")}), "visual upload")
            p.unlink(missing_ok=True)
    else:
        results = _ok(r, "stock search")["results"]
        print(f"    search {query!r}: {len(results)} results, {sum(x['portrait'] for x in results)} portrait")
        picks = [x["id"] for x in results[:2]]
        if len(picks) < 2:
            raise Fail("Pexels returned fewer than 2 videos for this topic")
        _ok(c.post(f"/create/{pid}/stock", json={"ids": picks}), "stock pick")
    stages["visuals"] = time.monotonic() - t
    st = c.get(f"/create/{pid}").json()
    for v in st["visuals"]:
        print(f"    {v['n']}. {v['kind']} {v['width']}x{v['height']} {v['duration']}s"
              + (f"  [{v['attribution']['text']}]" if v.get("attribution") else ""))

    print(f"[CREATE] 4/5 render (captions={caption})")
    t = time.monotonic()
    rj = _ok(c.post(f"/create/{pid}/render", json={"caption_script": caption}), "render")
    rj = wait_job(c, rj["id"], "render")
    if rj["status"] != "done":
        raise Fail(f"render failed: {rj['error']}")
    stages["render"] = time.monotonic() - t

    print("[CREATE] 5/5 download")
    res = rj["result"]
    clip = res["clips"][0]
    out = get_settings().output_dir / f"e2e_create{rj['id']}.mp4"
    out.write_bytes(c.get(clip["url"]).raise_for_status().content)
    print(f"    {clip['encoder']}, {clip['render_seconds']}s, {clip['size_bytes'] / 1e6:.1f} MB, "
          f"cuts at {[round(x['end'], 1) for x in res['cuts'][:-1]]}, translit={res['translit_method']}")
    me = c.get("/me").json()
    summary("CREATE", stages, time.monotonic() - t_all, [
        f"credits left: {me['credits']} (Short costs {st['credits_per_short']})",
        *[f"attribution: {a['text']} ({a['pexels_url']})" for a in res["attribution"]],
        f"short: {out}"])


# ---------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="End-to-end runs against the running API + worker")
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--mode", choices=["clip", "create", "both"], default="clip")
    ap.add_argument("--video", type=Path, default=DEFAULT_VIDEO)
    ap.add_argument("--make-sample", action="store_true", help="CLIP: synthesise a ~3 min sample video and use it")
    ap.add_argument("--caption", choices=["original", "roman"], default=None,
                    help="default: original for CLIP, roman for CREATE")
    ap.add_argument("--topic", default="chai peene ke fayde aur nuksaan")
    ap.add_argument("--voice-file", type=Path, default=None, help="CREATE: your own recording instead of Kokoro")
    a = ap.parse_args(argv)
    apply_runtime_dirs()

    if a.mode in ("clip", "both"):
        if a.make_sample:
            t = time.monotonic()
            a.video = make_sample(get_settings().tmp_dir / "e2e_sample.mp4")
            print(f"sample video: {a.video} ({time.monotonic() - t:.1f}s to make, not counted)")
        if not a.video.is_file():
            print(f"error: video not found: {a.video}\n  pass --video <path> or use --make-sample", file=sys.stderr)
            return 2
    if a.voice_file and not a.voice_file.is_file():
        print(f"error: voice file not found: {a.voice_file}", file=sys.stderr)
        return 2

    with httpx.Client(base_url=a.base_url, timeout=600) as c:
        try:
            h = c.get("/health").raise_for_status().json()
        except httpx.HTTPError as e:
            print(f"error: API not reachable at {a.base_url} ({e.__class__.__name__}). Start it first.", file=sys.stderr)
            return 2
        print(f"health: whisper={h['whisper']['device']} ollama={h['ollama']['reachable']}")
        try:
            if a.mode in ("clip", "both"):
                run_clip(c, a.video, a.caption or "original")
            if a.mode in ("create", "both"):
                c.headers.pop("Authorization", None)
                run_create(c, a.topic, a.voice_file, a.caption or "roman")
        except Fail as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
