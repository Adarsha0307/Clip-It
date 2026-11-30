"""Cheap runtime checks (no model loading)."""
import httpx

from .config import get_settings
from .gpu import missing_cuda_dlls


def whisper_device() -> dict:
    """Resolve the device the worker will use, and why. Does not load a model."""
    pref = get_settings().whisper_device.lower()
    if pref == "cpu":
        return {"device": "cpu", "reason": "WHISPER_DEVICE=cpu"}
    try:
        import ctranslate2

        gpus = ctranslate2.get_cuda_device_count()
    except Exception as e:
        return {"device": "cpu", "reason": f"ctranslate2 unavailable: {e.__class__.__name__}"}
    if gpus == 0:
        return {"device": "cpu", "reason": "no CUDA device"}
    missing = missing_cuda_dlls()
    if missing:  # GPU present but runtime libs absent -> model load would crash on cuda
        return {"device": "cpu", "reason": "missing " + ", ".join(missing)}
    return {"device": "cuda", "reason": "ok"}


def ollama_status() -> dict:
    s = get_settings()
    try:
        r = httpx.get(f"{s.ollama_url}/api/tags", timeout=2.0)
        r.raise_for_status()
        names = [m.get("name", "") for m in r.json().get("models", [])]
        return {"reachable": True, "model": s.ollama_model, "model_available": s.ollama_model in names}
    except Exception:
        return {"reachable": False, "model": s.ollama_model, "model_available": False}
