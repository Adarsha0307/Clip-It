"""Automatic CREATE graphics: line timing, headlines (LLM mocked + rules), drawing."""
from pathlib import Path

import pytest

from app import motion
from app.media import MediaError, probe
from app.render import Word


def _words(groups, pause=0.6, gap=0.05, step=0.3):
    """Words for several lines: `pause` s between lines, `gap` s between words."""
    out, t = [], 0.0
    for n in groups:
        for k in range(n):
            out.append(Word(f"w{len(out)}", t, t + step - gap))
            t += step
        t += pause
    return out, t


def test_line_times_cut_at_the_pauses_between_lines():
    words, total = _words([5, 8, 4])
    lines = ["a b c d e", "f g h i j k l m", "n o p q"]
    times = motion.line_times(lines, words, total)
    assert len(times) == 3 and times[0][0] == 0 and times[-1][1] == pytest.approx(total)
    # cut 1 sits in the pause after word 5, cut 2 after word 13
    assert words[4].end < times[0][1] < words[5].start
    assert words[12].end < times[1][1] < words[13].start


def test_line_times_tolerate_word_count_mismatch():
    """Own recordings never match the script word for word: the cut still lands in the nearby pause."""
    words, total = _words([6, 6, 6])
    lines = ["one two three four five", "six seven eight nine ten eleven twelve", "x y z w v u"]  # 5/7/6 words
    times = motion.line_times(lines, words, total)
    assert words[5].end < times[0][1] < words[6].start
    assert all(b > a for a, b in times)


def test_single_line_and_no_words():
    assert motion.line_times(["only line"], [], 7.0) == [(0.0, 7.0)]
    assert motion.line_times(["a", "b"], [], 10.0) == [(0.0, 5.0), (5.0, 10.0)]


def test_fallback_headline_keeps_numbers_and_key_words():
    h = motion.tidy(motion.fallback_headline("Salary ka 50 percent zaroorat pe: rent, khana, bills."))
    assert h.startswith("50%") and len(h.split()) <= 3
    assert motion.tidy("30 percent shauk") == "30% SHAUK"


def test_llm_headlines_used_when_they_reuse_the_line(fake_llm):
    lines = ["Salary ka 50 percent zaroorat pe", "Aise money hacks ke liye follow karo"]
    fake_llm({"headlines": ["50% zaroorat", "follow karo"]})
    heads, method = motion.headlines(lines)
    assert method == "llm" and heads == ["50% ZAROORAT", "FOLLOW KARO"]


def test_translated_headlines_rejected_then_rules(fake_llm):
    """Bug: qwen2.5:7b translated Hinglish headlines into English ('ESSENTIALS', 'DESIRES'); headline words
    must now come from their own line, else the rule-based headline is used."""
    lines = ["Salary ka 50 percent zaroorat pe", "30 percent apne shauk pe"]
    sent = fake_llm({"headlines": ["50% ESSENTIALS", "30% DESIRES"]}, {"headlines": ["50% ESSENTIALS", "30% DESIRES"]})
    heads, method = motion.headlines(lines)
    assert len(sent) == 2 and method == "rules"
    assert heads[0].startswith("50%") and "ESSENTIALS" not in heads[0]


def test_headlines_when_ollama_down(ollama_down):
    heads, method = motion.headlines(["Emergency fund banao, mushkil waqt mein kaam aayega"])
    assert method == "rules" and heads and heads[0].isupper()


def test_render_motion_makes_a_timed_vertical_video(tmp_path):
    lines = ["Salary gayab?", "50 percent zaroorat", "Follow karo"]
    out = motion.render_motion(lines, ["SALARY GAYAB?", "50% ZAROORAT", "FOLLOW KARO"],
                               [(0, 1.0), (1.0, 2.2), (2.2, 3.0)], tmp_path / "g.mp4")
    info = probe(out)
    assert (info.width, info.height) == (1080, 1920) and info.fps == pytest.approx(30)
    assert abs(info.duration - 3.0) < 0.1


def test_render_motion_devanagari_headline(tmp_path):
    out = motion.render_motion(["नमस्ते दोस्तों"], ["नमस्ते दोस्तों"], [(0, 1.0)], tmp_path / "d.mp4")
    assert probe(out).height == 1920


def test_render_motion_mismatched_inputs():
    with pytest.raises(MediaError):
        motion.render_motion(["a", "b"], ["A"], [(0, 1)], Path("x.mp4"))


def test_headline_wrap_does_not_orphan_a_short_word():
    """Bug: 'SALARY AATE HI' wrapped as 'SALARY AATE' / 'HI' - one tiny word alone on the second row."""
    assert motion._wrap("SALARY AATE HI") == ["SALARY", "AATE HI"]
    assert motion._wrap("FOLLOW MONEY HACKS") == ["FOLLOW", "MONEY HACKS"]
    assert motion._wrap("30% SHAUK") == ["30% SHAUK"]


def test_fallback_headlines_skip_counting_words():
    """Bug: with Ollama down, rule headlines read 'DOOSRA CHARGER ZAROORAT' / 'TEESRA CHARGING TURANT' - the
    counting words took the place of the content."""
    h2 = motion.tidy(motion.fallback_headline("Doosra: fast charger sirf zaroorat pe use karo, roz nahi."))
    h3 = motion.tidy(motion.fallback_headline("Teesra: phone garam ho jaye toh charging turant hata do."))
    assert "DOOSRA" not in h2 and "CHARGER" in h2
    assert "TEESRA" not in h3 and "CHARGING" in h3


def test_optional_ai_steps_give_up_sooner(fake_llm):
    """Bug: after an Ollama update, model loads hung ~100 s per attempt and an auto Short sat at 1% for
    minutes. Steps that have a fallback (headlines, Devanagari voice text) now wait at most 60 s."""
    sent = fake_llm({"headlines": ["50% ZAROORAT"]})
    motion.headlines(["Salary ka 50 percent zaroorat pe"])
    from app import llm, tts
    assert tts.OPTIONAL_AI_TIMEOUT_S <= 60
    captured = {}

    def spy(payload, timeout):
        captured["timeout"] = timeout
        return {"message": {"content": '{"headlines": ["50% ZAROORAT"]}'}}

    import pytest as _pytest  # noqa: F401
    llm._post = spy  # restored by fake_llm's monkeypatch at teardown
    motion.headlines(["Salary ka 50 percent zaroorat pe"])
    assert captured["timeout"] <= 60 and sent
