"""faster-whisper wrapper. The model is loaded once per worker process (lazy singleton)."""
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import get_settings
from .gpu import register_cuda_dll_dirs
from .health import whisper_device

log = logging.getLogger("transcribe")


@dataclass
class LoadedModel:
    model: object
    name: str
    device: str
    compute_type: str


_loaded: LoadedModel | None = None


def _load(name: str, device: str, compute_type: str):
    """Use the local cache first: no network round-trip, and works when the internet is down/flaky.
    Only download if the model has never been fetched."""
    from faster_whisper import WhisperModel  # heavy import, after HF_HOME + DLL dirs are set

    try:
        return WhisperModel(name, device=device, compute_type=compute_type, local_files_only=True)
    except Exception as e:
        if "local" not in str(e).lower() and "cache" not in str(e).lower() and "snapshot" not in str(e).lower():
            raise  # a real load error (DLL, VRAM), not "not cached yet"
        log.info("model %s not cached; downloading once", name)
        return WhisperModel(name, device=device, compute_type=compute_type)


def get_model() -> LoadedModel:
    """Load on first use. cuda: large-v3-turbo/int8_float16; on any cuda failure fall back to cpu small/int8."""
    global _loaded
    if _loaded is not None:
        return _loaded
    s = get_settings()
    register_cuda_dll_dirs()
    if whisper_device()["device"] == "cuda":
        try:
            m = _load(s.whisper_model_gpu, "cuda", s.whisper_compute_gpu)
            _loaded = LoadedModel(m, s.whisper_model_gpu, "cuda", s.whisper_compute_gpu)
            return _loaded
        except Exception as e:  # e.g. missing DLL, out of VRAM
            log.warning("cuda model load failed (%s); falling back to cpu", e)
    m = _load(s.whisper_model_cpu, "cpu", s.whisper_compute_cpu)
    _loaded = LoadedModel(m, s.whisper_model_cpu, "cpu", s.whisper_compute_cpu)
    return _loaded


EN_MIN_PROB = 0.7          # English only when Whisper is sure: forcing "en" on Hinglish makes it translate
DETECT_SEGMENTS = 4        # listen to up to 4 x 30 s of speech, not just the (often silent) intro
# large-v3-turbo often drops capitals and punctuation in English (measured on a podcast: 2 capitals, 1 full
# stop in 60 s); a short punctuated example as the initial prompt brings them back (24 capitals, 23 stops).
EN_STYLE_PROMPT = "Hello, everyone. Welcome back! Today, we'll talk about something important."


def choose_language(model, wav: Path, setting: str) -> dict:
    """Pick the transcription language for one file.

    'hi'/'en' in settings = fixed. 'auto' = detect: English if confidently English, otherwise Hindi.
    Hindi speech is often detected as Urdu (-> Arabic script) or Punjabi, so anything that is not clearly
    English is transcribed as Hindi, which also covers Hinglish. Detection failure -> Hindi (old behaviour).
    """
    setting = (setting or "auto").strip().lower()
    if setting != "auto":
        return {"language": setting, "detected": None, "probability": None, "method": "fixed"}
    try:
        from faster_whisper.audio import decode_audio  # heavy import, only after runtime dirs are set

        audio = decode_audio(str(wav), sampling_rate=16000)
        detected, prob, _ = model.detect_language(audio, vad_filter=True, language_detection_segments=DETECT_SEGMENTS)
    except Exception as e:  # never fail a job over detection: Hindi is the product's default
        log.warning("language detection failed (%s); using Hindi", e)
        return {"language": "hi", "detected": None, "probability": None, "method": "fallback"}
    lang = "en" if detected == "en" and prob >= EN_MIN_PROB else "hi"
    return {"language": lang, "detected": detected, "probability": round(float(prob), 3), "method": "auto"}


def transcribe(wav: Path, on_progress: Callable[[float], None] | None = None, initial_prompt: str | None = None) -> dict:
    """Return transcript dict: {language, duration, model, device, segments:[{id,start,end,text,words:[{w,start,end,p}]}]}"""
    s = get_settings()
    lm = get_model()
    t0 = time.time()
    lang = choose_language(lm.model, wav, s.whisper_language)
    segments, info = lm.model.transcribe(
        str(wav),
        language=lang["language"],
        beam_size=s.whisper_beam_size,
        vad_filter=True,
        word_timestamps=True,
        condition_on_previous_text=False,  # avoids repetition loops on long videos
        # CREATE: the script, so Whisper spells the creator's words; English CLIP videos: punctuation style
        initial_prompt=initial_prompt or (EN_STYLE_PROMPT if lang["language"] == "en" else None),
        # the initial prompt only reaches the first 30 s window (condition_on_previous_text is off);
        # hotwords go into every window, so punctuation doesn't fade later on (measured: 7 -> 25 stops)
        hotwords=EN_STYLE_PROMPT if lang["language"] == "en" and not initial_prompt else None,
    )
    out = []
    for seg in segments:  # generator: decoding happens while iterating
        words = [
            {"w": w.word.strip(), "start": round(float(w.start), 3), "end": round(float(w.end), 3),
             "p": round(float(w.probability), 3)}
            for w in (seg.words or []) if w.word.strip()
        ]
        if words:
            out.append({"id": len(out), "start": words[0]["start"], "end": words[-1]["end"],
                        "text": " ".join(w["w"] for w in words), "words": words})
        if on_progress and info.duration:
            on_progress(min(1.0, float(seg.end) / float(info.duration)))
    return {
        "language": info.language,
        "language_detection": lang,  # what was detected and why this language was used
        "duration": round(float(info.duration), 2),
        "model": lm.name,
        "device": lm.device,
        "compute_type": lm.compute_type,
        "transcribe_seconds": round(time.time() - t0, 2),
        "segments": out,
    }


def _ts(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    sec, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


def to_srt(transcript: dict) -> str:
    blocks = [
        f"{i}\n{_ts(seg['start'])} --> {_ts(seg['end'])}\n{seg['text']}\n"
        for i, seg in enumerate(transcript["segments"], 1)
    ]
    return "\n".join(blocks)
