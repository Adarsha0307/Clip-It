<p align="center"><img src="frontend/public/brand/clipit-logo.svg" alt="Clip It! - Hinglish Shorts studio" width="460"></p>

# Clip It!

**A Hinglish YouTube Shorts studio that runs entirely on your own PC.** Turn long Hindi/Hinglish videos into
captioned vertical clips, or turn a script into a finished Short in one click. No cloud AI, no paid APIs.

|Features|Flow|
|-|-|
| **Clip** | Upload a long video → fix the transcript → pick or adjust 3 AI-suggested moments → download 1080x1920 clips with word-by-word captions (Devanagari or Roman Hinglish). |
| **Create** | Paste a script (or type a topic) → AI voice, animated title graphics and captions are made automatically → edit anything → download the Short. |

Users sign up (an invite code is optional), get free credits, and see every job on one dashboard. An admin page manages
users, credits and invite codes.

---

## Features

**Clip mode**
- Transcription with faster-whisper on the GPU (`large-v3-turbo`), word-level timestamps
- Automatic language detection: Hindi/Hinglish (Devanagari) or English (with punctuation)
- Transcript editor: fix misheard words without breaking caption timing
- 3 non-overlapping 20–60 s clip suggestions from a local LLM, starting and ending on full sentences
  (speech-pace heuristic as a fallback)
- Per-clip framing for wide videos: **Fit** (blurred background) or **Left / Center / Right** crop, with a 9:16
  preview box on the player
- Captions in Devanagari or Roman Hinglish (local transliteration, rule-based fallback)

**Create mode**
- Paste a script, or give a topic and let the local LLM write a Hinglish script with a 3-second hook
- One click makes: AI voice (Kokoro, read line by line) → one animated title scene per line, timed to the voice →
  captions → 1080x1920 video
- Then edit: script, record your own voice in the browser, upload your own clips, fix caption words, **Update video**
- Optional Pexels stock footage (needs a free API key)

**Everywhere**
- One shared caption engine: max 4 words / 1.2 s per chunk, active word yellow, white text with black outline
- NVENC hardware encoding with automatic libx264 fallback
- Credits as a ledger (charged only when a job succeeds), per-user limits, admin page
- Files deleted after 48 hours; nothing is ever posted to anyone's channel

## How it works

```mermaid
flowchart LR
    B[Browser<br/>React + Vite] -->|HTTP| A[FastAPI]
    A -->|jobs table| D[(SQLite)]
    W[worker.py<br/>one per GPU] -->|polls| D
    W --> WH[faster-whisper<br/>GPU]
    W --> FF[ffmpeg<br/>NVENC / libx264]
    W --> K[Kokoro TTS<br/>CPU]
    A --> O[Ollama<br/>local LLM]
    W --> O
```

- **No Redis/Celery:** the queue is the SQLite `jobs` table, processed by exactly one `worker.py`.
- **Only text goes to the LLM** (scripts, headlines, transliteration), never audio or video.
- All configuration comes from `backend/.env`.

## Tech stack

| Part | Tools |
|---|---|
| Backend | Python 3.11, FastAPI, SQLite, bcrypt, JWT |
| Speech | faster-whisper (CTranslate2, CUDA 12) |
| LLM | Ollama with `qwen2.5:7b` (any local instruct model can be set in `.env`) |
| Voice | kokoro-onnx (Kokoro-82M, Hindi voices), CPU |
| Video | FFmpeg (libass, h264_nvenc), Noto Sans / Noto Sans Devanagari |
| Frontend | React 19, Vite, TypeScript, Tailwind CSS |

Everything is free and runs locally. No credit card is needed for any part.

---

## Requirements

