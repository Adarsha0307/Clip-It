"""Clip suggestions: 3 non-overlapping 20-60 s clips snapped to word boundaries.

Local LLM picks transcript lines; every pick is then repaired/validated in code (length, overlap, word
snapping), so the LLM can never produce an invalid clip. Heuristic fallback when the LLM is down/invalid.
"""
import bisect
import re
from dataclasses import dataclass

from . import llm

MIN_LEN, MAX_LEN, WANT = 20.0, 60.0, 3
EPS = 1e-6
PROMPT_CHAR_BUDGET = 12000  # keeps a 60-min transcript inside num_ctx on a 6 GB GPU
MAX_BLOCK_SECONDS = 15.0

HOOK_WORDS = re.compile(
    r"\b(kya|kyun|kyon|kaise|kaun|kab|sach|galti|secret|raaz|tip|tips|mistake|why|how|what|never|always|"
    r"important|problem|truth)\b|क्या|क्यों|कैसे|कौन|कब|सच|गलती|ग़लती|राज़|राज|ज़रूरी|जरूरी|समस्या", re.I)


SENTENCE_END = re.compile(r"[.?!।॥][\"')\]]*$")
PAUSE_S = 0.7        # a pause this long also ends a sentence (Hindi transcripts often have no punctuation)
START_SNAP_S = 6.0   # how far a clip start may move to land on a sentence start
PUNCT_MIN_RATIO = 0.03  # >= 1 sentence mark per ~33 words: the transcript is punctuated


@dataclass
class W:
    text: str
    start: float
    end: float
    seg: int          # segment index
    seg_end: bool     # last word of its Whisper segment (a line break, often mid-sentence)
    sent_end: bool = False    # ends a sentence: punctuation, a long pause, or the very last word
    sent_start: bool = False  # first word of a sentence


def flat_words(transcript: dict) -> list[W]:
    out = []
    for si, seg in enumerate(transcript.get("segments", [])):
        ws = [w for w in seg.get("words", []) if str(w.get("w", "")).strip()]
        for k, w in enumerate(ws):
            out.append(W(str(w["w"]).strip(), float(w["start"]), float(w["end"]), si, k == len(ws) - 1))
    # A punctuated transcript (English, now) marks real sentences, so an unpunctuated line break is mid-sentence.
    # With (almost) no punctuation (common in Hindi output) line breaks are the best sentence marks there are.
    punctuated = sum(bool(SENTENCE_END.search(w.text)) for w in out) >= max(3, len(out) * PUNCT_MIN_RATIO)
    for i, w in enumerate(out):
        nxt = out[i + 1] if i + 1 < len(out) else None
        w.sent_end = (nxt is None or bool(SENTENCE_END.search(w.text)) or nxt.start - w.end >= PAUSE_S
                      or (w.seg_end and not punctuated))
        w.sent_start = i == 0 or out[i - 1].sent_end
    return out


def start_quality(ws: list[W], i: int) -> int:
    """2 = starts a sentence, 1 = starts a Whisper line, 0 = mid-sentence."""
    if ws[i].sent_start:
        return 2
    return 1 if ws[i - 1].seg_end else 0


def end_quality(ws: list[W], i: int) -> int:
    return 2 if ws[i].sent_end else 1 if ws[i].seg_end else 0


# ---------------------------------------------------------------- window fitting

def _dur(ws: list[W], a: int, b: int) -> float:
    return ws[b].end - ws[a].start


def fit_window(ws: list[W], a: int, b: int) -> tuple[int, int] | None:
    """Adjust word indices [a, b] so the clip is 20-60 s, preferring to end on a sentence end."""
    n = len(ws)
    if n == 0:
        return None
    a, b = max(0, min(a, n - 1)), max(0, min(b, n - 1))
    if b < a:
        a, b = b, a
    while b > a and _dur(ws, a, b) > MAX_LEN + EPS:
        b -= 1
    while b < n - 1 and _dur(ws, a, b) < MIN_LEN - EPS and _dur(ws, a, b + 1) <= MAX_LEN + EPS:
        b += 1
    while a > 0 and _dur(ws, a, b) < MIN_LEN - EPS and _dur(ws, a - 1, b) <= MAX_LEN + EPS:
        a -= 1
    if not (MIN_LEN - EPS <= _dur(ws, a, b) <= MAX_LEN + EPS):
        return None
    # start on a sentence start (within a few seconds), not mid-sentence ("button... none... okay")
    if start_quality(ws, a) < 2:
        lo = bisect.bisect_left([w.start for w in ws], ws[a].start - START_SNAP_S)
        cands = [j for j in range(lo, n) if ws[j].start <= ws[a].start + START_SNAP_S and j <= b
                 and start_quality(ws, j) > start_quality(ws, a) and _dur(ws, j, b) <= MAX_LEN + EPS
                 and _dur(ws, j, min(n - 1, b + 200)) >= MIN_LEN - EPS]
        if cands:
            a = max(cands, key=lambda j: (start_quality(ws, j), -abs(ws[j].start - ws[a].start)))
    # end on the best boundary that keeps 20-60 s: a sentence end, else a line break, nearest the target
    if end_quality(ws, b) < 2 or _dur(ws, a, b) < MIN_LEN - EPS:
        cands, j = [], a
        while j < n and _dur(ws, a, j) <= MAX_LEN + EPS:  # only words inside the 60 s window
            if _dur(ws, a, j) >= MIN_LEN - EPS:
                cands.append(j)
            j += 1
        if not cands:
            return None
        b = max(cands, key=lambda j: (end_quality(ws, j), -abs(ws[j].end - ws[b].end)))
    return a, b


