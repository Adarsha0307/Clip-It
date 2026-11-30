"""Create single-use invite codes (until the admin page exists in Phase 6).

Usage (from backend\\):  .\\venv\\Scripts\\python.exe scripts\\create_invite.py [count]
"""
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import connect, init_db  # noqa: E402


def main(count: int = 1) -> None:
    init_db()
    conn = connect()
    for _ in range(count):
        code = secrets.token_urlsafe(9)
        conn.execute("INSERT INTO invite_codes(code) VALUES(?)", (code,))
        print(code)
    conn.close()


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
