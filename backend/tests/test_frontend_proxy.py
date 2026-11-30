"""The Vite dev proxy must forward every API prefix, or the dev server answers API calls with index.html."""
import re
from pathlib import Path

VITE_CONFIG = Path(__file__).resolve().parents[2] / "frontend" / "vite.config.ts"


def test_vite_proxy_covers_every_api_prefix():
    """Bug: /admin was missing from the proxy list; in dev, GET /admin/stats returned the SPA's index.html
    (200 text/html) and the admin page crashed."""
    from app.main import app

    src = VITE_CONFIG.read_text(encoding="utf-8")
    m = re.search(r"const apiPaths = \[([^\]]*)\]", src)
    assert m, "apiPaths list not found in vite.config.ts"
    proxied = set(re.findall(r'"(/[^"]*)"', m.group(1)))
    # OpenAPI paths include routes from included routers (app.routes does not list them in this FastAPI version)
    paths = app.openapi()["paths"]
    prefixes = {"/" + p.strip("/").split("/")[0] for p in paths}
    assert {"/admin", "/jobs", "/create", "/auth"} <= prefixes  # sanity: the router routes are really seen
    assert prefixes - proxied == set(), f"add these to apiPaths in vite.config.ts: {sorted(prefixes - proxied)}"
