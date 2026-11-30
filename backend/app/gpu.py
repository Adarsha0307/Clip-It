"""CUDA runtime discovery for faster-whisper (CTranslate2) on Windows.

CTranslate2 needs cuBLAS 12 + cuDNN 9 DLLs. They can come from a CUDA toolkit on PATH,
or from NVIDIA's pip wheels (nvidia-cublas-cu12 / nvidia-cudnn-cu12) installed in the venv.
"""
import ctypes
import os
import sys
from functools import lru_cache
from pathlib import Path

REQUIRED_DLLS = ("cublas64_12.dll", "cudnn64_9.dll")


def _pip_nvidia_bin_dirs() -> list[Path]:
    base = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    return [p for p in base.glob("*/bin") if p.is_dir()] if base.is_dir() else []


@lru_cache
def register_cuda_dll_dirs() -> None:
    """Make pip-installed NVIDIA DLLs findable. Safe no-op if none are installed."""
    if os.name != "nt":
        return
    dirs = _pip_nvidia_bin_dirs()
    for d in dirs:
        os.add_dll_directory(str(d))
    if dirs:  # cuDNN 9 loads its sub-libraries via PATH, not the DLL directory list
        os.environ["PATH"] = os.pathsep.join(map(str, dirs)) + os.pathsep + os.environ.get("PATH", "")


@lru_cache
def missing_cuda_dlls() -> tuple[str, ...]:
    if os.name != "nt":
        return ()
    register_cuda_dll_dirs()
    missing = []
    for name in REQUIRED_DLLS:
        try:
            ctypes.WinDLL(name)
        except OSError:
            missing.append(name)
    return tuple(missing)
