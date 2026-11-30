"""/health endpoint and Whisper device resolution."""
import pytest
from fastapi.testclient import TestClient

from app import config, health


def test_health_shape():
    from app.main import app

    with TestClient(app) as c:
        r = c.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["whisper"]["device"] in ("cuda", "cpu")
    assert body["whisper"]["reason"]
    assert isinstance(body["ollama"]["reachable"], bool)


def test_health_falls_back_to_cpu_when_cuda_dlls_missing(monkeypatch):
    """Bug: /health said 'cuda' when a GPU existed but cuBLAS/cuDNN were absent."""
    import ctranslate2

    monkeypatch.setattr(ctranslate2, "get_cuda_device_count", lambda: 1)
    monkeypatch.setattr(health, "missing_cuda_dlls", lambda: ("cublas64_12.dll",))
    w = health.whisper_device()
    assert w["device"] == "cpu" and "cublas64_12.dll" in w["reason"]


def test_whisper_device_env_override(monkeypatch):
    monkeypatch.setenv("WHISPER_DEVICE", "cpu")
    config.get_settings.cache_clear()
    assert health.whisper_device()["device"] == "cpu"


def test_ollama_unreachable_is_reported_not_raised(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")  # discard port: nothing listens
    config.get_settings.cache_clear()
    s = health.ollama_status()
    assert s == {"reachable": False, "model": s["model"], "model_available": False}


# ---- real hardware / services (skip with a reason when unavailable) ----

@pytest.mark.gpu
def test_real_cuda_runtime_loads():
    from app.gpu import missing_cuda_dlls

    assert missing_cuda_dlls() == ()
    assert health.whisper_device() == {"device": "cuda", "reason": "ok"}


@pytest.mark.ollama
def test_real_ollama_has_configured_model():
    s = health.ollama_status()
    assert s["reachable"] and s["model_available"]
