"""Optional Kokoro TTS (kokoro-onnx, CPU) for CREATE scripts.

Measured on this machine (2026-11-28): Kokoro's Hindi voices are clearly intelligible when given
DEVANAGARI text (Whisper recovered ~93% of the words) but read Roman Hinglish with an English accent
(~75-82%). So the Roman script is first converted to Devanagari by the local LLM; if that fails we
synthesise the Roman text and return a warning. Naturalness/prosody is not measured - listen first.
"""
import logging
import re
import time
import wave
from pathlib import Path

from . import llm
from .config import get_settings

log = logging.getLogger("tts")

DEVA = re.compile(r"[ऀ-ॿ]")
LATIN = re.compile(r"[A-Za-z]")
HINDI_VOICES = ("hf_alpha", "hf_beta", "hm_omega", "hm_psi")
QUALITY_NOTE = ("Kokoro's Hindi voice is understandable but can sound robotic, and English words may be "
                "mispronounced. Your own recording will sound much more natural.")

_kokoro = None


def available() -> tuple[bool, str]:
    s = get_settings()
    if not (s.kokoro_model_path.is_file() and s.kokoro_voices_path.is_file()):
        return False, "Kokoro model files are not installed"
    try:
        import kokoro_onnx  # noqa: F401
    except Exception as e:  # pragma: no cover - depends on the install
        return False, f"kokoro-onnx is not installed ({e.__class__.__name__})"
    return True, "ok"


def _get():
    global _kokoro
    if _kokoro is None:
        from kokoro_onnx import Kokoro  # heavy import, only when TTS is actually used

        s = get_settings()
        _kokoro = Kokoro(str(s.kokoro_model_path), str(s.kokoro_voices_path))
    return _kokoro


SYSTEM = (
    "You convert Hinglish written in Roman letters into Devanagari script for a Hindi text-to-speech engine. "
    "Do not translate or change words. Write English words phonetically in Devanagari (YouTube -> यूट्यूब, "
    "tips -> टिप्स). Keep punctuation. Reply with JSON only."
)


def _validate_deva(src: str):
    def validate(obj) -> str:
        text = str(obj["devanagari"]).strip()
        deva, latin = len(DEVA.findall(text)), len(LATIN.findall(text))
        if deva == 0 or latin > deva * 0.15:
            raise ValueError("the text must be written in Devanagari")
        if not 0.5 <= len(text) / max(1, len(src)) <= 2.0:
            raise ValueError("the text must keep every word (length changed too much)")
        return text
    return validate


# Demonstration: English words are spelled out in Devanagari, never translated (measured: without it the
# 7B model translated "helps in digestion" into Hindi words, so the voice said something else).
EXAMPLE = ("Convert to Devanagari:\nYeh tip really helps in digestion, aur battery life bhi improve hoti hai.",
           '{"devanagari": "यह टिप रियली हेल्प्स इन डाइजेशन, और बैटरी लाइफ भी इम्प्रूव होती है।"}')


def to_devanagari(text: str) -> str | None:
    user = f'Convert to Devanagari:\n{text}\nReturn exactly: {{"devanagari": "..."}}'
    try:
        return llm.chat_json(SYSTEM, user, _validate_deva(text), temperature=0.0, examples=[EXAMPLE], timeout=OPTIONAL_AI_TIMEOUT_S)
    except llm.LLMError as e:
        log.warning("Devanagari conversion failed: %s", e)
        return None


LINE_PAUSE_S = 0.35  # silence between script lines: natural pauses, and clear cut points for the visuals
# optional AI step (it has a fallback): if Ollama hangs, give up sooner (an update once made loads hang 100 s)
OPTIONAL_AI_TIMEOUT_S = 60


def to_devanagari_lines(lines: list[str]) -> list[str] | None:
    """All lines in one LLM call; each line checked like to_devanagari. None if the LLM can't do it."""
    import json

    def validate(obj) -> list[str]:
        out = obj["lines"]
        if not isinstance(out, list) or len(out) != len(lines):
            raise ValueError(f"'lines' must be a list of exactly {len(lines)} strings")
        return [_validate_deva(src)({"devanagari": d}) for src, d in zip(lines, out)]

    user = (f"Convert each line to Devanagari:\n{json.dumps(lines, ensure_ascii=False)}\n"
            f'Return exactly: {{"lines": [...{len(lines)} strings...]}}')
    try:
        return llm.chat_json(SYSTEM, user, validate, temperature=0.0, examples=[EXAMPLE], timeout=OPTIONAL_AI_TIMEOUT_S)
    except llm.LLMError as e:
        log.warning("Devanagari conversion failed: %s", e)
        return None


def synthesize(text: str | list[str], out_wav: Path, voice: str | None = None, speed: float = 1.0) -> dict:
    """Write a mono 16-bit WAV. `text` may be a list of script lines: each is read separately with a short
    pause between (better pacing than one long block). Returns {voice, lang, input_script, seconds, ...}."""
    ok, reason = available()
    if not ok:
        raise RuntimeError(f"Text-to-speech is not available: {reason}")
    voice = voice or get_settings().kokoro_voice
    if voice not in HINDI_VOICES:
        raise RuntimeError(f"Unknown voice {voice!r}")
    lines = [text] if isinstance(text, str) else [l for l in text if l.strip()]
    if not lines:
        raise RuntimeError("There is no text to read")
    joined = " ".join(lines)
    if DEVA.search(joined) and not LATIN.search(joined):
        deva = lines
    elif len(lines) == 1:
        one = to_devanagari(lines[0])
        deva = [one] if one else None
    else:
        deva = to_devanagari_lines(lines)
    warning = QUALITY_NOTE
    if deva:
        tts_lines, lang, script = deva, "hi", "devanagari"
    else:  # the LLM could not convert: Roman through the English phonemizer, noticeably worse
        tts_lines, lang, script = lines, "en-us", "roman"
        warning = ("Could not convert the script to Devanagari, so the voice reads Roman text with an English "
                   "accent. " + QUALITY_NOTE)
    import numpy as np

    t0 = time.monotonic()
    parts, sr = [], 24000
    for i, line in enumerate(tts_lines):
        s, sr = _get().create(line, voice=voice, speed=speed, lang=lang)
        parts.append(np.asarray(s, dtype=np.float32))
        if i < len(tts_lines) - 1:
            parts.append(np.zeros(int(sr * LINE_PAUSE_S), dtype=np.float32))
    samples = np.concatenate(parts)
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(str(out_wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return {"voice": voice, "lang": lang, "input_script": script, "seconds": round(len(samples) / sr, 2),
            "synth_seconds": round(time.monotonic() - t0, 2), "warning": warning}
