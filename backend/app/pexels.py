"""Pexels video API (free key). Search, look up by id, pick a file, download with attribution.

The client only ever sends Pexels video ids; download URLs are re-fetched from the Pexels API on the
server and checked against an allow-list of hosts, so a user can't make the server fetch arbitrary URLs.
"""
from pathlib import Path
from urllib.parse import urlparse

import httpx

from .config import get_settings

API = "https://api.pexels.com"
ALLOWED_HOST_SUFFIXES = (".pexels.com", ".vimeo.com", ".vimeocdn.com", ".akamaized.net")
MAX_DOWNLOAD_BYTES = 300 * 1024 * 1024
PER_PAGE = 15


class PexelsError(Exception):
    """Readable, user-safe Pexels problem."""


def configured() -> bool:
    return bool(get_settings().pexels_api_key.get_secret_value())


def _get(path: str, params: dict | None = None) -> dict:
    """Single API call (monkeypatched in tests). The key goes in a header, never in a URL or log."""
    key = get_settings().pexels_api_key.get_secret_value()
    if not key:
        raise PexelsError("Stock footage is not configured (PEXELS_API_KEY is empty)")
    try:
        r = httpx.get(f"{API}{path}", params=params, headers={"Authorization": key}, timeout=20)
    except httpx.HTTPError as e:
        raise PexelsError(f"Pexels is not reachable ({e.__class__.__name__})") from e
    if r.status_code == 404:
        raise PexelsError("That Pexels video does not exist")
    if r.status_code in (401, 403):
        raise PexelsError("Pexels rejected the API key")
    if r.status_code == 429:
        raise PexelsError("Pexels rate limit reached, try again later")
    if r.status_code != 200:
        raise PexelsError(f"Pexels error {r.status_code}")
    return r.json()


def _preview_file(v: dict) -> str | None:
    files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("link")]
    if not files:
        return None
    return min(files, key=lambda f: (f.get("width") or 0) * (f.get("height") or 0))["link"]


def summarize(v: dict) -> dict:
    user = v.get("user") or {}
    w, h = v.get("width") or 0, v.get("height") or 0
    return {"id": v["id"], "width": w, "height": h, "duration": v.get("duration"),
            "portrait": h > w, "image": v.get("image"), "preview": _preview_file(v),
            "author": user.get("name", "Unknown"), "author_url": user.get("url"), "pexels_url": v.get("url")}


def search(q: str, page: int = 1) -> dict:
    """Portrait results first; if there are not enough, fill with any orientation (deduplicated)."""
    portrait = _get("/videos/search", {"query": q, "orientation": "portrait", "per_page": PER_PAGE, "page": page})
    vids = list(portrait.get("videos", []))
    if len(vids) < PER_PAGE:
        anyo = _get("/videos/search", {"query": q, "per_page": PER_PAGE, "page": page})
        seen = {v["id"] for v in vids}
        vids += [v for v in anyo.get("videos", []) if v["id"] not in seen][: PER_PAGE - len(vids)]
    return {"query": q, "page": page, "results": [summarize(v) for v in vids]}


def get_video(video_id: int) -> dict:
    return _get(f"/videos/videos/{int(video_id)}")


def choose_file(v: dict) -> dict:
    """Best mp4 for a 1080x1920 Short: portrait first, long side closest to 1920 (skip needless 4K)."""
    files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("link")
             and f.get("width") and f.get("height")]
    if not files:
        raise PexelsError("This Pexels video has no downloadable mp4 file")
    return min(files, key=lambda f: (f["height"] <= f["width"], abs(max(f["width"], f["height"]) - 1920)))


def _allowed(url: str) -> bool:
    u = urlparse(url)
    host = (u.hostname or "").lower()
    return u.scheme == "https" and any(host == s[1:] or host.endswith(s) for s in ALLOWED_HOST_SUFFIXES)


def download(url: str, dest: Path) -> int:
    """Stream to dest (via .part). Returns bytes written."""
    if not _allowed(url):
        raise PexelsError("Refusing to download from an unexpected host")
    part = dest.with_suffix(dest.suffix + ".part")
    size = 0
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=60) as r:
            if not _allowed(str(r.url)):
                raise PexelsError("Download redirected to an unexpected host")
            if r.status_code != 200:
                raise PexelsError(f"Download failed (HTTP {r.status_code})")
            with part.open("wb") as f:
                for chunk in r.iter_bytes(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_DOWNLOAD_BYTES:
                        raise PexelsError("Pexels file is too large")
                    f.write(chunk)
        part.replace(dest)
        return size
    except httpx.HTTPError as e:
        raise PexelsError(f"Download failed ({e.__class__.__name__})") from e
    finally:
        part.unlink(missing_ok=True)
