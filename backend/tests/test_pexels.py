"""Pexels client: search (portrait first), file choice, host allow-list, error mapping. HTTP mocked."""
import httpx
import pytest

from app import config, pexels


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("PEXELS_API_KEY", "test-key-not-real")
    config.get_settings.cache_clear()


def _vid(i, w=1080, h=1920):
    return {"id": i, "width": w, "height": h, "duration": 5, "url": f"https://www.pexels.com/video/{i}/",
            "image": "https://images.pexels.com/x.jpg", "user": {"name": f"A{i}", "url": "https://www.pexels.com/@a"},
            "video_files": [{"file_type": "video/mp4", "width": w // 3, "height": h // 3, "link": f"https://videos.pexels.com/{i}/s.mp4"}]}


def test_search_portrait_first_then_fills_with_any(key, monkeypatch):
    calls = []

    def fake_get(path, params=None):
        calls.append(params)
        if params.get("orientation") == "portrait":
            return {"videos": [_vid(1), _vid(2)]}
        return {"videos": [_vid(2), _vid(3, 1920, 1080)]}

    monkeypatch.setattr(pexels, "_get", fake_get)
    res = pexels.search("chai", 1)
    assert [r["id"] for r in res["results"]] == [1, 2, 3]  # portrait first, deduplicated
    assert res["results"][0]["portrait"] and not res["results"][2]["portrait"]
    assert res["results"][0]["author"] == "A1" and res["results"][0]["preview"].endswith("s.mp4")
    assert calls[0]["orientation"] == "portrait" and "orientation" not in calls[1]


def test_key_sent_in_header_never_in_url(key, monkeypatch):
    seen = {}

    def fake_httpx_get(url, params=None, headers=None, timeout=None):
        seen.update(url=url, params=params, headers=headers)
        return httpx.Response(200, json={"videos": []}, request=httpx.Request("GET", url))

    monkeypatch.setattr(pexels.httpx, "get", fake_httpx_get)
    pexels._get("/videos/search", {"query": "x"})
    assert seen["headers"]["Authorization"] == "test-key-not-real"
    assert "test-key" not in seen["url"] and "test-key" not in str(seen["params"])


@pytest.mark.parametrize("code,msg", [(401, "rejected the API key"), (429, "rate limit"), (404, "does not exist"),
                                      (500, "error 500")])
def test_error_mapping(key, monkeypatch, code, msg):
    monkeypatch.setattr(pexels.httpx, "get",
                        lambda url, **k: httpx.Response(code, request=httpx.Request("GET", url)))
    with pytest.raises(pexels.PexelsError, match=msg):
        pexels._get("/videos/videos/1")


def test_no_key_is_a_clear_error():
    assert not pexels.configured()
    with pytest.raises(pexels.PexelsError, match="PEXELS_API_KEY"):
        pexels.search("x")


def test_choose_file_prefers_portrait_near_1080x1920():
    files = [
        {"file_type": "video/mp4", "width": 3840, "height": 2160, "link": "https://videos.pexels.com/4k-land.mp4"},
        {"file_type": "video/mp4", "width": 2160, "height": 3840, "link": "https://videos.pexels.com/4k-port.mp4"},
        {"file_type": "video/mp4", "width": 1080, "height": 1920, "link": "https://videos.pexels.com/hd-port.mp4"},
        {"file_type": "video/mp4", "width": 1920, "height": 1080, "link": "https://videos.pexels.com/hd-land.mp4"},
        {"file_type": "video/webm", "width": 1080, "height": 1920, "link": "https://videos.pexels.com/x.webm"},
    ]
    assert pexels.choose_file({"video_files": files})["link"].endswith("hd-port.mp4")
    land_only = [f for f in files if f["width"] > f["height"]]
    assert pexels.choose_file({"video_files": land_only})["link"].endswith("hd-land.mp4")
    with pytest.raises(pexels.PexelsError):
        pexels.choose_file({"video_files": files[-1:]})


@pytest.mark.parametrize("url,ok", [
    ("https://videos.pexels.com/video-files/1/a.mp4", True),
    ("https://player.vimeo.com/external/1.hd.mp4", True),
    ("http://videos.pexels.com/a.mp4", False),               # not https
    ("https://evil.com/a.mp4", False),
    ("https://videos.pexels.com.evil.com/a.mp4", False),     # suffix trick
    ("https://127.0.0.1/a.mp4", False),
    ("file:///C:/Windows/win.ini", False),
])
def test_download_host_allow_list(url, ok):
    assert pexels._allowed(url) is ok


def test_download_refuses_bad_host_without_network(tmp_path):
    with pytest.raises(pexels.PexelsError, match="unexpected host"):
        pexels.download("https://evil.com/a.mp4", tmp_path / "a.mp4")
    assert not (tmp_path / "a.mp4").exists()


@pytest.mark.skipif(not config.Settings(_env_file=config.BACKEND_DIR / ".env").pexels_api_key.get_secret_value(),
                    reason="PEXELS_API_KEY not set in backend/.env")
def test_real_pexels_search(monkeypatch):
    real = config.Settings(_env_file=config.BACKEND_DIR / ".env").pexels_api_key.get_secret_value()
    monkeypatch.setenv("PEXELS_API_KEY", real)
    config.get_settings.cache_clear()
    res = pexels.search("chai", 1)
    print(f"\n  {len(res['results'])} results, {sum(r['portrait'] for r in res['results'])} portrait")
    assert res["results"] and res["results"][0]["author"]
