"""Thin Sarvam client: script -> tagged beats (Sarvam 105B) -> speech (Bulbul).

Everything the beta model needs is read from the environment, because the
values that came with your beta access email are the source of truth:

    SARVAM_API_KEY        your Indus API key
    SARVAM_TTS_MODEL      the model id from your access email
    SARVAM_LLM_MODEL      default sarvam-105b
    SARVAM_TTS_MAX_CHARS  default 500
    SARVAM_TAGS           comma separated tag tokens, e.g. "[LAUGH],[SIGH]"
    SARVAM_SPEAKER        default voice; empty means "let the API pick"
"""

from __future__ import annotations

from collections import Counter
import base64
import binascii
import hashlib
import io
import json
import math
import os
import re
import tempfile
import threading
import time
import unicodedata
import zipfile
from pathlib import Path

import httpx


def load_dotenv(path: Path | None = None) -> None:
    """Read .env next to this file into os.environ (no extra dependency).

    Called on import so every entry point — the app and atlas.py — gets the key.
    """
    env = path or (Path(__file__).resolve().parent / ".env")
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv()

BASE_URL = os.getenv("SARVAM_BASE_URL", "https://api.sarvam.ai")
LLM_MODEL = os.getenv("SARVAM_LLM_MODEL", "").strip() or "sarvam-105b"
OPEN_MODEL = os.getenv("SARVAM_OPEN_MODEL", "").strip() or "glm5.3"
TTS_MODEL = os.getenv("SARVAM_TTS_MODEL", "").strip() or "latest-tts-model"
STT_MODEL = os.getenv("SARVAM_STT_MODEL", "").strip() or "saaras:v4"
TRANSLATE_MODEL = "sarvam-translate:v1"
DOC_MODEL = "sarvam-vision-v1"
PRISM_MODEL = "sarvam-prism"
MAX_CHARS = int(os.getenv("SARVAM_TTS_MAX_CHARS", "500"))
TAGS = [t.strip() for t in os.getenv("SARVAM_TAGS", "").split(",") if t.strip()]
SUPPORTED_LANGUAGES = (
    "as-IN", "bn-IN", "brx-IN", "doi-IN", "gu-IN", "hi-IN", "kn-IN",
    "ks-IN", "kok-IN", "mai-IN", "ml-IN", "mni-IN", "mr-IN", "ne-IN",
    "od-IN", "pa-IN", "sa-IN", "sat-IN", "sd-IN", "ta-IN", "te-IN",
    "ur-IN", "en-IN",
)
VOICE_LANGUAGES = frozenset({
    "bn-IN", "gu-IN", "hi-IN", "kn-IN", "ml-IN", "mr-IN",
    "od-IN", "pa-IN", "ta-IN", "te-IN", "en-IN",
})

CACHE_DIR = Path(os.getenv("SARVAM_CACHE_DIR") or Path(__file__).resolve().parent / "media")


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
    if resp.status_code < 200 or resp.status_code >= 300:
        raise SarvamError(f"Sarvam returned HTTP {resp.status_code}: {resp.text[:400]}")


# --------------------------------------------------------------------------
# 1. Script -> beats (Sarvam 105B)
# --------------------------------------------------------------------------

def _split_long(text: str, limit: int) -> list[str]:
    """Split one beat that is over the character limit, at sentence then word level."""
    text = text.strip()
    if not text:
        return []
    if limit <= 0:
        raise ValueError("limit must be positive")
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    for sentence in re.split(r"(?<=[.!?।॥۔؟])\s+", text):
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(sentence) <= limit:
            parts.append(sentence)
            continue
        words, line = sentence.split(), ""
        for w in words:
            if len(w) > limit:
                if line:
                    parts.append(line)
                    line = ""
                for i in range(0, len(w), limit):
                    parts.append(w[i : i + limit])
                continue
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
    if not isinstance(content, str):
        raise ValueError("no JSON array in the model reply")
    decoder = json.JSONDecoder()
    first_list: list | None = None
    idx = content.find("[")
    while idx != -1:
        try:
            data, _ = decoder.raw_decode(content, idx)
        except json.JSONDecodeError:
            idx = content.find("[", idx + 1)
            continue
        if isinstance(data, list):
            if any(isinstance(item, dict) and isinstance(item.get("text"), str) for item in data):
                return data
            if first_list is None:
                first_list = data
        idx = content.find("[", idx + 1)
    if first_list is not None:
        return first_list
    raise ValueError("no JSON array in the model reply")


