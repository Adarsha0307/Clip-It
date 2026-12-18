"""In-memory failure throttle (single API process, so no shared store is needed).

Used for login (password guessing) and signup (invite-code guessing). Counts failures per key in a sliding
window; once over the limit the key is blocked until its oldest counted failure leaves the window.
"""
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

LOCAL = {"127.0.0.1", "::1", "localhost"}


def client_ip(request: Request) -> str:
    """Behind the Cloudflare tunnel every request comes from localhost; the real visitor is in
    CF-Connecting-IP. Trust that header only from a local peer, or anyone could spoof it."""
    peer = request.client.host if request.client else "unknown"
    if peer in LOCAL:
        cf = request.headers.get("cf-connecting-ip", "").strip()
        if cf:
            return cf[:64]
    return peer


class Throttle:
    def __init__(self, limit: int, window_s: float):
        self.limit, self.window = limit, window_s
        self._fails: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque:
        q = self._fails[key]
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def retry_after(self, key: str) -> int:
        """Seconds until this key may try again (0 = allowed)."""
        now = time.monotonic()
        with self._lock:
            q = self._prune(key, now)
            if len(q) < self.limit:
                return 0
            return max(1, int(self.window - (now - q[0])) + 1)

    def fail(self, key: str) -> None:
        with self._lock:
            self._prune(key, time.monotonic()).append(time.monotonic())

    def reset(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._fails.clear()


login_by_email = Throttle(limit=8, window_s=15 * 60)    # one account being guessed
login_by_ip = Throttle(limit=30, window_s=15 * 60)      # one visitor guessing many accounts
signup_by_ip = Throttle(limit=10, window_s=60 * 60)     # invite-code guessing
open_signup_by_ip = Throttle(limit=3, window_s=24 * 60 * 60)  # accounts made without a code (free-credit farming)


def check(*pairs: tuple[Throttle, str]) -> None:
    wait = max(t.retry_after(k) for t, k in pairs)
    if wait:
        minutes = max(1, round(wait / 60))
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"Too many attempts. Please wait about {minutes} minute{'s' if minutes != 1 else ''} and try again.",
                            headers={"Retry-After": str(wait)})