def _overlaps(c: tuple[int, int], chosen: list[tuple[int, int]], ws: list[W]) -> bool:
    s, e = ws[c[0]].start, ws[c[1]].end
    return any(s < ws[d[1]].end - EPS and ws[d[0]].start < e - EPS for d in chosen)


def _clip(ws: list[W], a: int, b: int, title: str, reason: str) -> dict:
    text = " ".join(w.text for w in ws[a:b + 1])
    return {"start": round(ws[a].start, 3), "end": round(ws[b].end, 3),
            "duration": round(ws[b].end - ws[a].start, 2),
            "title": (title or " ".join(text.split()[:6])).strip()[:80],
            "reason": reason.strip()[:200], "text": text[:300]}


# ---------------------------------------------------------------- heuristic

def _score(ws: list[W], a: int, b: int) -> float:
    d = _dur(ws, a, b)
    words = b - a + 1
    pauses = sum(max(0.0, ws[i + 1].start - ws[i].end - 1.0) for i in range(a, b))
    opening = " ".join(w.text for w in ws[a:min(b + 1, a + 12)])
    hook = 1.0 if ("?" in opening or HOOK_WORDS.search(opening)) else 0.0
    starts_clean = {2: 0.5, 1: 0.2, 0: 0.0}[start_quality(ws, a)]
    sweet = 0.3 if 30 <= d <= 50 else 0.0
    return words / d - 0.4 * pauses / d * 10 + hook + starts_clean + sweet


def heuristic(ws: list[W], want: int = WANT, chosen: list[tuple[int, int]] | None = None) -> list[tuple[int, int]]:
    """Score windows starting at every sentence start, then pick non-overlapping ones that maximise
    (number of clips, total score) - a greedy pick can waste room and return fewer clips than fit."""
    chosen = list(chosen or [])
    k_max = want - len(chosen)
    if k_max <= 0:
        return []
    starts = [i for i in range(len(ws)) if start_quality(ws, i) >= 1]  # sentence or line starts only
    cands = set()
    for a in starts:
        for target in (22.0, 30.0, 45.0, 58.0):
            b = a
            while b < len(ws) - 1 and ws[b + 1].end - ws[a].start <= target:
                b += 1
            if (f := fit_window(ws, a, b)) is not None and not _overlaps(f, chosen, ws):
                cands.add(f)
    cs = sorted(cands, key=lambda c: (ws[c[1]].end, c))
    if not cs:
        return []
    ends = [ws[c[1]].end for c in cs]
    scores = [_score(ws, *c) for c in cs]
    # weighted interval scheduling with at most k_max picks: dp[j][k] = best score using k of the first j
    neg = float("-inf")
    dp = [[0.0] + [neg] * k_max]
    prev = []
    for j, c in enumerate(cs):
        p = bisect.bisect_right(ends, ws[c[0]].start + EPS, 0, j)  # candidates ending before this one starts
        prev.append(p)
        row = list(dp[j])
        for k in range(1, k_max + 1):
            if dp[p][k - 1] > neg and dp[p][k - 1] + scores[j] > row[k]:
                row[k] = dp[p][k - 1] + scores[j]
        dp.append(row)
    k = max(k for k in range(k_max + 1) if dp[-1][k] > neg)
    picked, j = [], len(cs)
    while k > 0 and j > 0:
        if dp[j][k] == dp[j - 1][k]:
            j -= 1
        else:
            picked.append(cs[j - 1])
            j, k = prev[j - 1], k - 1
    return sorted(picked)


# ---------------------------------------------------------------- LLM

