"""Delete files older than RETENTION_HOURS now (the worker also does this every hour).

Usage (from backend\\):  .\\venv\\Scripts\\python.exe scripts\\cleanup.py [--dry-run]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import cleanup  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import connect, init_db  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="only list what would be deleted")
    a = ap.parse_args(argv)
    init_db()
    conn = connect()
    res = cleanup.run(conn, dry_run=a.dry_run)
    conn.close()
    verb = "would delete" if a.dry_run else "deleted"
    for p in res["paths"]:
        print(f"{verb}: {p}")
    print(f"{verb} {res['deleted']} item(s), {res['bytes_freed'] / 1e6:.1f} MB; "
          f"kept {res['kept_active']} for active jobs (retention {get_settings().retention_hours} h)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
