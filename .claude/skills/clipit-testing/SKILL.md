---
name: clipit-testing
description: Testing rules and recipes for the Clip It repo - where tests go, shared fixtures, gpu/ollama/e2e markers, how to run fast vs real-hardware vs end-to-end suites, regression-test convention, and what to paste as proof at the end of a phase. Use whenever writing, running, fixing or reviewing tests in this repo.
---

# Clip It — testing skill

For running the app itself, see the `clipit` skill. This one covers tests only.

## Run (PowerShell, from `backend\`)
```powershell
.\venv\Scripts\python.exe -m pytest -q                          # everything; gpu/ollama/e2e tests skip if unavailable
.\venv\Scripts\python.exe -m pytest -q -m "not gpu and not ollama and not e2e"   # fast, no hardware or services
.\venv\Scripts\python.exe -m pytest -q -m "gpu or ollama"       # real CUDA + Ollama only
.\venv\Scripts\python.exe -m pytest -q -m e2e                   # real media pipeline (slow)
.\venv\Scripts\python.exe -m pytest -q tests\test_worker.py     # one area
.\venv\Scripts\python.exe -m pytest -v -k ledger                # by name
```
`pytest.ini` adds `-rs`, so every skip prints its reason. Treat a skipped `gpu`, `ollama` or `e2e` test as **not verified**, and say so in the phase report.

## Layout: one file per area
| File | Area |
|---|---|
| `tests/conftest.py` | isolation fixture, shared fixtures, marker skip logic. No tests here |
| `tests/test_config.py` | Settings / `.env` / runtime dirs |
| `tests/test_health.py` | `/health`, device resolution, real CUDA/Ollama checks |
| `tests/test_db.py` | schema constraints (ledger idempotency, 18+, invite single-use) |
| `tests/test_worker.py` | queue claim, dispatch, failure handling, warm-up |
| `tests/test_auth.py` | signup (invite, 18+), login, JWT expiry/tamper, /me, admin flag |
| `tests/test_upload.py` | POST /jobs validation (fake/no-audio/too long/too big), credits + reservations, ownership 404 |
| `tests/test_transcribe.py` | transcribe job (mocked + real GPU), files, progress, charge-once, cache-first model load |

When a phase adds an area, add a matching file rather than growing an existing one. Planned:
`test_render.py` + `test_captions.py` (P2) · `test_suggest.py` + `test_transcript_edit.py` (P3) · `test_create.py` (P4) · `test_billing.py` + `test_admin.py` (P6) · `test_limits.py` + `test_security.py` (P7).
Name files after the **area** they test, never after a phase (`test_phase1.py` is wrong).

## Isolation (automatic)
The autouse `temp_env` fixture gives each test its own `DB_PATH`, raw/work/output/tmp dirs under `tmp_path`. It also restores `os.environ` and `tempfile.tempdir` afterwards. Never touch `D:\clips\*` or `backend\clipper.db` from a test. The **one exception**: `e2e` tests may *read* fixture media from `D:\clips\raw`, but write only under `tmp_path`.

Tests start from **code defaults**. `temp_env` stops Settings from reading `backend\.env` and clears every Settings variable inherited from the shell, so a local `.env` tweak can never break the suite. To test a setting, `monkeypatch.setenv(...)` and then call `config.get_settings.cache_clear()`.
The `gpu` / `ollama` skip checks run *before* that fixture, so they reflect the machine's real config (`.env` and shell). That's intended: they answer "is the hardware or service really available here?".

## Shared fixtures
- `db`: initialised schema and an open connection to the per-test DB.
- `make_user(email=None) -> id`: inserts a valid user (age confirmed).
- `client`: TestClient with lifespan, against the per-test DB.
- `invite()`: a fresh unused invite code. `signup(email=None)`: auth headers for a new user with 30 credits.
- `make_video(seconds=3, audio=True, name="v.mp4")`: a tiny real MP4 made with ffmpeg lavfi in `tmp_path`.
- `fake_mp4`: random bytes named `.mp4`. `fixture_video`: `D:\clips\raw\test-5min.mp4`, skipping if missing.
- The real-speech GPU test synthesises English with the Windows SAPI voice (`_speech_video` in `test_transcribe.py`). Use it when you need real words without user media.
- `JWT_SECRET` is set to a long test-only value by `temp_env`. A test that reads `.env` values for it must `monkeypatch.delenv("JWT_SECRET")` first, because real env vars override `.env`.
- Add new shared fixtures to `conftest.py` only once two or more files need them.

## Markers
| Marker | Use when the test needs | Skips when |
|---|---|---|
| `gpu` | real CUDA (Whisper on cuda, NVENC) | `whisper_device()` is not cuda |
| `ollama` | the real local LLM | Ollama is down or the model is not pulled |
| `e2e` | real media through the full pipeline | the fixture video is missing (fixture-level skip) |

Unmarked tests must pass on any machine, with no GPU, no Ollama, no network and no media. Mock at the boundary instead: monkeypatch `ctranslate2.get_cuda_device_count`, `health.missing_cuda_dlls`, the Ollama HTTP call, the ffmpeg runner, and the Pexels/Razorpay HTTP calls.

## Conventions
- **Regression tests:** every bug fixed gets a test whose docstring starts with `Bug:` and says what broke. Find them with `Select-String -Path tests\*.py -Pattern 'Bug:'`.
- **Ownership:** every endpoint that takes a resource id needs a test that another user gets **404** (not 403).
- **Credits:** test both sides. A success deducts exactly once; a failure deducts nothing; a replayed webhook credits once.
- **External services are never called in unmarked tests:** no real Pexels, Razorpay or Hugging Face downloads. Razorpay tests compute a valid HMAC with a test secret and a tampered one.
- **Prove constraints in the DB when possible** (unique indexes, CHECKs), not just in Python. `test_db.py` asserts the `IntegrityError`.
- **Worker handlers:** call `worker.run_once(db)` directly with `monkeypatch.setitem(worker.HANDLERS, ...)`. Never start the polling loop in a test.
- **ffmpeg / media:** generate tiny inputs on the fly into `tmp_path` (`ffmpeg -f lavfi -i testsrc=d=2 -f lavfi -i sine=d=2 ...`) instead of committing media. Commit no media files.
- **Timing:** e2e tests print wall time and the encoder used (`h264_nvenc` or `libx264`) so the phase report can quote them.
- Keep the fast suite under about 30 s.

## Phase-end proof (paste all of it)
1. `pytest -q` final line, and every skip reason.
2. `pytest -q -m "gpu or ollama"` result (it must not be all skips on this machine).
3. For phases with media: `pytest -q -m e2e`, with timings.
4. A list of the new `Bug:` tests added this phase.

## Pitfalls already hit
- The BOM in `.env` (PowerShell 5.1) and the `extra="ignore"` comment bug are both covered in `test_config.py`. Keep those tests.
- `HF_HOME` / `TEMP` are process-wide. Tests that call `apply_runtime_dirs()` rely on `temp_env` restoring them; don't bypass that fixture.
- The venv has no `pytest.exe`. Always run `python -m pytest`.
