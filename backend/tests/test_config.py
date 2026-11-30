"""Settings loading from .env and runtime directory setup."""
import os
import tempfile

from app.config import Settings, apply_runtime_dirs, get_settings


def test_env_file_with_bom_is_read(tmp_path, monkeypatch):
    """Bug: PowerShell 5.1 writes a UTF-8 BOM, which corrupted the first .env key."""
    env = tmp_path / ".env"
    env.write_bytes("﻿OLLAMA_MODEL=bom-model\n".encode("utf-8"))
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    assert Settings(_env_file=env).ollama_model == "bom-model"


def test_unknown_env_key_is_ignored(tmp_path):
    """Bug: a misplaced comment disabled extra='ignore', so any unknown .env key crashed startup."""
    env = tmp_path / ".env"
    env.write_text("SOME_FUTURE_KEY=1\nOLLAMA_MODEL=x\n", encoding="utf-8")
    assert Settings(_env_file=env).ollama_model == "x"


def test_tests_ignore_shell_env_and_dotenv():
    """Bug: WHISPER_DEVICE set in the shell (or backend/.env) leaked into tests and broke them."""
    assert Settings.model_config["env_file"] is None
    isolated = {"DB_PATH", "RAW_DIR", "WORK_DIR", "OUTPUT_DIR", "TMP_DIR", "JWT_SECRET"}
    leaked = [f.upper() for f in Settings.model_fields if f.upper() in os.environ and f.upper() not in isolated]
    assert leaked == []
    assert get_settings().whisper_device == "auto"


def test_api_refuses_to_start_with_weak_jwt_secret(monkeypatch):
    """Bug: a missing JWT_SECRET silently fell back to a public 16-byte placeholder."""
    import pytest
    from fastapi.testclient import TestClient

    from app.main import app

    for value in ("", "short-secret"):
        monkeypatch.setenv("JWT_SECRET", value)
        get_settings.cache_clear()
        with pytest.raises(RuntimeError, match="at least 32"):
            with TestClient(app):
                pass


def test_secrets_are_masked_in_repr(tmp_path, monkeypatch):
    monkeypatch.delenv("JWT_SECRET")  # real env vars override .env values
    env = tmp_path / ".env"
    env.write_text("JWT_SECRET=supersecretvalue\nRAZORPAY_KEY_SECRET=rzpsecret\n", encoding="utf-8")
    s = Settings(_env_file=env)
    assert "supersecretvalue" not in repr(s) and "rzpsecret" not in repr(s)
    assert s.jwt_secret.get_secret_value() == "supersecretvalue"


def test_apply_runtime_dirs_points_temp_and_model_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    get_settings.cache_clear()
    apply_runtime_dirs()
    assert tempfile.gettempdir() == str(tmp_path / "tmp")
    assert os.environ["TEMP"] == str(tmp_path / "tmp")
    assert os.environ["HF_HOME"] == str(tmp_path / "models")
    assert (tmp_path / "raw").is_dir() and (tmp_path / "models").is_dir()
