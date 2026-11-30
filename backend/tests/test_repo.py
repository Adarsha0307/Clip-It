"""Repository hygiene: source and config files are clean text."""
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def test_no_control_characters_in_source_or_config():
    """Bug: an edit script turned '\v' in a Windows path into a vertical-tab byte (config.py, .env.example)
    and '\1' in a regex into \x01 (translit.py); the file still imported, the path/regex just silently broke."""
    files = [p for pat in ("app/*.py", "scripts/*.py", "tests/*.py", "*.py", "*.txt", "*.ini", ".env.example")
             for p in BACKEND.glob(pat)]
    assert files
    bad = [f"{p.relative_to(BACKEND)}:{n}" for p in files
           for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if CONTROL.search(line)]
    assert bad == []
