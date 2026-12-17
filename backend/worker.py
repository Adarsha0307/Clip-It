"""Single worker process: polls the SQLite jobs table. One GPU = one worker.

Run: venv\\Scripts\\python.exe worker.py
Job handlers are registered in HANDLERS (added in later phases).
"""
import json
import logging
import signal
import time
import traceback

from app import cleanup, tasks
from app.config import apply_runtime_dirs, get_settings
from app.db import connect, init_db
from app.errors import readable_error

log = logging.getLogger("worker")

# kind -> callable(conn, job_row) -> result dict
HANDLERS: dict = {
    "transcribe": tasks.transcribe_job,
    "render": tasks.render_job,
    "create_voice": tasks.create_voice_job,
    "create_render": tasks.create_render_job,
    "create_auto": tasks.create_auto_job,
}

_stop = False
MAX_ATTEMPTS = 2           # a job that was interrupted twice (worker crash/restart) fails instead of looping
CLEANUP_EVERY_S = 3600     # delete files older than RETENTION_HOURS once an hour
LOOP_ERROR_PAUSE_S = 5     # e.g. "database is locked": wait, then keep polling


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
            "UPDATE jobs SET status='running', attempts=attempts+1, started_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'),"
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
    except Exception as e:  # store a readable, path-free error; the full traceback goes to the log only
        log.error("job %s failed: %s\n%s", job["id"], e, traceback.format_exc())
        if conn.in_transaction:  # a handler failed mid-transaction: don't leave the connection locked
            conn.execute("ROLLBACK")
        finish(conn, job["id"], error=readable_error(e))
    return True


def recover_stuck(conn) -> tuple[int, int]:
    """At startup nothing can really be running (one worker): jobs left 'running' were interrupted.
    Re-queue them, unless they were already interrupted MAX_ATTEMPTS times. Returns (requeued, failed)."""
    failed = conn.execute(
        "UPDATE jobs SET status='failed', error=?, finished_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'),"
        " updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE status='running' AND attempts>=?",
        ("This job was interrupted twice while processing. Please try again.", MAX_ATTEMPTS)).rowcount
    requeued = conn.execute(
        "UPDATE jobs SET status='queued', progress=0, started_at=NULL,"
        " updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE status='running'").rowcount
    if requeued or failed:
        log.warning("recovered interrupted jobs: %d re-queued, %d failed (interrupted %d times)",
                    requeued, failed, MAX_ATTEMPTS)
    return requeued, failed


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
    recover_stuck(conn)
    last_cleanup = 0.0
    log.info("worker started, polling every %.1fs (db=%s)", s.worker_poll_seconds, s.db_path.name)
    while not _stop:
        try:
            if time.monotonic() - last_cleanup >= CLEANUP_EVERY_S:
                last_cleanup = time.monotonic()
                cleanup.run(conn)
            if not run_once(conn):
                time.sleep(s.worker_poll_seconds)
        except Exception as e:  # never let one bad poll (locked DB, disk full...) kill the only worker
            log.error("worker loop error: %s\n%s", e, traceback.format_exc())
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            time.sleep(LOOP_ERROR_PAUSE_S)
    conn.close()


if __name__ == "__main__":
    main()
