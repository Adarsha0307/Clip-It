"""Turn any worker exception into a short, user-safe message (no server paths, no internals).

The full traceback still goes to the worker log; only this text is stored in jobs.error and shown to users.
"""
import re
import subprocess

from .llm import LLMError
from .media import MediaError
from .pexels import PexelsError

MAX_LEN = 300
# Windows (D:\clips\work\job_1\x.ass, D:/clips/...) and POSIX absolute paths
_PATH = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\)[^\s'\"<>|]*|(?<![\w.])/(?:[\w.-]+/)+[\w.-]*")

# exceptions raised by our own code with messages written for users
OURS = (MediaError, LLMError, PexelsError, RuntimeError, ValueError)


def scrub(text: str) -> str:
    text = _PATH.sub("<file>", text)
    text = " ".join(text.split())
    return text if len(text) <= MAX_LEN else text[: MAX_LEN - 1].rstrip() + "…"


def readable_error(e: BaseException) -> str:
    msg = str(e)
    low = msg.lower()
    if "out of memory" in low or "cuda_error_out_of_memory" in low:
        return "The GPU ran out of memory. Please try again in a minute."
    if isinstance(e, subprocess.TimeoutExpired):
        return "Processing took too long and was stopped. Please try again."
    if isinstance(e, (FileNotFoundError, PermissionError)):
        return "A file needed for this job is missing or locked on the server (files are deleted after 48 h)."
    if isinstance(e, OURS) and msg:
        return scrub(msg)
    # anything else is a bug or an environment problem: don't show internals, but keep the type for support
    return f"Something went wrong while processing this job ({e.__class__.__name__}). Please try again."
