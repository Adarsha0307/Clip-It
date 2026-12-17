"""SQLite job queue: claiming, dispatch, failure handling."""
import worker


def _job(db, uid, kind="nope"):
    return db.execute("INSERT INTO jobs(user_id,mode,kind) VALUES(?,'clip',?)", (uid, kind)).lastrowid


def test_empty_queue_returns_false(db):
    assert worker.run_once(db) is False


def test_unknown_kind_fails_readably(db, make_user):
    jid = _job(db, make_user())
    assert worker.run_once(db) is True
    row = db.execute("SELECT status,error FROM jobs WHERE id=?", (jid,)).fetchone()
    assert row["status"] == "failed" and "Unknown job kind" in row["error"]
    assert worker.run_once(db) is False


def test_handler_success_stores_result(db, make_user, monkeypatch):
    monkeypatch.setitem(worker.HANDLERS, "ok", lambda conn, job: {"path": "x.mp4"})
    jid = _job(db, make_user(), "ok")
    worker.run_once(db)
    row = db.execute("SELECT status,result,progress,finished_at FROM jobs WHERE id=?", (jid,)).fetchone()
    assert row["status"] == "done" and '"x.mp4"' in row["result"]
    assert row["progress"] == 100 and row["finished_at"]


def test_handler_exception_is_stored_and_worker_survives(db, make_user, monkeypatch):
    def boom(conn, job):
        raise RuntimeError("ffmpeg exited 1: bad input")

    monkeypatch.setitem(worker.HANDLERS, "boom", boom)
    monkeypatch.setitem(worker.HANDLERS, "ok", lambda conn, job: {})
    uid = make_user()
    bad, good = _job(db, uid, "boom"), _job(db, uid, "ok")
    worker.run_once(db)
    worker.run_once(db)
    rows = {r["id"]: r for r in db.execute("SELECT id,status,error FROM jobs")}
    assert rows[bad]["status"] == "failed" and "bad input" in rows[bad]["error"]
    assert rows[good]["status"] == "done"


def test_warm_up_failure_does_not_kill_worker(monkeypatch):
    from app import transcribe

    def broken():
        raise RuntimeError("out of VRAM")

    monkeypatch.setattr(transcribe, "get_model", broken)
    worker.warm_up()  # logs, does not raise


def test_jobs_claimed_oldest_first(db, make_user, monkeypatch):
    seen = []
    monkeypatch.setitem(worker.HANDLERS, "ok", lambda conn, job: seen.append(job["id"]) or {})
    uid = make_user()
    ids = [_job(db, uid, "ok") for _ in range(3)]
    while worker.run_once(db):
        pass
    assert seen == ids


# ---------------------------------------------------------------- hardening: recovery + readable errors

def test_claim_counts_attempts(db, make_user, monkeypatch):
    monkeypatch.setitem(worker.HANDLERS, "ok", lambda conn, job: {})
    jid = _job(db, make_user(), "ok")
    worker.run_once(db)
    assert db.execute("SELECT attempts FROM jobs WHERE id=?", (jid,)).fetchone()[0] == 1


def test_stuck_running_jobs_requeued_at_startup(db, make_user):
    uid = make_user()
    stuck = _job(db, uid, "ok")
    db.execute("UPDATE jobs SET status='running', attempts=1, progress=40, started_at='x' WHERE id=?", (stuck,))
    requeued, failed = worker.recover_stuck(db)
    row = db.execute("SELECT status, progress, started_at FROM jobs WHERE id=?", (stuck,)).fetchone()
    assert (requeued, failed) == (1, 0)
    assert row["status"] == "queued" and row["progress"] == 0 and row["started_at"] is None


def test_job_interrupted_twice_fails_instead_of_looping(db, make_user):
    jid = _job(db, make_user(), "ok")
    db.execute("UPDATE jobs SET status='running', attempts=2 WHERE id=?", (jid,))
    assert worker.recover_stuck(db) == (0, 1)
    row = db.execute("SELECT status, error FROM jobs WHERE id=?", (jid,)).fetchone()
    assert row["status"] == "failed" and "interrupted twice" in row["error"]


def test_recover_leaves_other_jobs_alone(db, make_user):
    uid = make_user()
    q, d = _job(db, uid, "ok"), _job(db, uid, "ok")
    db.execute("UPDATE jobs SET status='done' WHERE id=?", (d,))
    assert worker.recover_stuck(db) == (0, 0)
    assert [r[0] for r in db.execute("SELECT status FROM jobs ORDER BY id")] == ["queued", "done"]


def _fail_with(db, make_user, monkeypatch, exc):
    def boom(conn, job):
        raise exc

    monkeypatch.setitem(worker.HANDLERS, "boom", boom)
    jid = _job(db, make_user(), "boom")
    worker.run_once(db)
    return db.execute("SELECT error FROM jobs WHERE id=?", (jid,)).fetchone()[0]


def test_stored_errors_never_contain_server_paths(db, make_user, monkeypatch):
    """Bug: raw exception text was stored and shown, e.g. ffmpeg stderr containing the server path of a .ass file."""
    from app.media import MediaError

    err = _fail_with(db, make_user, monkeypatch,
                     MediaError(r"Render failed (libx264 failed: D:\clips\work\job_1\clip_1.ass: No such file)"))
    assert "D:" not in err and "clips" not in err and "<file>" in err and err.startswith("Render failed")


def test_unexpected_exceptions_get_a_generic_message(db, make_user, monkeypatch):
    err = _fail_with(db, make_user, monkeypatch, KeyError("source_path"))
    assert err == "Something went wrong while processing this job (KeyError). Please try again."


def test_missing_file_and_gpu_oom_messages(db, make_user, monkeypatch):
    assert "missing or locked" in _fail_with(db, make_user, monkeypatch, FileNotFoundError(r"D:\x\y.wav"))
    assert "GPU ran out of memory" in _fail_with(db, make_user, monkeypatch,
                                                 RuntimeError("CUDA failed with error out of memory"))


def test_handler_failing_mid_transaction_does_not_lock_the_worker(db, make_user, monkeypatch):
    def half(conn, job):
        conn.execute("BEGIN IMMEDIATE")
        raise RuntimeError("broke halfway")

    monkeypatch.setitem(worker.HANDLERS, "half", half)
    monkeypatch.setitem(worker.HANDLERS, "ok", lambda conn, job: {})
    uid = make_user()
    a, b = _job(db, uid, "half"), _job(db, uid, "ok")
    worker.run_once(db)
    worker.run_once(db)
    assert not db.in_transaction
    assert [r[0] for r in db.execute("SELECT status FROM jobs ORDER BY id")] == ["failed", "done"]


def test_old_database_gets_attempts_column(tmp_path):
    import sqlite3

    from app.db import init_db

    p = tmp_path / "old.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, user_id INTEGER, mode TEXT, kind TEXT, status TEXT DEFAULT 'queued',"
              " progress REAL DEFAULT 0, params TEXT DEFAULT '{}', result TEXT DEFAULT '{}', error TEXT, parent_id INTEGER,"
              " created_at TEXT, started_at TEXT, finished_at TEXT, updated_at TEXT)")
    c.commit()
    c.close()
    init_db(p)
    c = sqlite3.connect(p)
    assert "attempts" in {r[1] for r in c.execute("PRAGMA table_info(jobs)")}
    c.close()