def plan_beats(script: str, language_code: str, model: str | None = None) -> list[dict]:
    """Ask a Sarvam-hosted chat model for a list of beats, each tagged and under the limit.

    `model` lets you switch between Sarvam 105B (default) and an open-weight model
    from Token Factory. Returns [{"text": "..."}]. If the model reply cannot be
    parsed we fall back to plain sentence splitting, so the app still works.
    """
    script = script.strip()
    if not script:
        return []

    tag_instruction = (
        f"You may place one of these tags at the start of a beat where it fits: {' '.join(TAGS)}. "
        if TAGS
        else ""
    )
    system = (
        "You prepare a voiceover script for an expressive Indian-language TTS model. "
        f"Split the user's script into beats of at most {MAX_CHARS} characters each. "
        f"The text is in language {language_code}; keep every beat in that language and script. "
        "Each beat must be one short sentence or clause, in the same language and script as the input. "
        f"{tag_instruction}"
        "Never invent a tag, never put a tag in the middle of a word, never change the meaning. "
        "Keep every word the user wrote. "
        'Reply with JSON only, no prose: [{"text": "..."}, {"text": "..."}]'
    )

    chosen_model = model or LLM_MODEL
    api_version = "v2" if (model is not None and model == OPEN_MODEL) or not chosen_model.startswith("sarvam-") else "v1"
    try:
        resp = httpx.post(
            f"{BASE_URL}/{api_version}/chat/completions",
            headers=_headers(),
            json={
                "model": chosen_model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": script},
                ],
                "temperature": 0.3,
            },
            timeout=180,
        )
    except httpx.HTTPError as e:
        raise SarvamError(f"Sarvam chat request failed: {e}") from e
    _raise_for(resp)

    try:
        payload = resp.json()
    except ValueError as e:
        raise SarvamError(f"Sarvam returned non-JSON response: {resp.text[:300]}") from e

    content = ""
    if isinstance(payload, dict):
        choices = payload.get("choices") or []
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            msg = choices[0].get("message")
            if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                content = msg["content"]

    try:
        raw = _extract_json_array(content)
        beats = [
            b["text"].strip()
            for b in raw
            if isinstance(b, dict) and isinstance(b.get("text"), str)
        ]
        beats = [b for b in beats if b]
        if not beats:
            raise ValueError("empty beats")
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        beats = [script]

    out: list[str] = []
    for beat in beats:
        out.extend(_split_long(beat, MAX_CHARS))
    return [{"text": t} for t in out]


# --------------------------------------------------------------------------
# 2. Beat -> speech (Bulbul)
# --------------------------------------------------------------------------

_CACHE_LOCKS: dict[Path, threading.Lock] = {}
_CACHE_LOCKS_GUARD = threading.Lock()


def _cache_lock_for(path: Path) -> threading.Lock:
    resolved = path.resolve()
    with _CACHE_LOCKS_GUARD:
        lock = _CACHE_LOCKS.get(resolved)
        if lock is None:
            lock = threading.Lock()
            _CACHE_LOCKS[resolved] = lock
        return lock


def _is_valid_audio_bytes(data: bytes) -> bool:
    return bool(data) and (
        data.startswith((b"RIFF", b"OggS", b"fLaC", b"ID3"))
        or (len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)
    )


