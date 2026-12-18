from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import admin, auth, clips, create, health, jobs
from .config import apply_runtime_dirs, check_secrets, get_settings
from .db import init_db
from .hardening import HardeningMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_secrets()
    apply_runtime_dirs()
    init_db()
    yield


_dev = get_settings().app_env == "dev"
# interactive API docs only in dev: in production they would map the whole API for anyone
app = FastAPI(title="Clip It", lifespan=lifespan, docs_url="/docs" if _dev else None,
              redoc_url="/redoc" if _dev else None, openapi_url="/openapi.json" if _dev else None)
app.add_middleware(HardeningMiddleware)
app.include_router(auth.router)
app.include_router(jobs.router)
app.include_router(clips.router)
app.include_router(create.router)
app.include_router(admin.router)


@app.get("/health")
def get_health():
    s = get_settings()
    w = health.whisper_device()
    device = w["device"]
    return {
        "status": "ok",
        "whisper": {
            "device": device,
            "reason": w["reason"],
            "model": s.whisper_model_gpu if device == "cuda" else s.whisper_model_cpu,
            "compute_type": s.whisper_compute_gpu if device == "cuda" else s.whisper_compute_cpu,
        },
        "ollama": health.ollama_status(),
    }


@app.get("/config/public")
def public_config():
    """Non-secret values for the landing/pricing pages."""
    s = get_settings()
    invite = s.invite_request_url or (f"mailto:{s.admin_email}?subject=Clip%20It%20invite" if s.admin_email else "")
    return {
        "signup_credits": s.signup_credits,
        "clip_credits_per_minute": s.clip_credits_per_minute,
        "create_credits_per_short": s.create_credits_per_short,
        "packs": [{"id": "small", "credits": s.pack_small_credits, "price_inr": s.pack_small_price_inr},
                  {"id": "large", "credits": s.pack_large_credits, "price_inr": s.pack_large_price_inr}],
        "retention_hours": s.retention_hours,
        "max_video_minutes": s.max_video_minutes,
        "invite_required": s.invite_required,
        "invite_request_url": invite,
        "demo_video_url": s.demo_video_url,
    }
