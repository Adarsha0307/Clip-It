"""Caption engine (.ass) - pure functions, no ffmpeg."""
import re

from app.render import (BLACK, MAX_CHUNK_SECONDS, MAX_CHUNK_WORDS, WHITE, YELLOW, Word, ass_escape, ass_time,
                        build_ass, chunk_words, clip_words, words_from_transcript)


def _words(n, step=0.2, dur=0.18, text="w"):
    return [Word(f"{text}{i}", i * step, i * step + dur) for i in range(n)]


def _dialogues(ass: str) -> list[str]:
    return [l for l in ass.splitlines() if l.startswith("Dialogue:")]


def test_ass_time_format():
    assert ass_time(0) == "0:00:00.00"
    assert ass_time(1.234) == "0:00:01.23"
    assert ass_time(61.5) == "0:01:01.50"
    assert ass_time(3725.999) == "1:02:06.00"
    assert ass_time(-1) == "0:00:00.00"


def test_chunks_max_four_words():
    chunks = chunk_words(_words(10, step=0.1, dur=0.08))
    assert [len(c) for c in chunks] == [4, 4, 2]
    assert all(len(c) <= MAX_CHUNK_WORDS for c in chunks)


def test_chunks_max_duration():
    chunks = chunk_words(_words(8, step=0.5, dur=0.45))  # slow speech: 4 words would span 1.95 s
    for c in chunks:
        assert c[-1].end - c[0].start <= MAX_CHUNK_SECONDS + 1e-9
    assert sum(len(c) for c in chunks) == 8


def test_single_long_word_gets_own_chunk():
    chunks = chunk_words([Word("aaa", 0, 2.0), Word("b", 2.0, 2.2)])
    assert [[w.text for w in c] for c in chunks] == [["aaa"], ["b"]]


def test_chunks_preserve_order_and_count():
    ws = _words(23, step=0.17, dur=0.15)
    assert [w for c in chunk_words(ws) for w in c] == ws


def test_one_dialogue_per_word_with_active_word_yellow():
    ws = [Word("Hello", 0.0, 0.3), Word("friends", 0.4, 0.8), Word("welcome", 0.9, 1.15)]
    ds = _dialogues(build_ass(ws))
    assert len(ds) == 3
    for i, (d, w) in enumerate(zip(ds, ws)):
        assert f"{{\\c{YELLOW}&}}{w.text}{{\\c{WHITE}&}}" in d  # only the active word is highlighted
        assert d.count(YELLOW) == 1
        for other in ws:
            assert other.text in d  # whole chunk visible
    # active word stays lit until the next word starts; last ends at its own end
    assert ",0:00:00.00,0:00:00.40," in ds[0]
    assert ",0:00:00.40,0:00:00.90," in ds[1]
    assert ",0:00:00.90,0:00:01.15," in ds[2]


def test_events_never_overlap():
    ws = _words(30, step=0.23, dur=0.2)
    spans = []
    for d in _dialogues(build_ass(ws)):
        s, e = re.match(r"Dialogue: 0,([^,]+),([^,]+),", d).groups()
        spans.append((s, e))
    to_s = lambda t: (lambda h, m, s: int(h) * 3600 + int(m) * 60 + float(s))(*t.split(":"))
    for (s1, e1), (s2, _) in zip(spans, spans[1:]):
        assert to_s(e1) <= to_s(s2) + 1e-9


def test_style_white_text_black_outline_noto_fonts_1080x1920():
    ass = build_ass(_words(2))
    assert "PlayResX: 1080" in ass and "PlayResY: 1920" in ass
    latin = next(l for l in ass.splitlines() if l.startswith("Style: Latin,"))
    deva = next(l for l in ass.splitlines() if l.startswith("Style: Deva,"))
    assert latin.startswith("Style: Latin,Noto Sans,")
    assert deva.startswith("Style: Deva,Noto Sans Devanagari,")
    f = latin.split(",")
    assert f[3] == WHITE and f[5] == BLACK  # primary white, outline black
    assert int(f[16]) > 0 and f[15] == "1"  # outline width, BorderStyle 1 = outline


def test_devanagari_chunk_uses_devanagari_font():
    ds = _dialogues(build_ass([Word("नमस्ते", 0, 0.4), Word("दोस्तों", 0.4, 0.9)]))
    assert all(",Deva,," in d for d in ds)
    assert "नमस्ते" in ds[0]
    ds = _dialogues(build_ass([Word("namaste", 0, 0.4)]))
    assert ",Latin,," in ds[0]


def test_user_text_cannot_inject_ass_overrides():
    assert "{" not in ass_escape("{\\b1}evil") and "\\" not in ass_escape("{\\b1}evil")
    d = _dialogues(build_ass([Word("{\\pos(0,0)}x", 0, 0.5)]))[0]
    assert "\\pos" not in d
    assert "\n" not in ass_escape("a\nb")


def test_clip_words_shift_and_clamp():
    ws = [Word("a", 9.5, 10.2), Word("b", 10.3, 10.6), Word("c", 19.9, 20.4), Word("d", 21, 21.5)]
    got = clip_words(ws, 10.0, 20.0)
    assert [w.text for w in got] == ["a", "b", "c"]
    assert got[0].start == 0.0 and abs(got[0].end - 0.2) < 1e-9
    assert abs(got[1].start - 0.3) < 1e-9
    assert abs(got[2].end - 10.0) < 1e-9  # clamped to clip length


def test_words_from_transcript_skips_empty():
    t = {"segments": [{"words": [{"w": " Hi", "start": 0, "end": 0.2}, {"w": "  ", "start": 0.2, "end": 0.3}]},
                      {"words": [{"w": "there", "start": 0.4, "end": 0.7}]}]}
    assert [(w.text, w.start) for w in words_from_transcript(t)] == [("Hi", 0.0), ("there", 0.4)]


def test_empty_words_gives_valid_ass_without_events():
    ass = build_ass([])
    assert "[Events]" in ass and not _dialogues(ass)


def test_hyphen_split_numbers_join_without_spaces():
    """Bug: Whisper splits '50-30-20' into '50', '-30', '-20' and captions showed '50 -30 -20'."""
    ds = _dialogues(build_ass([Word("Yeh", 0, 0.2), Word("50", 0.2, 0.4), Word("-30", 0.4, 0.6), Word("-20", 0.6, 0.8)]))
    assert len(ds) == 4  # still one caption event per word: timing unchanged
    plain = re.sub(r"\{[^}]*\}", "", ds[0].split(",,0,0,0,,", 1)[1])  # text after the fixed style fields
    assert plain == "Yeh 50-30-20"