def _blocks(transcript: dict) -> list[dict]:
    """Prompt units: transcript lines, merged into <=15 s blocks when the transcript is long."""
    segs = [s for s in transcript.get("segments", []) if s.get("words")]
    units = [{"segs": [i], "start": s["start"], "end": s["end"], "text": s["text"]} for i, s in enumerate(segs)]
    if sum(len(u["text"]) for u in units) > PROMPT_CHAR_BUDGET and len(units) > 1:
        merged = []
        for u in units:
            if merged and u["end"] - merged[-1]["start"] <= MAX_BLOCK_SECONDS:
                m = merged[-1]
                m["segs"] += u["segs"]
                m["end"], m["text"] = u["end"], m["text"] + " " + u["text"]
            else:
                merged.append(dict(u, segs=list(u["segs"])))
        units = merged
    total = sum(len(u["text"]) for u in units)
    if total > PROMPT_CHAR_BUDGET:
        cap = max(30, PROMPT_CHAR_BUDGET // len(units))
        for u in units:
            if len(u["text"]) > cap:
                u["text"] = u["text"][:cap].rstrip() + "…"
    return units


def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


SYSTEM = (
    "You are an expert YouTube Shorts editor for Hindi/Hinglish creators. You pick the most engaging, "
    "self-contained moments from a transcript. Each clip must start with a strong hook, make sense without "
    "the rest of the video, and be 20-60 seconds long. Clips must not overlap. Reply with JSON only."
)


def _user_prompt(units: list[dict]) -> str:
    lines = "\n".join(f"[{i}] {_mmss(u['start'])}-{_mmss(u['end'])} {u['text']}" for i, u in enumerate(units))
    return (
        f"Transcript lines (index, time, text):\n{lines}\n\n"
        f"Pick the {WANT} best clips. Each clip is a range of consecutive lines from start_line to end_line "
        "(inclusive) lasting 20-60 seconds in total. Write a short catchy title in Roman Hinglish.\n"
        'Return exactly: {"clips":[{"start_line":0,"end_line":3,"title":"...","reason":"one sentence why"}]}'
    )


def _llm_validator(ws: list[W], units: list[dict], seg_first: dict, seg_last: dict):
    def validate(obj) -> list[tuple[tuple[int, int], str, str]]:
        clips = obj["clips"]
        if not isinstance(clips, list) or not clips:
            raise ValueError("'clips' must be a non-empty list")
        out: list[tuple[tuple[int, int], str, str]] = []
        for c in clips[:6]:
            sl, el = int(c["start_line"]), int(c["end_line"])
            if not (0 <= sl < len(units) and 0 <= el < len(units)):
                continue  # hallucinated index: skip this pick only
            if el < sl:
                sl, el = el, sl
            a, b = seg_first[units[sl]["segs"][0]], seg_last[units[el]["segs"][-1]]
            f = fit_window(ws, a, b)
            if f and not _overlaps(f, [o[0] for o in out], ws):
                out.append((f, str(c.get("title", "")), str(c.get("reason", ""))))
            if len(out) == WANT:
                break
        if not out:
            raise ValueError("no usable clip: line ranges invalid, overlapping, or not 20-60 s")
        return out
    return validate


def suggest(transcript: dict) -> dict:
    """-> {method: llm|llm+heuristic|heuristic, clips:[{start,end,duration,title,reason,text}], note?, llm_error?}"""
    ws = flat_words(transcript)
    result: dict = {"clips": []}
    if not ws or ws[-1].end - ws[0].start < MIN_LEN:
        result.update(method="heuristic", note=f"Not enough speech for a {MIN_LEN:.0f} s clip")
        return result

    seg_first, seg_last = {}, {}
    for i, w in enumerate(ws):
        seg_first.setdefault(w.seg, i)
        seg_last[w.seg] = i
    units = _blocks(transcript)
    picks: list[tuple[tuple[int, int], str, str]] = []
    try:
        picks = llm.chat_json(SYSTEM, _user_prompt(units), _llm_validator(ws, units, seg_first, seg_last))
        method = "llm"
    except llm.LLMError as e:
        result["llm_error"] = str(e)
        method = "heuristic"

    chosen = [p[0] for p in picks]
    clips = [(f, t, r) for f, t, r in picks]
    if len(chosen) < WANT:
        extra = heuristic(ws, WANT, chosen)
        if extra and method == "llm":
            method = "llm+heuristic"
        clips += [(f, "", "Dense, uninterrupted speech with a clear opening") for f in extra]
    clips.sort(key=lambda c: c[0][0])
    result["method"] = method
    result["clips"] = [_clip(ws, a, b, t, r) for (a, b), t, r in clips]
    if len(result["clips"]) < WANT:
        result["note"] = f"Only {len(result['clips'])} non-overlapping 20-60 s clip(s) fit this video"
    return result
