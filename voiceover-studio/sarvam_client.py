"""Thin Sarvam client: script -> tagged beats (Sarvam 105B) -> speech (Bulbul).

Everything the beta model needs is read from the environment, because the
values that came with your beta access email are the source of truth:

    SARVAM_API_KEY        your Indus API key
    SARVAM_TTS_MODEL      e.g. latest-tts-model   (the beta model)
    SARVAM_LLM_MODEL      default sarvam-105b
    SARVAM_TTS_MAX_CHARS  default 500
    SARVAM_TAGS           comma separated tag tokens, e.g. "[LAUGH],[SIGH]"
    SARVAM_SPEAKER        default voice; empty means "let the API pick"
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from pathlib import Path

import httpx

BASE_URL = os.getenv("SARVAM_BASE_URL", "https://api.sarvam.ai")
LLM_MODEL = os.getenv("SARVAM_LLM_MODEL", "sarvam-105b")
TTS_MODEL = os.getenv("SARVAM_TTS_MODEL", "latest-tts-model")
MAX_CHARS = int(os.getenv("SARVAM_TTS_MAX_CHARS", "500"))
TAGS = [t.strip() for t in os.getenv("SARVAM_TAGS", "[LAUGH],[SIGH],[WHISPER],[HAPPY],[SAD]").split(",") if t.strip()]

CACHE_DIR = Path(os.getenv("SARVAM_CACHE_DIR", "media"))


class SarvamError(RuntimeError):
    """A call to Sarvam failed. The message carries the status and body."""


def api_key() -> str:
    key = os.getenv("SARVAM_API_KEY", "").strip()
    if not key:
        raise SarvamError("SARVAM_API_KEY is not set. Put it in .env (never in the repo).")
    return key


def _headers() -> dict[str, str]:
    return {"api-subscription-key": api_key(), "Content-Type": "application/json"}


def _raise_for(resp: httpx.Response) -> None:
    if resp.status_code >= 400:
        raise SarvamError(f"Sarvam returned HTTP {resp.status_code}: {resp.text[:400]}")


# --------------------------------------------------------------------------
# 1. Script -> beats (Sarvam 105B)
# --------------------------------------------------------------------------

def _split_long(text: str, limit: int) -> list[str]:
    """Split one beat that is over the character limit, at sentence then word level."""
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    parts: list[str] = []
    for sentence in re.split(r"(?<=[.!?।])\s+", text):
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(sentence) <= limit:
            parts.append(sentence)
            continue
        words, line = sentence.split(), ""
        for w in words:
            candidate = f"{line} {w}".strip()
            if len(candidate) > limit and line:
                parts.append(line)
                line = w
            else:
                line = candidate
        if line:
            parts.append(line)
    return parts


def _extract_json_array(content: str) -> list[dict]:
    start, end = content.find("["), content.rfind("]")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("no JSON array in the model reply")
    data = json.loads(content[start : end + 1])
    if not isinstance(data, list):
        raise ValueError("model reply is not a list")
    return data


def plan_beats(script: str, language_code: str) -> list[dict]:
    """Ask Sarvam 105B for a list of beats, each tagged and under the limit.

    Returns [{"text": "..."}]. If the model reply cannot be parsed we fall back
    to plain sentence splitting, so the app still works.
    """
    script = script.strip()
    if not script:
        return []

    system = (
        "You prepare a voiceover script for an expressive Indian-language TTS model. "
        "Split the user's script into beats of at most {limit} characters each. "
        "Each beat must be one short sentence or clause, in the same language and script as the input. "
        "You may place one of these tags at the start of a beat where it fits: {tags}. "
        "Never invent a tag, never put a tag in the middle of a word, never change the meaning. "
        "Keep every word the user wrote. "
        'Reply with JSON only, no prose: [{{"text": "..."}}, {{"text": "..."}}]'
    ).format(limit=MAX_CHARS, tags=" ".join(TAGS))

    resp = httpx.post(
        f"{BASE_URL}/v2/chat/completions",
        headers=_headers(),
        json={
            "model": LLM_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": f"language_code: {language_code}\n\n{script}"},
            ],
            "temperature": 0.3,
        },
        timeout=180,
    )
    _raise_for(resp)
    content = resp.json()["choices"][0]["message"]["content"]

    try:
        raw = _extract_json_array(content)
        beats = [str(b.get("text", "")).strip() for b in raw if isinstance(b, dict)]
        beats = [b for b in beats if b]
        if not beats:
            raise ValueError("empty beats")
    except (ValueError, KeyError, json.JSONDecodeError):
        beats = [script]

    out: list[str] = []
    for beat in beats:
        out.extend(_split_long(beat, MAX_CHARS))
    return [{"text": t} for t in out]


# --------------------------------------------------------------------------
# 2. Beat -> speech (Bulbul)
# --------------------------------------------------------------------------

def cache_key(text: str, language_code: str, speaker: str) -> str:
    raw = "|".join([TTS_MODEL, language_code, speaker, text])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def synthesize(text: str, language_code: str, speaker: str = "") -> tuple[Path, bool]:
    """Render one beat. Returns (wav path, from_cache).

    The audio is cached by text+language+speaker, so replaying a beat costs 0 credits.
    """
    if len(text) > MAX_CHARS:
        raise SarvamError(
            f"Beat is {len(text)} characters, over the {MAX_CHARS}-character limit for {TTS_MODEL}. Split it first."
        )

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / f"{cache_key(text, language_code, speaker)}.wav"
    if path.exists() and path.stat().st_size > 0:
        return path, True

    payload = {
        "text": text,
        "language_code": language_code,
        "model": TTS_MODEL,
    }
    if speaker:
        payload["speaker"] = speaker

    resp = httpx.post(f"{BASE_URL}/text-to-speech", headers=_headers(), json=payload, timeout=180)
    _raise_for(resp)

    audios = resp.json().get("audios") or []
    if not audios:
        raise SarvamError(f"Response had no audio: {resp.text[:300]}")
    path.write_bytes(base64.b64decode(audios[0]))
    return path, False


def health() -> dict:
    return {
        "tts_model": TTS_MODEL,
        "llm_model": LLM_MODEL,
        "max_chars": MAX_CHARS,
        "tags": TAGS,
        "has_key": bool(os.getenv("SARVAM_API_KEY", "").strip()),
        "default_speaker": os.getenv("SARVAM_SPEAKER", ""),
    }
