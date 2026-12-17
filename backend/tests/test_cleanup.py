"""48-hour retention cleanup: deletes only app-created files, keeps active jobs, never touches other files."""
import os
import time
from pathlib import Path

from app import cleanup

OLD = time.time() - 49 * 3600
UUID = "0" * 32


def _touch(p: Path, mtime: float, size: int = 100) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.suffix or p.name.startswith("upload_"):
        p.write_bytes(b"x" * size)
    else:
        p.mkdir(exist_ok=True)
        (p / "f.bin").write_bytes(b"x" * size)
        os.utime(p / "f.bin", (mtime, mtime))
    os.utime(p, (mtime, mtime))
    return p


def _dirs():
    return (Path(os.environ[k]) for k in ("RAW_DIR", "WORK_DIR", "OUTPUT_DIR", "TMP_DIR"))


def test_old_app_files_deleted_others_kept(db, make_user):
    raw, work, out, tmp = _dirs()
    uid = make_user()
    for _ in range(4):
        db.execute("INSERT INTO jobs(user_id,mode,kind,status) VALUES(?,'clip','transcribe','done')", (uid,))
    db.execute("UPDATE jobs SET status='queued' WHERE id=3")
    db.execute("INSERT INTO jobs(user_id,mode,kind,status,parent_id) VALUES(?,'clip','render','running',4)", (uid,))

    deleted = [_touch(raw / "job_1.mp4", OLD), _touch(work / "job_2", OLD), _touch(tmp / f"upload_{UUID}.mp4", OLD),
               _touch(out / "e2e_job9", OLD), _touch(out / "job_2", OLD)]
    kept = [
        _touch(raw / "test-5min.mp4", OLD),       # put there by a person: not an app name
        _touch(tmp / "notes.txt", OLD),           # not an upload part
        _touch(work / "job_3", OLD),              # job 3 is queued
        _touch(work / "job_4", OLD),              # job 4 is the parent of a running render
        _touch(out / "job_1", time.time()),       # fresh
        _touch(raw / "job_10.mp4", time.time()),  # fresh
    ]
    res = cleanup.run(db)
    for p in deleted:
        assert not p.exists(), p
    for p in kept:
        assert p.exists(), p
    assert res["deleted"] == len(deleted) and res["kept_active"] == 2 and res["bytes_freed"] >= 500


def test_directory_with_one_recent_file_is_kept(db):
    _, work, _, _ = _dirs()
    d = _touch(work / "job_7", OLD)
    (d / "new.json").write_text("{}")  # touched recently (e.g. transcript edited)
    os.utime(d, (OLD, OLD))
    cleanup.run(db)
    assert d.exists()


def test_dry_run_deletes_nothing(db):
    raw, _, _, _ = _dirs()
    p = _touch(raw / "job_5.mp4", OLD)
    res = cleanup.run(db, dry_run=True)
    assert p.exists() and res["deleted"] == 1 and str(p) in res["paths"]


def test_retention_is_configurable(db, monkeypatch):
    from app import config

    raw, _, _, _ = _dirs()
    p = _touch(raw / "job_6.mp4", time.time() - 3 * 3600)
    cleanup.run(db)
    assert p.exists()
    monkeypatch.setenv("RETENTION_HOURS", "2")
    config.get_settings.cache_clear()
    cleanup.run(db)
    assert not p.exists()


def test_missing_dirs_are_fine(db):
    assert cleanup.run(db)["deleted"] == 0


def test_cleanup_script_dry_run(db, capsys):
    from scripts import cleanup as script

    raw, _, _, _ = _dirs()
    _touch(raw / "job_8.mp4", OLD)
    assert script.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "would delete" in out and "job_8.mp4" in out
    assert (raw / "job_8.mp4").exists()
