"""Devanagari -> Roman Hinglish, one output word per input word (timestamps stay valid).

Local LLM first (natural spellings like "nahi", "mein"), rule-based fallback (no library).
"""
import re

from . import llm

DEVA = re.compile(r"[ऀ-ॿ]")
LLM_BATCH = 150  # words per request; small enough for reliable 1:1 output

# ---------------------------------------------------------------- rule-based

COMMON = {  # very frequent words where rules give unnatural Hinglish spellings
    "है": "hai", "हैं": "hain", "में": "mein", "मैं": "main", "नहीं": "nahi", "क्या": "kya", "और": "aur",
    "यह": "yeh", "वह": "woh", "ये": "ye", "वो": "wo", "के": "ke", "की": "ki", "का": "ka", "को": "ko",
    "से": "se", "पर": "par", "भी": "bhi", "तो": "toh", "हम": "hum", "तुम": "tum", "आप": "aap", "कि": "ki",
    "एक": "ek", "हो": "ho", "था": "tha", "थी": "thi", "थे": "the", "क्यों": "kyun", "कैसे": "kaise",
    "दोस्तों": "doston", "लिए": "liye", "किया": "kiya", "गया": "gaya", "रहा": "raha", "रही": "rahi",
    "रहे": "rahe", "कर": "kar", "करना": "karna", "अब": "ab", "जब": "jab", "सब": "sab", "कुछ": "kuch",
    "बहुत": "bahut", "अपने": "apne", "अपना": "apna", "इस": "is", "उस": "us", "इसके": "iske", "उसके": "uske",
}
INDEP = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e", "ऐ": "ai",
         "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e"}
MATRA = {"ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o",
         "ौ": "au", "ॉ": "o", "ॅ": "e"}
