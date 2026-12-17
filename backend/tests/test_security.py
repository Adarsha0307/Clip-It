"""HTTP hardening: security headers, no-store, body size limits, login/signup throttling, docs off in prod,
plus static checks that dangerous patterns never appear in the code."""
import importlib
import re
from pathlib import Path

import pytest

from app import config

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------- headers

def test_security_headers_on_api_responses(client, signup):
    h = signup()
    for r in (client.get("/me", headers=h), client.get("/jobs/999", headers=h), client.get("/health")):
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert "microphone=(self)" in r.headers["permissions-policy"] and "camera=()" in r.headers["permissions-policy"]
        csp = r.headers["content-security-policy"]
        assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
        assert "script-src 'self'" in csp and "unsafe-eval" not in csp
        assert r.headers["cache-control"] == "no-store"  # JSON: never cached
        assert "strict-transport-security" not in r.headers  # dev is plain http://localhost


def test_headers_on_file_responses_and_errors(client, signup, transcribed_job):
    h = signup()
    jid = transcribed_job(h, seconds=5)
    r = client.get(f"/jobs/{jid}/source", headers=h)
    assert r.status_code == 200 and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers.get("cache-control") != "no-store"  # media may be cached by the browser
    bad = client.post("/auth/login", content=b"{not json", headers={"Content-Type": "application/json"})
    assert bad.status_code == 422 and bad.headers["x-frame-options"] == "DENY"


def test_hsts_outside_dev(client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "prod")
    config.get_settings.cache_clear()
    assert client.get("/health").headers["strict-transport-security"].startswith("max-age=")


def test_csp_allows_external_demo_video_origin_only_if_configured(client, monkeypatch):
    assert "media-src 'self' blob:;" in client.get("/health").headers["content-security-policy"] + ";"
    monkeypatch.setenv("DEMO_VIDEO_URL", "https://cdn.example.org/demo.mp4")
    config.get_settings.cache_clear()
    assert "media-src 'self' blob: https://cdn.example.org" in client.get("/health").headers["content-security-policy"]


# ---------------------------------------------------------------- body size

