"""Single worker process: polls the SQLite jobs table. One GPU = one worker.

Run: venv\\Scripts\\python.exe worker.py
Job handlers are registered in HANDLERS (added in later phases).
"""
import json
import logging
import signal
import time
import traceback

from app import tasks
from app.config import apply_runtime_dirs, get_settings
from app.db import connect, init_db

log = logging.getLogger("worker")

# kind -> callable(conn, job_row) -> result dict
HANDLERS: dict = {
    "transcribe": tasks.transcribe_job,
    "render": tasks.render_job,
    "create_voice": tasks.create_voice_job,
    "create_render": tasks.create_render_job,
}

_stop = False


def _handle_sigint(*_):
    global _stop
    _stop = True
    log.info("stopping after current job...")


def claim_next(conn):
    """Atomically move the oldest queued job to running. Returns the row or None."""
    conn.execute("BEGIN IMMEDIATE")  # write lock: no double-claim even if a 2nd worker started by mistake
    try:
        row = conn.execute(
            "SELECT * FROM jobs WHERE status='queued' ORDER BY id LIMIT 1"
        ).fetchone()
        if row is None:
            conn.execute("COMMIT")
            return None
        conn.execute(
            "UPDATE jobs SET status='running', started_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'),"
            " updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
            (row["id"],),
        )
        conn.execute("COMMIT")
        return row
    except Exception:
        conn.execute("ROLLBACK")
        raise


def finish(conn, job_id: int, *, error: str | None = None, result: dict | None = None):
    conn.execute(
        "UPDATE jobs SET status=?, error=?, result=COALESCE(?, result), progress=CASE WHEN ? IS NULL THEN 100 ELSE progress END,"
        " finished_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'), updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
        ("failed" if error else "done", error, json.dumps(result) if result is not None else None, error, job_id),
    )


def run_once(conn) -> bool:
    job = claim_next(conn)
    if job is None:
        return False
    handler = HANDLERS.get(job["kind"])
    if handler is None:
        finish(conn, job["id"], error=f"Unknown job kind: {job['kind']}")
        return True
    try:
        result = handler(conn, job)
        finish(conn, job["id"], result=result or {})
    except Exception as e:  # store a readable error, keep the worker alive
        log.error("job %s failed: %s\n%s", job["id"], e, traceback.format_exc())
        finish(conn, job["id"], error=str(e) or e.__class__.__name__)
    return True


def warm_up() -> None:
    """Load Whisper once at startup so the first job doesn't sit at 5% while the model loads.
    The model stays resident after the first job anyway, so this costs no extra VRAM in steady state."""
    from app import transcribe

    t0 = time.time()
    try:
        lm = transcribe.get_model()
        log.info("whisper ready: %s on %s (%s) in %.1fs", lm.name, lm.device, lm.compute_type, time.time() - t0)
    except Exception as e:  # don't die: the first job retries the load and stores a readable error
        log.error("whisper warm-up failed: %s", e)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    signal.signal(signal.SIGINT, _handle_sigint)
    s = get_settings()
    init_db()
    apply_runtime_dirs(s)  # before any faster_whisper import
    warm_up()
    conn = connect()
    log.info("worker started, polling every %.1fs (db=%s)", s.worker_poll_seconds, s.db_path.name)
    while not _stop:
        if not run_once(conn):
            time.sleep(s.worker_poll_seconds)
    conn.close()


if __name__ == "__main__":
    main()
