---
name: clipit
description: How to run, test, verify and extend the Clip It repo (FastAPI + SQLite job queue + single GPU worker, faster-whisper, Ollama, ffmpeg/NVENC, React frontend) on this Windows machine. Use whenever working in this repo - starting the API or worker, running tests, adding a job kind, touching Whisper/CUDA, ffmpeg, credits, or moving to the next phase.
---

# Clip It — working skill

**Read `AGENTS.md` first.** It holds the product spec, fixed decisions and phase plan; they override anything here. This skill is the practical "how": commands, layout and the pitfalls already hit on this machine.

## Phase discipline
- Find the current phase from the user's last "next". Work only on that phase.
- At the end of a phase: run it, run all tests, show the real output, list the files changed, then **stop and wait for "next"**.
- Ask before adding any dependency `AGENTS.md` does not imply, and say its licence.
- For every bug fixed, add a regression test whose docstring starts with `Bug:`.

## Layout
| What | Where |
|---|---|
| Repo root | `D:\PROJECTS\Claude\code2` |
| Backend (run everything from here) | `backend\` — `app\`, `tests\`, `worker.py`, `venv\`, `.env`, `clipper.db` |
| Frontend (Phase 5) | `frontend\` |
| Footage | `D:\clips\raw`, `D:\clips\work`, `D:\clips\output` |
| Temp (uploads, ffmpeg) | `D:\clips\tmp` |
| Whisper weights (`HF_HOME`) | `D:\models\huggingface` |

Backend modules: `app/config.py` (Settings from `.env`, `apply_runtime_dirs()`, `check_secrets()`), `app/db.py` (schema; the `jobs` table is the queue), `app/gpu.py` (registers the CUDA DLLs), `app/health.py`, `app/main.py`, `app/security.py` (bcrypt, JWT, `current_user`), `app/auth.py` (signup/login/me), `app/credits.py` (ledger: balance, reserved, available, `charge_job`), `app/media.py` (ffprobe/ffmpeg), `app/jobs.py` (upload, list, get, transcript; `get_owned_job` returns 404 for the wrong owner), `app/transcribe.py` (Whisper singleton, cache-first load), `app/tasks.py` (job handlers), `worker.py` (warm-up, then claims jobs and dispatches through `HANDLERS`).

- Invite codes, until Phase 6: `.\venv\Scripts\python.exe scripts\create_invite.py 3`
- The API refuses to start without a `JWT_SECRET` of at least 32 characters in `.env`.
- Credits: an upload checks `available` (balance minus queued/running reservations). The ledger row is written only when the job succeeds.
- The worker loads Whisper at startup (about 20 s). Wait for the "whisper ready" log line before timing jobs.

## Commands (PowerShell, from `backend\`)
```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload   # API
.\venv\Scripts\python.exe worker.py                                                      # worker (exactly one)
.\venv\Scripts\python.exe -m pytest -q                                                   # tests
Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/health | Select -Expand Content # health
```
- Always run tools as `python -m <tool>`. The venv's packages were copied in offline, so `venv\Scripts` has no `uvicorn.exe` or `pytest.exe` launchers (only `pip` and `python`).
- To start the API and worker inside a single tool call (verification), use `Start-Process -PassThru -WindowStyle Hidden`, redirect logs to `D:\clips\tmp\*.log`, wait about 5 s, call `/health`, then `Stop-Process` both.
- A healthy `/health` reports `whisper.device = "cuda"` and `ollama.reachable = true`. If you see `device: cpu` with `reason: missing ...dll`, the CUDA wheels are missing (see below).

## Adding a worker job kind
1. Write `handler(conn, job_row) -> dict`. The returned dict is stored in `jobs.result` (JSON). Raise an exception with a readable message to fail the job.
2. Register it in `HANDLERS` in `worker.py`.
3. Update `jobs.progress` (0–100) while it runs.
4. Charge credits **only on success**, by inserting a `credit_ledger` row with `job_id`. The unique index prevents a double charge.
5. Import heavy libraries (faster_whisper) **inside** the handler or after `apply_runtime_dirs()` and `register_cuda_dll_dirs()`. Never import them at module top level.
6. Load the Whisper model once per process (a module-level lazy singleton), not once per job.

## Hard-won pitfalls on this machine
- **C: is nearly full.** Never write large files to C:. Uploads and ffmpeg temp files go through `TMP_DIR`. When running pip, set `$env:TEMP='D:\clips\tmp'; $env:TMP=$env:TEMP; $env:PIP_NO_CACHE_DIR='1'` first.
- **CUDA on Windows:** CTranslate2 needs cuBLAS 12 + cuDNN 9. They come from the pinned `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` wheels. `app.gpu.register_cuda_dll_dirs()` must run before faster_whisper is imported. cuDNN loads its sub-libraries through PATH, which that function also sets.
- **`HF_HOME` is read at import time.** Call `apply_runtime_dirs()` before importing `faster_whisper` or `huggingface_hub`, or the model downloads again to C:.
- **PowerShell 5.1** `Set-Content -Encoding utf8` writes a BOM. Config tolerates it (`utf-8-sig`), but for files other tools read, prefer `[IO.File]::WriteAllText($p, $t, (New-Object Text.UTF8Encoding $false))`.
- **Never put a trailing comment inside a multi-argument line** in `config.py`. That is how `extra="ignore"` got commented out once.
- **PyPI connectivity is flaky** (TLS handshake timeouts). If pip reports `from versions: none`, test with Python's `urllib` before blaming the version pins. Don't retry in a loop; report it to the user.
- **Deletions:** the agent's shell refuses `Remove-Item` on top-level drive folders (`C:\x`, `D:\dev\...`). Give the user the exact command instead of working around the refusal.
- **ffmpeg:** pass argument lists to `subprocess.run`, never `shell=True`. Use `h264_nvenc` and retry with `libx264` if it fails. In the subtitles filter, escape the Windows drive colon and backslashes (`C\:/path/file.ass`).
- **VRAM is 6 GB.** Whisper large-v3-turbo int8_float16 uses about 1.2 GB. Ollama uses `keep_alive` 30 s, so the LLM unloads before Whisper needs the memory. Never run two GPU workers.

## Verification checklist (before saying a phase is done)
- [ ] `pytest -q` shows all tests passing, and the real output is pasted
- [ ] the API and worker both start, and `/health` is pasted
- [ ] the phase's own demo ran (e.g. upload → transcript), with timings where relevant
- [ ] `git status --short` lists the changed files; `.env`, `venv`, `*.db`, `dist` must not appear
- [ ] no secrets in output or logs
