"""Local LLM via the Ollama HTTP API. Text only - never audio or video.

chat_json(): JSON output mode, validate, retry once, then raise LLMError so callers can fall back.
"""
import json
import logging
from typing import Any, Callable

import httpx

from .config import get_settings

log = logging.getLogger("llm")


class LLMError(Exception):
    """The LLM was unreachable or returned invalid JSON twice."""


def _post(payload: dict, timeout: float) -> dict:
    """Single HTTP call (monkeypatched in tests)."""
    s = get_settings()
    r = httpx.post(f"{s.ollama_url}/api/chat", json=payload, timeout=timeout)
    r.raise_for_status()
    return r.json()


def fit_ctx(*texts: str, reply_tokens: int = 1500, max_ctx: int = 16384) -> int:
    """Smallest context (multiple of 2048) that fits the prompt: a 16k context next to Whisper does not
    fit in 6 GB VRAM and Ollama silently spills to CPU (measured 21 s -> 81 s)."""
    est = sum(len(t) for t in texts) // 2 + reply_tokens  # ~2 chars/token is pessimistic for Devanagari
    return min(max_ctx, max(2048, -(-est // 2048) * 2048))


def chat_json(system: str, user: str, validate: Callable[[Any], Any], *, num_ctx: int | None = None,
              temperature: float = 0.3, timeout: float = 180.0, schema: dict | None = None,
              examples: list[tuple[str, str]] | None = None) -> Any:
    """Ask for JSON; `validate(obj)` returns the cleaned value or raises ValueError.

    `schema` (a JSON schema) uses Ollama structured outputs: generation is constrained to that shape, so
    a small model can't drop required keys. Without it, plain JSON mode.
    Two attempts in total; the second tells the model what was wrong with the first.
    """
    s = get_settings()
    fixed_ctx = num_ctx
    messages = [{"role": "system", "content": system}]
    for ex_user, ex_reply in examples or []:  # few-shot: demonstrated (user, assistant) turns
        messages += [{"role": "user", "content": ex_user}, {"role": "assistant", "content": ex_reply}]
    messages.append({"role": "user", "content": user})
    last_err = "no attempt"
    for attempt in (1, 2):
        payload = {
            "model": s.ollama_model, "messages": messages, "stream": False, "format": schema or "json",
            "keep_alive": s.ollama_keep_alive,  # short: frees VRAM for Whisper soon after
            "options": {"temperature": temperature,  # recomputed: the retry carries the bad reply too
                        "num_ctx": fixed_ctx or fit_ctx(*(m["content"] for m in messages))},
        }
        try:
            data = _post(payload, timeout)
        except httpx.HTTPStatusError as e:  # Ollama is up but this generation failed: counts as an attempt
            last_err = f"Ollama HTTP {e.response.status_code}"
            log.warning("LLM attempt %d failed: %s", attempt, last_err)
            continue
        except (httpx.HTTPError, ValueError) as e:  # unreachable / timeout: retrying won't help
            raise LLMError(f"Ollama request failed: {e.__class__.__name__}") from e
        content = (data.get("message") or {}).get("content", "")
        try:
            return validate(json.loads(content))
        except (ValueError, TypeError, KeyError) as e:  # JSONDecodeError is a ValueError
            last_err = f"{e.__class__.__name__}: {e}"[:300]
            log.warning("LLM attempt %d invalid: %s", attempt, last_err)
            messages += [{"role": "assistant", "content": content[:4000]},
                         {"role": "user", "content": f"That was invalid ({last_err}). Reply again with ONLY the "
                                                     "corrected JSON object in the exact requested format."}]
    raise LLMError(f"LLM returned invalid JSON twice ({last_err})")
