"""Delete uploads, work files and results older than RETENTION_HOURS (default 48), as promised to users.

Only names this app creates are touched (job_<id>..., upload_<hex>..., e2e_...), so anything a person puts
in D:\\clips\\raw by hand (e.g. test-5min.mp4) is never deleted. Files of queued/running jobs - and of the
job they read from (parent) - are kept whatever their age.
"""
import logging
import re
import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import get_settings

log = logging.getLogger("cleanup")

JOB_FILE = re.compile(r"^job_(\d+)\.[A-Za-z0-9]+$")   # raw/job_12.mp4
JOB_DIR = re.compile(r"^job_(\d+)$")                  # work/job_12, output/job_12
E2E = re.compile(r"^e2e_")                             # output/e2e_job9, output/e2e_create7.mp4
UPLOAD_PART = re.compile(r"^upload_[0-9a-f]{32}\.[A-Za-z0-9]+$")  # tmp/upload_<uuid>.mp4


@dataclass
class Report:
    deleted: list[str] = field(default_factory=list)
    kept_active: list[str] = field(default_factory=list)
    bytes_freed: int = 0

    def as_dict(self) -> dict:
        return {"deleted": len(self.deleted), "kept_active": len(self.kept_active), "bytes_freed": self.bytes_freed}


def protected_ids(conn: sqlite3.Connection) -> set[int]:
    ids: set[int] = set()
    for r in conn.execute("SELECT id, parent_id FROM jobs WHERE status IN ('queued','running')"):
        ids.add(r["id"])
        if r["parent_id"]:
            ids.add(r["parent_id"])
    return ids


def _newest_mtime(p: Path) -> float:
    if p.is_file():
        return p.stat().st_mtime
    times = [p.stat().st_mtime] + [f.stat().st_mtime for f in p.rglob("*")]
    return max(times)


def _size(p: Path) -> int:
    return p.stat().st_size if p.is_file() else sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def run(conn: sqlite3.Connection, *, now: float | None = None, dry_run: bool = False) -> dict:
    s = get_settings()
    cutoff = (now or time.time()) - s.retention_hours * 3600
    keep = protected_ids(conn)
    rep = Report()

    def consider(p: Path, job_id: int | None) -> None:
        try:
            if _newest_mtime(p) >= cutoff:
                return
            if job_id is not None and job_id in keep:
                rep.kept_active.append(p.name)
                return
            size = _size(p)
            if not dry_run:
                shutil.rmtree(p) if p.is_dir() else p.unlink()
            rep.deleted.append(str(p))
            rep.bytes_freed += size
        except OSError as e:  # file in use (Windows) or vanished: try again next run
            log.warning("cleanup skipped %s: %s", p.name, e)

    for d, patterns in ((s.raw_dir, (JOB_FILE,)), (s.work_dir, (JOB_DIR,)), (s.output_dir, (JOB_DIR, E2E)),
                        (s.tmp_dir, (UPLOAD_PART,))):
        if not d.is_dir():
            continue
        for p in d.iterdir():
            for pat in patterns:
                m = pat.match(p.name)
                if m:
                    consider(p, int(m.group(1)) if m.groups() else None)
                    break

    if rep.deleted or rep.kept_active:
        log.info("cleanup%s: %d deleted (%.1f MB), %d kept for active jobs", " (dry run)" if dry_run else "",
                 len(rep.deleted), rep.bytes_freed / 1e6, len(rep.kept_active))
    return {**rep.as_dict(), "paths": rep.deleted}
