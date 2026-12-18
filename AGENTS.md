# AGENTS.md — Clip It

Rules for any agent or human working in this repo. Read fully before changing anything.

## Product
Name: **Clip It!** in the logo, tab title and landing headline; "Clip It" in running text, emails and the API title; `clipit` for package names, domains and handles. Internal identifiers (`clipper.db`, the `clipper_media` cookie, the `clipper_token` storage key) keep the old name on purpose: renaming them would move data or log users out for no visible gain.

A Hinglish Shorts studio with two modes:
1. **CLIP**: upload a long Hindi/Hinglish video → review/edit transcript → accept/adjust 3 AI-suggested clips → download vertical 1080x1920 clips with burned-in word-by-word captions (Devanagari or Roman Hinglish).
2. **CREATE**: enter a topic → AI-written Hinglish script (hook in first 3 s, 30–60 s) → edit → voice (own recording by default, Kokoro TTS optional) → visuals (own footage or Pexels stock) → captioned vertical Short with the same caption engine.

Users sign up (invite code optional), get free credits, buy credit packs, and see all jobs on one dashboard.

## Zero-cost rule
Every tool, library, model and service must be free and usable without a credit card. No paid APIs, no cloud AI APIs, no paid hosting. If something is not free: stop and ask.

## Machine
Windows 11, RTX 3050 6 GB, 16 GB RAM, PowerShell. Python 3.11 (`py -3.11`), Node LTS, FFmpeg 9.1 gyan.dev full (libass + h264_nvenc), Ollama local, cloudflared.
- Repo: `D:\PROJECTS\Claude\code2` (`backend/` = FastAPI + worker, `frontend/` = React + Vite + TypeScript + Tailwind)
- Footage: `D:\clips\raw`, `D:\clips\work`, `D:\clips\output`, temp `D:\clips\tmp`, models `D:\models\huggingface` (C: is nearly full: never write large files there)

## Fixed decisions (do not change)
- Fresh codebase. Never import older projects.
- FastAPI + SQLite. **No Redis, Celery or RQ.** Queue = SQLite `jobs` table + ONE `worker.py` process polling it. One GPU = one worker.
- faster-whisper: `large-v3-turbo` + `int8_float16` on cuda; `small` + `int8` on cpu fallback. `vad_filter=True`, `word_timestamps=True`. Load once per worker process.
- Local LLM only: Ollama HTTP API `http://localhost:11434`, model from env `OLLAMA_MODEL` (default `qwen2.5:7b`). JSON output mode, validate JSON, retry once on invalid JSON, then fall back (heuristic for clip suggestions, clear error for scripts). Short `keep_alive` so the LLM frees GPU memory for Whisper. Only text goes to the LLM — never audio or video.
- ffmpeg via subprocess **argument lists**, never `shell=True`. `h264_nvenc` with automatic `libx264` fallback.
- Captions: one shared `.ass` engine for both modes (max 4 words or 1.2 s per chunk, active word yellow, white text with black outline, Noto Sans / Noto Sans Devanagari).
- Roman captions: transliterate Devanagari keeping per-word timestamps; word count must not change. Local LLM with rule-based fallback (ask before adding a library).
- CREATE voice: user's own recording is default. Kokoro TTS optional; test Hindi quality and warn if poor.
- Stock footage: Pexels API only (free key, `PEXELS_API_KEY`). Store each clip's attribution in the job; show "Video by <author> on Pexels" on the result page.
- Auth: email/password, bcrypt, short-lived JWT, single-use invite codes (optional at signup since 2026-12-18, owner's decision; a typed code must be valid; `INVITE_REQUIRED=true` makes them mandatory again; code-less signups limited to 3 per visitor per day), "I am 18 or older" checkbox at signup. Every resource checks ownership (wrong owner = **404**).
- Credits: CLIP = 1 credit per minute of source video; CREATE = 5 credits per rendered Short. 30 free credits on signup. **Credit ledger table** (never just a balance column). Packs: 100 credits Rs 199, 300 credits Rs 499 (config values). Deduct only on success.
- Payments: Razorpay **TEST MODE** only. Server-side order creation, server-side signature verification, credits only after verification, idempotent webhook (replay never adds credits twice).
- Hosting: FastAPI serves `frontend/dist` as static files on the same origin (one URL, no CORS in prod). Exposed via Cloudflare quick tunnel. No Vercel, no paid hosting, no domain.
- All config from `backend/.env` via `config.py`. Secrets never printed, logged or committed. `.gitignore` covers venv, node_modules, .env, *.db, dist.

## Not in scope — never build
AI image/video generation (no ComfyUI, no diffusion), cloud AI APIs, YouTube upload/API, social posting, Google sign-in, teams, analytics beyond the dashboard.

## Working rules
- Work in phases, in order. End of each phase: run it, run tests, show output, list changed files, then STOP and wait for "next".
- "skip create" → drop PHASE 4 and the Create tab in PHASE 5.
- Small, focused changes. Explain non-obvious choices in one line each.
- Ask before adding any dependency not implied above; confirm it is free and open source.
- On failure: show the exact error and diagnosis before fixing.
- Write a test for every bug fixed.

## Phases
0. Setup — AGENTS.md, config, db schema, /health, venv, pinned requirements, .env.example, .gitignore.
1. Auth, upload, transcription.
2. Render engine (`app/render.py`).
3. Clip mode API + `scripts/e2e.py`.
4. Create mode API.
5. Frontend.
6. Billing and admin. (2026-11-30: owner postponed billing — admin built, Razorpay/pricing/payment history not yet.)
7. Hardening.
8. Deploy (free).