def cache_key(text: str, language_code: str, speaker: str) -> str:
    raw = json.dumps(
        [TTS_MODEL, language_code, speaker.strip(), text],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def synthesize(
    text: str,
    language_code: str,
    speaker: str = "",
    *,
    cache_dir: Path | None = None,
) -> tuple[Path, bool]:
    """Render one beat. Returns (wav path, from_cache).

    The audio is cached by text+language+speaker, so replaying a beat costs 0 credits.
    """
    if not text.strip():
        raise SarvamError("Beat text must not be empty.")
    if len(text) > MAX_CHARS:
        raise SarvamError(
            f"Beat is {len(text)} characters, over the {MAX_CHARS}-character limit for {TTS_MODEL}. Split it first."
        )

    if not TTS_MODEL:
        raise SarvamError("SARVAM_TTS_MODEL is not set. Put it in .env.")

    clean_speaker = speaker.strip()
    destination = cache_dir or CACHE_DIR
    destination.mkdir(parents=True, exist_ok=True)
    path = destination / f"{cache_key(text, language_code, clean_speaker)}.wav"

    with _cache_lock_for(path):
        if path.exists() and path.stat().st_size > 0:
            try:
                if _is_valid_audio_bytes(path.read_bytes()):
                    return path, True
            except OSError:
                pass

        payload = {
            "text": text,
            "language_code": language_code,
            "model": TTS_MODEL,
        }
        if clean_speaker:
            payload["speaker"] = clean_speaker

        try:
            resp = httpx.post(f"{BASE_URL}/text-to-speech", headers=_headers(), json=payload, timeout=180)
        except httpx.HTTPError as e:
            raise SarvamError(f"Sarvam TTS request failed: {e}") from e
        _raise_for(resp)

        try:
            data = resp.json()
        except ValueError as e:
            raise SarvamError(f"Sarvam returned non-JSON TTS response: {resp.text[:300]}") from e

        if not isinstance(data, dict):
            raise SarvamError(f"Unexpected TTS response shape: {resp.text[:300]}")

        audios = data.get("audios")
        if not isinstance(audios, list) or not audios or not isinstance(audios[0], str):
            raise SarvamError(f"Response had no audio: {resp.text[:300]}")

        b64_audio = re.sub(r"\s+", "", audios[0])
        if not b64_audio:
            raise SarvamError("Response audio was empty.")
        try:
            audio_bytes = base64.b64decode(b64_audio, validate=True)
        except (binascii.Error, ValueError) as e:
            raise SarvamError(f"Response audio had invalid base64: {e}") from e
        if not audio_bytes:
            raise SarvamError("Response audio decoded to empty bytes.")

        fd, tmp_name = tempfile.mkstemp(dir=destination, prefix=".tts-", suffix=".tmp")
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as tmp_file:
                tmp_file.write(audio_bytes)
            os.replace(tmp_path, path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        return path, False


def health() -> dict:
    return {
        "tts_model": TTS_MODEL,
        "stt_model": STT_MODEL,
        "translate_model": TRANSLATE_MODEL,
        "llm_model": LLM_MODEL,
        "open_model": OPEN_MODEL,
        "doc_model": DOC_MODEL,
        "prism_model": PRISM_MODEL,
        "max_chars": MAX_CHARS,
        "tags": TAGS,
        "has_key": bool(os.getenv("SARVAM_API_KEY", "").strip()),
        "default_speaker": os.getenv("SARVAM_SPEAKER", ""),
    }


# --------------------------------------------------------------------------
# 3. Translate the script (Sarvam Translate)
# --------------------------------------------------------------------------

def translate_text(text: str, target_language_code: str, source_language_code: str = "en-IN") -> str:
    """Translate a script so the same voiceover can be made in another language."""
    if source_language_code not in SUPPORTED_LANGUAGES or target_language_code not in SUPPORTED_LANGUAGES:
        raise ValueError("Choose a supported source and target language.")
    if source_language_code == target_language_code:
        raise ValueError("Choose a different source and target language.")
    if not text or not text.strip():
        raise ValueError("Translation text must not be empty.")
    if len(text) > 2000:
        raise ValueError("Translation text must be 2000 characters or fewer.")
    try:
        resp = httpx.post(
            f"{BASE_URL}/translate",
            headers=_headers(),
            json={
                "input": text,
                "source_language_code": source_language_code,
                "target_language_code": target_language_code,
                "model": TRANSLATE_MODEL,
                "mode": "formal",
            },
            timeout=120,
        )
    except httpx.HTTPError as e:
        raise SarvamError(f"Sarvam Translate request failed: {e}") from e
    _raise_for(resp)
    try:
        payload = resp.json()
    except ValueError as e:
        raise SarvamError(f"Sarvam returned non-JSON translate response: {resp.text[:300]}") from e
    if not isinstance(payload, dict):
        raise SarvamError(f"Unexpected translate response shape: {resp.text[:300]}")
    translated = payload.get("translated_text")
    if not isinstance(translated, str) or not translated.strip():
        raise SarvamError(f"Response had no translated_text: {resp.text[:300]}")
    return translated


# --------------------------------------------------------------------------
# 4. Round-trip check: speak it back with Saaras and see what words survived
# --------------------------------------------------------------------------

_TAG_RE = re.compile(r"\[[A-Za-z0-9_ :.-]+\]|<[^>]+>")


def _tokenize_words(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFC", _TAG_RE.sub(" ", text))
    tokens: list[str] = []
    current: list[str] = []
    for ch in normalized:
        if ch in ("\u200c", "\u200d"):
            continue
        cat = unicodedata.category(ch)
        if cat[0] in ("L", "M", "N") or ch == "_":
            current.append(ch)
        elif current:
            tokens.append("".join(current).lower())
            current.clear()
    if current:
        tokens.append("".join(current).lower())
    return tokens


def words(text: str) -> list[str]:
    """Lowercased words with tag tokens and punctuation removed."""
    return _tokenize_words(text)


def transcribe(audio_path: str | Path, language_code: str) -> str:
    """Speech to text with Saaras (REST, multipart). Clips must be 30 s or less."""
    data = {"model": STT_MODEL, "mode": "transcribe"}
    if language_code and language_code != "auto":
        data["language_code"] = language_code
    try:
        with open(audio_path, "rb") as f:
            resp = httpx.post(
                f"{BASE_URL}/speech-to-text",
                headers={"api-subscription-key": api_key()},
                files={"file": (Path(audio_path).name, f, "audio/wav")},
                data=data,
                timeout=180,
            )
    except httpx.HTTPError as e:
        raise SarvamError(f"Sarvam STT request failed: {e}") from e
    _raise_for(resp)
    try:
        payload = resp.json()
    except ValueError as e:
        raise SarvamError(f"Sarvam returned non-JSON STT response: {resp.text[:300]}") from e
    if not isinstance(payload, dict):
        raise SarvamError(f"Unexpected STT response shape: {resp.text[:300]}")
    if "transcript" not in payload:
        raise SarvamError(f"STT response missing transcript field: {resp.text[:300]}")
    transcript = payload["transcript"]
    if transcript is None:
        return ""
    if not isinstance(transcript, str):
        raise SarvamError(f"Unexpected STT transcript type: {resp.text[:300]}")
    return transcript


def missing_words(expected: str, heard: str) -> list[str]:
    """Words in the script that the speech-to-text did not hear (respecting counts)."""
    heard_counts = Counter(words(heard))
    missing: list[str] = []
    for w in words(expected):
        if heard_counts[w] > 0:
            heard_counts[w] -= 1
        else:
            missing.append(w)
    return missing


def _leaked_tag_count(expected: str, heard: str) -> int:
    expected_word_set = set(words(expected))
    tag_words: set[str] = set()
    for raw_tag in _TAG_RE.findall(expected):
        inner = raw_tag.strip("[]<>/")
        for tw in _tokenize_words(inner):
            if tw not in expected_word_set:
                tag_words.add(tw)
    if not tag_words:
        return 0
    return sum(1 for w in words(heard) if w in tag_words)


def match_ratio(expected: str, heard: str) -> float:
    exp = words(expected)
    leaked = _leaked_tag_count(expected, heard)
    if not exp:
        return 0.0 if leaked else 1.0
    penalty = len(missing_words(expected, heard)) + leaked
    return max(0.0, round(1 - penalty / len(exp), 2))


# --------------------------------------------------------------------------
# 5. Sarvam Prism: which tag fits this beat? (decisions API)
# --------------------------------------------------------------------------

def prism_tag(text: str) -> dict:
    """Ask Sarvam Prism to choose a sound tag (or 'none') for one beat."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Beat text must not be empty.")
    if not TAGS:
        raise SarvamError("SARVAM_TAGS is not set. Add comma-separated tags in .env to use Sarvam Prism.")
    criteria = {t: f"the speaker makes the {t} sound while saying the line" for t in TAGS}
    criteria["none"] = "the line needs no sound tag"
    try:
        resp = httpx.post(
            f"{BASE_URL}/v2/systemone",
            headers=_headers(),
            json={
                "model": PRISM_MODEL,
                "state": text,
                "questions": {
                    "tag": {
                        "type": "choice",
                        "instructions": "Which sound tag, if any, fits this line best?",
                        "criteria": criteria,
                    }
                },
            },
            timeout=120,
        )
    except httpx.HTTPError as e:
        raise SarvamError(f"Sarvam Prism request failed: {e}") from e
    _raise_for(resp)
    payload = _parse_json_dict(resp, "Prism")
    answers = payload.get("answers")
    if not isinstance(answers, dict) or not isinstance(answers.get("tag"), dict):
        raise SarvamError(f"Unexpected Prism answers shape: {resp.text[:300]}")
    answer = answers["tag"]
    choice = answer.get("choice")
    allowed_choices = set(TAGS) | {"none"}
    if not isinstance(choice, str) or choice not in allowed_choices:
        raise SarvamError(f"Unexpected Prism tag choice: {resp.text[:300]}")
    if "confidence" in answer:
        confidence = answer["confidence"]
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not math.isfinite(confidence)
            or confidence < 0
            or confidence > 1
        ):
            raise SarvamError(f"Unexpected Prism confidence value: {resp.text[:300]}")
    else:
        confidence = 0.0
    return {"tag": choice, "confidence": float(confidence)}


# --------------------------------------------------------------------------
# 6. Dictate: a voice note becomes the script
# --------------------------------------------------------------------------

def dictate(audio_path: str | Path, language_code: str = "auto") -> dict:
    """Transcribe a clip of 30 s or less with Saaras."""
    transcript = transcribe(audio_path, language_code)
    return {"text": transcript, "transcript": transcript}


# --------------------------------------------------------------------------
# 7. Document AI: a PDF or photo becomes the script
# --------------------------------------------------------------------------

def _document_mime_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".png":
        return "image/png"
    if suffix in (".jpg", ".jpeg"):
        return "image/jpeg"
    return "application/pdf"


def _parse_json_dict(resp: httpx.Response, label: str) -> dict:
    try:
        payload = resp.json()
    except ValueError as e:
        raise SarvamError(f"Sarvam returned non-JSON {label} response: {resp.text[:300]}") from e
    if not isinstance(payload, dict):
        raise SarvamError(f"Unexpected {label} response shape: {resp.text[:300]}")
    return payload


def parse_document(path: str | Path, language: str = "en-IN", poll_seconds: float = 3.0, max_polls: int = 60) -> str:
    """Submit a Parse job, wait for it, and return the Markdown text."""
    doc_path = Path(path)
    try:
        with open(doc_path, "rb") as f:
            resp = httpx.post(
                f"{BASE_URL}/doc-ai/v1/job/parse",
                headers={"api-subscription-key": api_key()},
                files={"file": (doc_path.name, f, _document_mime_type(doc_path))},
                data={"language": language, "output_format": "md", "content_type": "printed"},
                timeout=180,
            )
    except httpx.HTTPError as e:
        raise SarvamError(f"Document AI submit failed: {e}") from e
    _raise_for(resp)
    job_id = _parse_json_dict(resp, "Document AI submit").get("job_id")
    if not isinstance(job_id, str) or not job_id.strip():
        raise SarvamError(f"Document AI response missing job_id: {resp.text[:300]}")
    auth = {"api-subscription-key": api_key()}

    for attempt in range(max_polls):
        try:
            st = httpx.get(f"{BASE_URL}/doc-ai/v1/job/{job_id}/status", headers=auth, timeout=60)
        except httpx.HTTPError as e:
            raise SarvamError(f"Document AI status check failed: {e}") from e
        _raise_for(st)
        status = _parse_json_dict(st, "Document AI status").get("status")
        if status in ("completed", "partially_completed"):
            break
        if status in ("failed", "rejected"):
            raise SarvamError(f"Document AI job {job_id} ended as {status}: {st.text[:300]}")
        if attempt < max_polls - 1:
            time.sleep(poll_seconds)
    else:
        raise SarvamError(f"Document AI job {job_id} did not finish after {max_polls} checks")

    try:
        dl = httpx.get(f"{BASE_URL}/doc-ai/v1/job/{job_id}/download-url", headers=auth, timeout=60)
    except httpx.HTTPError as e:
        raise SarvamError(f"Document AI download-url failed: {e}") from e
    _raise_for(dl)
    body = _parse_json_dict(dl, "Document AI download-url")
    nested = body.get("data") if isinstance(body.get("data"), dict) else {}
    url = body.get("url") or nested.get("url")
    if not isinstance(url, str) or not url.strip().startswith(("http://", "https://")):
        raise SarvamError(f"No valid download url in the response: {dl.text[:200]}")

    try:
        z = httpx.get(url.strip(), follow_redirects=True, timeout=180)
    except httpx.HTTPError as e:
        raise SarvamError(f"Document AI archive download failed: {e}") from e
    if z.status_code < 200 or z.status_code >= 300:
        raise SarvamError(f"Document AI download failed with HTTP {z.status_code}")

    try:
        with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
            entries = zf.namelist()
            md_names = [n for n in entries if n.lower().endswith((".md", ".markdown"))]
            selected = md_names or [n for n in entries if n.lower().endswith(".txt")]
            if not selected:
                raise SarvamError(f"No markdown file in the parse output: {entries[:10]}")
            parts = [
                zf.read(name).decode("utf-8", errors="replace").strip()
                for name in selected
            ]
    except (zipfile.BadZipFile, RuntimeError, KeyError, OSError) as e:
        raise SarvamError(f"Document AI archive could not be read: {e}") from e

    text = "\n\n".join(p for p in parts if p)
    if not text:
        raise SarvamError("Document AI returned no readable text.")
    return text