- **Windows 10/11** (the project is developed on Windows 11 with PowerShell)
- **Python 3.11** (`py -3.11`)
- **Node.js LTS** (developed with Node 24)
- **FFmpeg full build** with libass and NVENC, on `PATH` (e.g. the [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) full build)
- **Ollama** ([ollama.com](https://ollama.com)), with a model pulled
- **NVIDIA GPU recommended** (developed on an RTX 3050 6 GB). Without one, Whisper runs on the CPU (`small` model) and
  encoding uses libx264, which is much slower.
- About **10 GB free disk** for the Python packages and models, plus space for videos

## Setup

Run these in PowerShell. Replace `<repo>` with the folder you cloned into.

**1. Clone**

```powershell
git clone https://github.com/Adarsha0307/Clip-It.git
```

**2. Backend: virtual environment and packages** (includes the CUDA 12 libraries; a large download)

```powershell
cd <repo>\backend
```

```powershell
py -3.11 -m venv venv
```

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

**3. Configuration**

```powershell
Copy-Item .env.example .env
```

Open `backend\.env` and set at least:
- `JWT_SECRET`: a random string of 32+ characters. Generate one with:

  ```powershell
  py -3.11 -c "import secrets; print(secrets.token_urlsafe(48))"
  ```
- `ADMIN_EMAIL`: the email you'll sign up with (that account gets the Admin page)
- The storage folders (`RAW_DIR`, `WORK_DIR`, `OUTPUT_DIR`, `TMP_DIR`, `MODEL_CACHE_DIR`) if you don't want them on `D:\`

**4. Local AI model**

```powershell
ollama pull qwen2.5:7b
```

**5. AI voice files (optional, needed for one-click Create)**

Download `kokoro-v1.0.onnx` and `voices-v1.0.bin` from the
[kokoro-onnx model release](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) and put them
where `KOKORO_MODEL_PATH` / `KOKORO_VOICES_PATH` in `.env` point (default `D:\models\kokoro\`).

**6. Frontend packages**

```powershell
cd <repo>\frontend
```

```powershell
npm install
```

The Whisper model (~1.6 GB) downloads automatically the first time the worker starts.

## Running

Use **four PowerShell windows** and keep them open.

| Window | Folder | Command |
|---|---|---|
| 1. Local AI | any | `ollama serve` |
| 2. API | `<repo>\backend` | `.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000` |
| 3. Worker (exactly one) | `<repo>\backend` | `.\venv\Scripts\python.exe worker.py` |
| 4. Website | `<repo>\frontend` | `npm run dev` |

Then open **http://localhost:5173**.

Check that everything is healthy (you want `"device":"cuda"` and `"reachable":true`):

```powershell
Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/health | Select-Object -ExpandProperty Content
```

To stop, press **Ctrl+C** in each window.

## First login

Sign up at http://localhost:5173 using the email you put in `ADMIN_EMAIL`. That account sees the **Admin**
page, where you can give credits and create invite codes.

Invite codes are optional: people can sign up without one (at most 3 accounts per visitor per day). To make the
app invite-only again, set `INVITE_REQUIRED=true` in `backend\.env`. Codes can also be made from `<repo>\backend`:

```powershell
.\venv\Scripts\python.exe scripts\create_invite.py 3
```

## Credits

| Action | Cost |
|---|---|
| Sign-up bonus | +30 credits |
| Clip mode | 1 credit per started minute of source video (rendering included) |
| Create mode | 5 credits per finished Short |

Credits are only taken when a job succeeds. All amounts are settings in `.env`.

## Tests

From `<repo>\backend`:

```powershell
.\venv\Scripts\python.exe -m pytest -q
```

- Fast tests only (no GPU, Ollama or real media):

  ```powershell
  .\venv\Scripts\python.exe -m pytest -q -m "not gpu and not ollama and not e2e"
  ```
- Tests marked `gpu` / `ollama` skip themselves when CUDA or Ollama isn't available.
- Full pipeline against the running API and worker: `scripts\e2e.py --mode both --make-sample`

Frontend type check, from `<repo>\frontend`:

```powershell
npx tsc -b
```

## Useful scripts (`backend\scripts`)

| Script | What it does |
|---|---|
| `create_invite.py [n]` | Prints `n` new single-use invite codes |
| `render_clip.py --job <id>` | Renders one clip from a transcribed job (`--force-x264` to skip NVENC) |
| `e2e.py` | End-to-end run of Clip and/or Create against the running app |
| `cleanup.py [--dry-run]` | Deletes files older than `RETENTION_HOURS` now (the worker also does this hourly) |

## Project structure

```
backend/
  app/            FastAPI app: auth, jobs, clips, create, admin, render engine, transcription, LLM, TTS
  scripts/        command-line helpers (see above)
  tests/          pytest suite (one file per area)
  assets/fonts/   Noto Sans + Noto Sans Devanagari (SIL Open Font License)
  worker.py       the single job worker
  .env.example    all settings, with comments
frontend/
  src/pages/      Landing, Auth, Dashboard, Clip, Create, Admin
  src/components/ shared UI, players, recorder, transcript editor
AGENTS.md         project rules and fixed decisions
tools/brand/      logo generator (make_logos.py); outputs in frontend/public/brand/
```

## Privacy and security

- All AI (speech-to-text, LLM, voice) runs on the local machine. Only text is sent to the local LLM.
- Uploaded and generated files are deleted after 48 hours.
- Passwords hashed with bcrypt; short-lived JWTs; every resource is owner-only (others get 404).
- Security headers and CSP, request size limits, login and invite-code throttling, per-user job limits.
- Secrets live only in `backend/.env`, which is never committed.

## Known limits

- The PC must stay on while the app is used; one GPU processes one job at a time.
- The Kokoro AI voice is understandable but can sound robotic. A user's own recording sounds much better.
- `qwen2.5:7b` writes imperfect Hinglish; treat AI scripts as a first draft. A stronger local model can be set
  with `OLLAMA_MODEL`.
- Pexels stock footage needs an API key; Pexels has paused new key issuance at times.
- Billing (Razorpay test mode) is not built yet, and public hosting (Cloudflare tunnel) is planned but not done.

## Status

| Phase | State |
|---|---|
| 0–5: setup, auth, transcription, render engine, Clip API, Create API, frontend | Done |
| 6: admin | Done (billing: yet to set up) |
| 7: hardening | Done |
| 8: free deploy (frontend served by FastAPI, Cloudflare quick tunnel) | Planned |

## Licence

All rights reserved. This repository is not open source; please ask before reusing the code.

The bundled Noto fonts are under the SIL Open Font License (`backend/assets/NOTO-FONTS-OFL.txt`).
