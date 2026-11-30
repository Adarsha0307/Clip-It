"""Kokoro TTS wrapper: availability, Devanagari conversion (LLM mocked), fallback, real synthesis."""
import wave

import pytest

from app import config, tts


class FakeKokoro:
    def __init__(self):
        self.calls = []

    def create(self, text, voice, speed, lang):
        import numpy as np

        self.calls.append((text, voice, lang))
        return np.zeros(24000, dtype="float32"), 24000


@pytest.fixture
def fake_kokoro(monkeypatch):
    k = FakeKokoro()
    monkeypatch.setattr(tts, "available", lambda: (True, "ok"))
    monkeypatch.setattr(tts, "_get", lambda: k)
    return k


def test_unavailable_without_model_files(monkeypatch, tmp_path):
    monkeypatch.setenv("KOKORO_MODEL_PATH", str(tmp_path / "nope.onnx"))
    config.get_settings.cache_clear()
    ok, reason = tts.available()
    assert not ok and "model files" in reason
    with pytest.raises(RuntimeError, match="not available"):
        tts.synthesize("namaste", tmp_path / "x.wav")


def test_roman_script_converted_to_devanagari_first(fake_kokoro, fake_llm, tmp_path):
    sent = fake_llm({"devanagari": "नमस्ते दोस्तों, आज यूट्यूब टिप्स"})
    info = tts.synthesize("Namaste doston, aaj YouTube tips", tmp_path / "v.wav", voice="hf_beta")
    assert fake_kokoro.calls == [("नमस्ते दोस्तों, आज यूट्यूब टिप्स", "hf_beta", "hi")]
    assert info["input_script"] == "devanagari" and info["lang"] == "hi" and info["seconds"] == 1.0
    assert "robotic" in info["warning"]
    assert sent[0]["options"]["temperature"] == 0.0
    with wave.open(str(tmp_path / "v.wav")) as w:
        assert w.getnchannels() == 1 and w.getframerate() == 24000


def test_llm_failure_falls_back_to_roman_with_stronger_warning(fake_kokoro, ollama_down, tmp_path):
    info = tts.synthesize("Namaste doston", tmp_path / "v.wav")
    assert fake_kokoro.calls == [("Namaste doston", "hf_alpha", "en-us")]
    assert info["input_script"] == "roman" and "English accent" in info["warning"]


def test_devanagari_input_skips_llm(fake_kokoro, ollama_down, tmp_path):
    tts.synthesize("नमस्ते दोस्तों", tmp_path / "v.wav")
    assert ollama_down == [] and fake_kokoro.calls[0][2] == "hi"


@pytest.mark.parametrize("reply,ok", [("नमस्ते दोस्तों आज", True), ("Namaste doston aaj", False),
                                      ("नम", False)])
def test_devanagari_validator(reply, ok):
    v = tts._validate_deva("Namaste doston aaj")
    if ok:
        assert v({"devanagari": reply}) == reply
    else:
        with pytest.raises(ValueError):
            v({"devanagari": reply})


def test_unknown_voice_rejected(fake_kokoro, tmp_path):
    with pytest.raises(RuntimeError, match="Unknown voice"):
        tts.synthesize("नमस्ते", tmp_path / "v.wav", voice="af_heart")


@pytest.fixture
def real_kokoro():
    s = config.Settings(_env_file=config.BACKEND_DIR / ".env")
    if not (s.kokoro_model_path.is_file() and s.kokoro_voices_path.is_file()):
        pytest.skip("Kokoro model files not installed")
    return s


def test_real_kokoro_hindi_synthesis(real_kokoro, monkeypatch, tmp_path):
    monkeypatch.setenv("KOKORO_MODEL_PATH", str(real_kokoro.kokoro_model_path))
    monkeypatch.setenv("KOKORO_VOICES_PATH", str(real_kokoro.kokoro_voices_path))
    config.get_settings.cache_clear()
    info = tts.synthesize("नमस्ते दोस्तों, आज हम तीन टिप्स देखेंगे।", tmp_path / "v.wav")
    print(f"\n  {info['seconds']}s audio in {info['synth_seconds']}s on CPU ({info['voice']}, {info['lang']})")
    assert 1.5 < info["seconds"] < 10 and info["lang"] == "hi"
    assert (tmp_path / "v.wav").stat().st_size > 50_000