def test_oversized_json_rejected_by_content_length(client, signup):
    h = signup()
    big = b'{"segments": [' + b'{"id": 0, "words": ["x"]},' * 120_000 + b'{"id":0,"words":["x"]}]}'
    assert len(big) > 2 * 1024 * 1024
    r = client.patch("/jobs/1/transcript", headers={**h, "Content-Type": "application/json"}, content=big)
    assert r.status_code == 413 and "too large" in r.json()["detail"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_oversized_chunked_body_rejected(client, signup):
    """No content-length (chunked): the limit is enforced while the body streams in."""
    h = signup()

    def chunks():
        for _ in range(40):
            yield b" " * 100_000  # 4 MB of whitespace, never a valid body

    r = client.patch("/jobs/1/transcript", headers={**h, "Content-Type": "application/json"}, content=chunks())
    assert r.status_code == 413


def test_upload_endpoints_allow_large_bodies(client, signup, make_video):
    """A 3 MB video is fine on /jobs (the 2 MB JSON limit must not apply to uploads)."""
    h = signup()
    v = make_video(30)
    v.write_bytes(v.read_bytes() + b"\0" * (3 * 1024 * 1024))  # pad past 2 MB; still a readable mp4
    with open(v, "rb") as f:
        r = client.post("/jobs", headers=h, files={"file": ("v.mp4", f, "video/mp4")})
    assert r.status_code == 201, r.text


# ---------------------------------------------------------------- throttling

def _login(client, email, pw):
    return client.post("/auth/login", json={"email": email, "password": pw})


def test_login_throttled_after_repeated_failures(client, signup):
    signup("victim@test.local", password="correct-horse-1")
    for _ in range(8):
        assert _login(client, "victim@test.local", "wrong-password").status_code == 401
    r = _login(client, "victim@test.local", "correct-horse-1")  # even the right password waits
    assert r.status_code == 429 and "Too many attempts" in r.json()["detail"] and int(r.headers["retry-after"]) > 0


def test_successful_login_resets_the_counter(client, signup):
    signup("me@test.local", password="correct-horse-1")
    for _ in range(7):
        _login(client, "me@test.local", "nope-nope")
    assert _login(client, "me@test.local", "correct-horse-1").status_code == 200
    for _ in range(7):
        assert _login(client, "me@test.local", "nope-nope").status_code == 401  # counter started over


def test_ip_throttle_stops_spraying_many_accounts(client):
    for i in range(30):
        assert _login(client, f"user{i}@test.local", "whatever-1").status_code == 401
    assert _login(client, "another@test.local", "whatever-1").status_code == 429


def test_signup_throttled_after_wrong_invite_codes(client):
    for i in range(10):
        r = client.post("/auth/signup", json={"email": f"x{i}@test.local", "password": "correct-horse-1",
                                              "invite_code": f"guess-{i}", "age_confirmed": True})
        assert r.status_code == 400
    r = client.post("/auth/signup", json={"email": "y@test.local", "password": "correct-horse-1",
                                          "invite_code": "guess-x", "age_confirmed": True})
    assert r.status_code == 429


class _Req:
    def __init__(self, host, headers=None):
        self.client = type("C", (), {"host": host})()
        self.headers = headers or {}


def test_client_ip_trusts_cloudflare_header_only_from_local_tunnel():
    from app.throttle import client_ip

    assert client_ip(_Req("127.0.0.1", {"cf-connecting-ip": "203.0.113.9"})) == "203.0.113.9"
    assert client_ip(_Req("198.51.100.7", {"cf-connecting-ip": "1.2.3.4"})) == "198.51.100.7"  # spoof ignored
    assert client_ip(_Req("127.0.0.1")) == "127.0.0.1"


# ---------------------------------------------------------------- docs

def test_api_docs_disabled_outside_dev(monkeypatch):
    import app.main as main

    try:
        monkeypatch.setenv("APP_ENV", "prod")
        config.get_settings.cache_clear()
        prod = importlib.reload(main)
        assert prod.app.docs_url is None and prod.app.openapi_url is None and prod.app.redoc_url is None
    finally:
        monkeypatch.setenv("APP_ENV", "dev")
        config.get_settings.cache_clear()
        dev = importlib.reload(main)
        assert dev.app.docs_url == "/docs"


# ---------------------------------------------------------------- static checks

def _py_sources():
    return [p for p in (ROOT / "backend").rglob("*.py") if "venv" not in p.parts and "tests" not in p.parts]


def test_no_shell_true_anywhere():
    """Parse the code (not text search): docs saying "never shell=True" must not count, real calls must."""
    import ast

    hits = []
    for p in _py_sources():
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "shell" and not (isinstance(kw.value, ast.Constant) and kw.value.value is False):
                        hits.append(f"{p.name}:{node.lineno}")
    assert hits == []
    assert ast.walk  # sanity: the checker itself ran over real files
    assert len(_py_sources()) > 10


def test_no_unsafe_html_injection_in_frontend():
    srcs = list((ROOT / "frontend" / "src").rglob("*.tsx")) + list((ROOT / "frontend" / "src").rglob("*.ts"))
    assert srcs
    bad = [p.name for p in srcs if re.search(r"dangerouslySetInnerHTML|\.innerHTML\s*=|eval\(", p.read_text(encoding="utf-8"))]
    assert bad == []


def test_secrets_are_secretstr_and_gitignored():
    s = config.Settings()
    for name in ("jwt_secret", "pexels_api_key", "razorpay_key_secret", "razorpay_webhook_secret"):
        assert type(getattr(s, name)).__name__ == "SecretStr"
        assert "**" in repr(getattr(s, name)) or repr(getattr(s, name)) == "SecretStr('')"
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for pat in (".env", "*.db", "venv/", "node_modules/", "dist/"):
        assert pat in ignore


@pytest.mark.parametrize("path", ["/admin/stats", "/jobs/1/clips/1", "/create/1"])
def test_unauthenticated_requests_never_succeed(client, path):
    client.cookies.clear()
    assert client.get(path).status_code == 401
