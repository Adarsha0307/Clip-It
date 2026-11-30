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
