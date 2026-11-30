"""Devanagari -> Roman Hinglish: rules, LLM (mocked), fallback, word count invariant."""
import pytest

from app import translit
from app.translit import rule_roman, to_roman


@pytest.mark.parametrize("deva,roman", [
    ("नमस्ते", "namaste"), ("दोस्तों,", "doston,"), ("आज", "aaj"), ("समझना", "samajhna"), ("कमल", "kamal"),
    ("बदलने", "badalne"), ("सबसे", "sabse"), ("कहानी", "kahaani"), ("संबंध", "sambandh"), ("ज़िंदगी", "zindgi"),
    ("लड़का", "larka"), ("देखेंगे।", "dekhenge."), ("नहीं", "nahi"), ("में", "mein"), ("है", "hai"),
    ("२०२४", "2024"), ("न", "na"), ("थी", "thi"),
])
def test_rule_based_examples(deva, roman):
    assert rule_roman(deva) == roman


def test_rules_leave_latin_and_mixed_tokens_alone():
    assert rule_roman("YouTube") == "YouTube"
    assert rule_roman("100%") == "100%"
    assert not translit.DEVA.search(rule_roman("YouTube-चैनल"))


def test_word_count_never_changes_with_rules(ollama_down):
    words = ["नमस्ते", "दोस्तों,", "आज", "YouTube", "पर", "तीन", "टिप्स", "!", "ok"]
    out, method = to_roman(words)
    assert len(out) == len(words) and method == "rules"
    assert out[3] == "YouTube" and out[7] == "!" and out[8] == "ok"
    assert not any(translit.DEVA.search(w) for w in out)


def test_no_devanagari_means_no_llm_call(ollama_down):
    out, method = to_roman(["hello", "friends"])
    assert out == ["hello", "friends"] and method == "none" and ollama_down == []


def test_llm_result_used(fake_llm):
    sent = fake_llm({"roman": ["namaste", "doston"]})
    out, method = to_roman(["नमस्ते", "hi", "दोस्तों"])
    assert out == ["namaste", "hi", "doston"] and method == "llm"
    assert sent[0]["format"] == "json" and sent[0]["options"]["temperature"] == 0.0


def test_llm_wrong_length_twice_falls_back_to_rules(fake_llm):
    sent = fake_llm({"roman": ["namaste"]}, {"roman": ["a", "b", "c"]})
    out, method = to_roman(["नमस्ते", "दोस्तों"])
    assert len(sent) == 2 and method == "rules" and out == ["namaste", "doston"]


def test_llm_output_still_devanagari_rejected(fake_llm):
    fake_llm({"roman": ["नमस्ते"]}, {"roman": ["namaste"]})
    out, method = to_roman(["नमस्ते"])
    assert out == ["namaste"] and method == "llm"


def test_llm_down_is_tried_once_across_batches(ollama_down, monkeypatch):
    monkeypatch.setattr(translit, "LLM_BATCH", 2)
    out, method = to_roman(["नमस्ते"] * 7)
    assert len(ollama_down) == 1 and method == "rules" and out == ["namaste"] * 7


def test_mixed_llm_and_rules_batches(fake_llm, monkeypatch):
    monkeypatch.setattr(translit, "LLM_BATCH", 2)
    fake_llm({"roman": ["namaste", "doston"]}, "bad", "bad")
    out, method = to_roman(["नमस्ते", "दोस्तों", "आज", "हम"])
    assert out == ["namaste", "doston", "aaj", "hum"] and method == "llm+rules"


@pytest.mark.ollama
def test_real_ollama_transliteration():
    words = "नमस्ते दोस्तों, आज हम YouTube पर ग्रो करने के तीन आसान तरीके देखेंगे।".split()
    out, method = to_roman(words)
    print(f"\n  method={method}: {' '.join(out)}")
    assert method in ("llm", "llm+rules") and len(out) == len(words)
    assert not any(translit.DEVA.search(w) for w in out)


def test_llm_spelling_with_wrong_consonants_replaced_by_rules(fake_llm):
    """Bug: qwen2.5:7b returned 'kne' for करने and 'ki' for के; captions showed wrong words.
    LLM words whose consonant skeleton differs from the rule spelling (or common words) now use rules."""
    fake_llm({"roman": ["kne", "ki", "tarike", "zindagi"]})
    out, method = to_roman(["करने", "के", "तरीके", "ज़िंदगी"])
    assert out == ["karne", "ke", "tarike", "zindagi"]  # natural LLM spellings kept when consonants agree
    assert method == "llm+rules"


def test_skeleton_ignores_vowel_spelling_differences():
    sk = translit._skeleton
    assert sk("tarike") == sk("tareeke") and sk("zindagi") == sk("zindgi") == sk("jindagi")
    assert sk("karne") != sk("kne")


def test_skeleton_collapses_doubled_consonants():
    """Bug: the regex backreference was corrupted to a control byte, so 'patthar' != 'pathar' and correct
    LLM spellings with single/double letters were needlessly replaced by rules."""
    sk = translit._skeleton
    assert sk("patthar") == sk("pathar") == "ptr"
    assert sk("accha") == sk("achchha")


def test_danda_converted_after_common_words():
    """Bug: for dictionary words the Devanagari full stop was kept ('hai।'), so Roman captions showed a
    Devanagari character."""
    assert rule_roman("है।") == "hai."
    assert rule_roman("नहीं॥") == "nahi."
    assert not translit.DEVA.search(rule_roman("में।"))