CONS = {"क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh",
        "ञ": "n", "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d",
        "ध": "dh", "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r",
        "ल": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h", "ळ": "l"}
NUKTA = {"क": "q", "ख": "kh", "ग": "gh", "ज": "z", "फ": "f", "ड": "r", "ढ": "rh"}
PRECOMPOSED = {"क़": "क़", "ख़": "ख़", "ग़": "ग़", "ज़": "ज़", "ड़": "ड़",
               "ढ़": "ढ़", "फ़": "फ़"}
VIRAMA, NUKTA_SIGN, ANUSVARA, CHANDRA, VISARGA = "्", "़", "ं", "ँ", "ः"
DIGITS = {chr(0x0966 + i): str(i) for i in range(10)}
PUNCT = {"।": ".", "॥": "."}
LABIAL = ("p", "b", "m")


def _syllables(word: str) -> list[dict]:
    """Split into aksharas: {cons, vowel (roman or None=inherent), nasal, virama, raw}."""
    for k, v in PRECOMPOSED.items():
        word = word.replace(k, v)
    out: list[dict] = []
    i = 0
    while i < len(word):
        ch = word[i]
        if ch in CONS:
            cons = CONS[ch]
            if i + 1 < len(word) and word[i + 1] == NUKTA_SIGN:
                cons = NUKTA.get(ch, cons)
                i += 1
            out.append({"cons": cons, "vowel": None, "nasal": "", "virama": False, "raw": False})
        elif ch in INDEP:
            out.append({"cons": "", "vowel": INDEP[ch], "nasal": "", "virama": False, "raw": False})
        elif ch in MATRA and out and out[-1]["cons"] and out[-1]["vowel"] is None and not out[-1]["virama"]:
            out[-1]["vowel"] = MATRA[ch]
        elif ch == VIRAMA and out and out[-1]["cons"]:
            out[-1]["virama"] = True
        elif ch in (ANUSVARA, CHANDRA) and out:
            out[-1]["nasal"] = "n"
        elif ch == VISARGA:
            out.append({"cons": "h", "vowel": "", "nasal": "", "virama": True, "raw": False})
        elif ch == NUKTA_SIGN:
            pass
        else:
            out.append({"cons": DIGITS.get(ch, PUNCT.get(ch, ch)), "vowel": "", "nasal": "", "virama": True,
                        "raw": True})
        i += 1
    return out


def _is_v(s: dict) -> bool:
    """Akshara ends in a pronounced vowel (explicit or inherent schwa that is kept)."""
    return not s["virama"] and not s["raw"]


def rule_roman(word: str) -> str:
    """Rule-based Hinglish romanisation with Hindi schwa deletion."""
    if not DEVA.search(word):
        return word
    core = word.strip(".,!?;:\"'()।॥-")
    if core in COMMON:  # keep surrounding punctuation (danda -> full stop)
        return "".join(PUNCT.get(ch, ch) for ch in word.replace(core, COMMON[core]))
    syl = _syllables(word)
    letters = [i for i, s in enumerate(syl) if not s["raw"]]
    # schwa deletion: word-final inherent 'a' (unless the word is a single consonant) ...
    drop = set()
    if len(letters) > 1:
        last = letters[-1]
        if syl[last]["cons"] and syl[last]["vowel"] is None and not syl[last]["virama"]:
            drop.add(last)
    # ... and medial V C[a] C V, applied right to left (समझना -> samajhna, बदलने -> badalne)
    for k in range(len(letters) - 2, 0, -1):
        i, p, nx = letters[k], letters[k - 1], letters[k + 1]
        s = syl[i]
        if (s["cons"] and s["vowel"] is None and not s["virama"] and not s["nasal"]
                and _is_v(syl[p]) and syl[nx]["cons"] and not syl[nx]["virama"] and nx not in drop
                and (syl[nx]["vowel"] is not None or nx != letters[-1])):
            drop.add(i)
    out = []
    for idx, s in enumerate(syl):
        if s["raw"]:
            out.append(s["cons"])
            continue
        out.append(s["cons"])
        if not s["virama"]:
            v = s["vowel"]
            if v is None:
                v = "" if idx in drop else "a"
            if idx == letters[-1] and v in ("aa", "ee"):  # Hinglish writes final aa/ee as a/i: "tha", "thi"
                v = v[0] if v == "aa" else "i"
            out.append(v)
        if s["nasal"]:
            nxt = syl[idx + 1]["cons"] if idx + 1 < len(syl) else ""
            out.append("m" if nxt.startswith(LABIAL) and s["vowel"] is None else "n")
    return "".join(out)


# ---------------------------------------------------------------- LLM

SYSTEM = (
    "You transliterate Hindi words written in Devanagari into Roman Hinglish exactly as Indian YouTubers "
    "type them (e.g. नहीं -> nahi, में -> mein, दोस्तों -> doston, ज़िंदगी -> zindagi). Do not translate. "
    "Keep punctuation attached to its word. Words already in Latin script stay unchanged. Reply with JSON only."
)


def _validator(n: int):
    def validate(obj) -> list[str]:
        out = obj["roman"]
        if not isinstance(out, list) or len(out) != n:
            raise ValueError(f"'roman' must be a list of exactly {n} strings, got {len(out) if isinstance(out, list) else type(out).__name__}")
        clean = [str(x).strip() for x in out]
        bad = [i for i, x in enumerate(clean) if not x or " " in x or DEVA.search(x)]
        if bad:
            raise ValueError(f"items {bad[:5]} are empty, contain spaces or still contain Devanagari")
        return clean
    return validate


def _llm_batch(words: list[str]) -> list[str]:
    import json
    user = (f"Transliterate each of these {len(words)} words, one output per input, same order:\n"
            f"{json.dumps(words, ensure_ascii=False)}\n"
            f'Return exactly: {{"roman": [ ...{len(words)} strings... ]}}')
    return llm.chat_json(SYSTEM, user, _validator(len(words)), temperature=0.0)


def _skeleton(roman: str) -> str:
    """Consonant skeleton for comparing spellings: 'karne' -> 'krn', 'tarike' == 'tareeke' -> 'trk'."""
    s = re.sub(r"[^a-z]", "", roman.lower())
    s = s.translate(str.maketrans("wfzqx", "vpjkk"))
    s = re.sub(r"[aeiouyh]", "", s)
    return re.sub(r"(.)\1+", r"\1", s)


def _checked(deva: str, llm_word: str) -> tuple[str, bool]:
    """Keep the LLM's spelling unless it dropped/added consonants (7B models do, e.g. करने -> 'kne').
    Returns (word, overridden)."""
    rule = rule_roman(deva)
    core = deva.strip(".,!?;:\"'()।॥-")
    if core in COMMON or _skeleton(llm_word) != _skeleton(rule):
        return rule, rule != llm_word
    return llm_word, False


def to_roman(words: list[str], use_llm: bool = True) -> tuple[list[str], str]:
    """-> (roman words, method). Same length as input, always. method: none|llm|rules|llm+rules"""
    idx = [i for i, w in enumerate(words) if DEVA.search(w)]
    if not idx:
        return list(words), "none"
    out = list(words)
    used = set()
    for b in range(0, len(idx), LLM_BATCH):
        batch = idx[b:b + LLM_BATCH]
        conv = None
        if use_llm:
            try:
                conv = _llm_batch([words[i] for i in batch])
                used.add("llm")
                checked = [_checked(words[i], c) for i, c in zip(batch, conv)]
                conv = [c for c, _ in checked]
                if any(o for _, o in checked):
                    used.add("rules")
            except llm.LLMError:
                use_llm = False  # LLM down/broken: don't wait on it for every batch
        if conv is None:
            conv = [rule_roman(words[i]) for i in batch]
            used.add("rules")
        for i, r in zip(batch, conv):
            out[i] = r
    assert len(out) == len(words)
    return out, "+".join(m for m in ("llm", "rules") if m in used)
