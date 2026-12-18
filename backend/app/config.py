"""All configuration comes from backend/.env (or real env vars). Never log secret values."""
import os
import tempfile
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8-sig",  # tolerate BOM from PowerShell 5.1 / Notepad
        extra="ignore",
    )

    # Core
    app_env: str = "dev"
    db_path: Path = BACKEND_DIR / "clipper.db"
    jwt_secret: SecretStr = SecretStr("")  # required, >= 32 chars; the API refuses to start otherwise
    jwt_minutes: int = 60
    admin_email: str = ""
    invite_required: bool = False  # False: sign-up works without a code (a code, if typed, must be valid)
    invite_request_url: str = ""  # landing page "request an invite" link; empty -> mailto ADMIN_EMAIL
    demo_video_url: str = ""      # landing page demo video; empty -> placeholder

    # Storage
    raw_dir: Path = Path(r"D:\clips\raw")
    work_dir: Path = Path(r"D:\clips\work")
    output_dir: Path = Path(r"D:\clips\output")
    tmp_dir: Path = Path(r"D:\clips\tmp")  # upload spooling + ffmpeg temp; keeps C: free
    model_cache_dir: Path = Path(r"D:\models\huggingface")  # becomes HF_HOME (Whisper weights)
    retention_hours: int = 48

    # Upload limits
    max_upload_mb: int = 500
    max_video_minutes: int = 60

    # Whisper
    whisper_device: str = "auto"  # auto | cuda | cpu
    whisper_model_gpu: str = "large-v3-turbo"
    whisper_compute_gpu: str = "int8_float16"
    whisper_model_cpu: str = "small"
    whisper_compute_cpu: str = "int8"
    whisper_language: str = "auto"  # auto: English if clearly English, else Hindi (covers Hinglish). Or hi / en
    whisper_beam_size: int = 5

    # Ollama (local only)
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_keep_alive: str = "30s"  # short, so VRAM is freed for Whisper

    # Pexels
    pexels_api_key: SecretStr = SecretStr("")

    # CREATE mode
    max_visuals: int = 5
    max_voice_seconds: int = 90

    # Per-user limits (one shared GPU)
    max_uploads_per_day: int = 3
    max_active_jobs: int = 1
    kokoro_model_path: Path = Path(r"D:\models\kokoro\kokoro-v1.0.onnx")
    kokoro_voices_path: Path = Path(r"D:\models\kokoro\voices-v1.0.bin")
    kokoro_voice: str = "hf_alpha"  # Kokoro Hindi female voice

    # Credits
    signup_credits: int = 30
    clip_credits_per_minute: int = 1
    create_credits_per_short: int = 5
    pack_small_credits: int = 100
    pack_small_price_inr: int = 199
    pack_large_credits: int = 300
    pack_large_price_inr: int = 499

    # Razorpay (TEST MODE keys only)
    razorpay_key_id: str = ""
    razorpay_key_secret: SecretStr = SecretStr("")
    razorpay_webhook_secret: SecretStr = SecretStr("")

    # Worker
    worker_poll_seconds: float = Field(2.0, gt=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()


MIN_JWT_SECRET = 32


def check_secrets(s: Settings | None = None) -> None:
    """Fail fast on a missing/weak JWT secret (never print its value)."""
    s = s or get_settings()
    if len(s.jwt_secret.get_secret_value()) < MIN_JWT_SECRET:
        raise RuntimeError(f"JWT_SECRET in backend/.env must be at least {MIN_JWT_SECRET} characters")


def apply_runtime_dirs(s: Settings | None = None) -> None:
    """Create storage dirs and point temp files + model cache at them.

    Must run before faster_whisper/huggingface_hub is imported (HF_HOME is read at import).
    """
    s = s or get_settings()
    for d in (s.raw_dir, s.work_dir, s.output_dir, s.tmp_dir, s.model_cache_dir):
        d.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HOME"] = str(s.model_cache_dir)
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"  # Windows without Developer Mode
    os.environ["TEMP"] = os.environ["TMP"] = str(s.tmp_dir)  # inherited by ffmpeg subprocesses
    tempfile.tempdir = str(s.tmp_dir)  # Python caches gettempdir(); used for multipart upload spooling
