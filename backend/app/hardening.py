"""HTTP hardening as pure ASGI middleware: security headers, no-store for API data, request size limits."""
import re
from urllib.parse import urlparse

from fastapi import HTTPException

from .config import get_settings

JSON_LIMIT = 2 * 1024 * 1024  # largest legit JSON body is a 60-min transcript edit (~0.3 MB)
UPLOAD_PATHS = re.compile(r"^/(jobs|create/\d+/(voice|visuals))$")  # multipart endpoints


def _csp() -> str:
    s = get_settings()
    media = ["'self'", "blob:"]
    if s.demo_video_url.startswith("https://"):  # optional landing-page demo hosted elsewhere
        u = urlparse(s.demo_video_url)
        media.append(f"{u.scheme}://{u.netloc}")
    return "; ".join([
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",  # React style={{width}} on progress bars needs inline style attrs
        "img-src 'self' data: https://images.pexels.com",  # data: favicon; Pexels search thumbnails
        f"media-src {' '.join(media)}",
        "connect-src 'self'",
        "font-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ])


def security_headers() -> list[tuple[bytes, bytes]]:
    h = [
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"strict-origin-when-cross-origin"),
        (b"permissions-policy", b"camera=(), geolocation=(), payment=(), usb=(), microphone=(self)"),
        (b"cross-origin-opener-policy", b"same-origin"),
        (b"content-security-policy", _csp().encode()),
    ]
    if get_settings().app_env != "dev":  # served over HTTPS (Cloudflare tunnel) outside dev
        h.append((b"strict-transport-security", b"max-age=31536000"))
    return h


class TooLarge(HTTPException):
    """An HTTPException so FastAPI passes it through while parsing a body (it turns other errors into 400)."""

    def __init__(self, limit: int):
        super().__init__(413, f"Request too large (limit {limit // (1024 * 1024)} MB)")


class HardeningMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        path = scope.get("path", "")
        limit = (get_settings().max_upload_mb + 1) * 1024 * 1024 if UPLOAD_PATHS.match(path) else JSON_LIMIT
        declared = next((v for k, v in scope.get("headers", []) if k == b"content-length"), None)
        if declared is not None and declared.isdigit() and int(declared) > limit:
            return await _reject(send, limit)

        received = 0

        async def limited_receive():
            nonlocal received
            msg = await receive()
            if msg["type"] == "http.request":
                received += len(msg.get("body", b""))
                if received > limit:  # chunked bodies have no content-length: count as they arrive
                    raise TooLarge(limit)
            return msg

        started = False

        async def send_wrapper(msg):
            nonlocal started
            if msg["type"] == "http.response.start":
                started = True
                sec = security_headers()
                names = {k for k, _ in sec}
                headers = [(k, v) for k, v in msg.get("headers", []) if k.lower() not in names] + sec
                ctype = next((v for k, v in headers if k.lower() == b"content-type"), b"")
                if ctype.startswith(b"application/json"):  # API data: never cached by browsers or proxies
                    headers.append((b"cache-control", b"no-store"))
                msg = {**msg, "headers": headers}
            await send(msg)

        try:
            await self.app(scope, limited_receive, send_wrapper)
        except TooLarge:
            if not started:
                await _reject(send, limit)


async def _reject(send, limit: int) -> None:
    body = b'{"detail":"Request too large (limit %d MB)"}' % (limit // (1024 * 1024))
    await send({"type": "http.response.start", "status": 413,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                            *security_headers()]})
    await send({"type": "http.response.body", "body": body})
