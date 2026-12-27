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

import base64
import hashlib
import io
import json
import os
import re
import time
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
LLM_MODEL = os.getenv("SARVAM_LLM_MODEL", "sarvam-105b")
OPEN_MODEL = os.getenv("SARVAM_OPEN_MODEL", "glm5.3")
TTS_MODEL = os.getenv("SARVAM_TTS_MODEL", "")
STT_MODEL = os.getenv("SARVAM_STT_MODEL", "saaras:v4")
TRANSLATE_MODEL = "sarvam-translate:v1"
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


def plan_beats(script: str, language_code: str, model: str | None = None) -> list[dict]:
    """Ask a Sarvam-hosted chat model for a list of beats, each tagged and under the limit.

    `model` lets you switch between Sarvam 105B (default) and an open-weight model
    from Token Factory. Returns [{"text": "..."}]. If the model reply cannot be
    parsed we fall back to plain sentence splitting, so the app still works.
    """
    script = script.strip()
    if not script:
        return []

    system = (
        "You prepare a voiceover script for an expressive Indian-language TTS model. "
        "Split the user's script into beats of at most {limit} characters each. "
        "The text is in language {lang}; keep every beat in that language and script. "

        "Each beat must be one short sentence or clause, in the same language and script as the input. "
        "You may place one of these tags at the start of a beat where it fits: {tags}. "
        "Never invent a tag, never put a tag in the middle of a word, never change the meaning. "
        
        "Keep every word the user wrote. "
        'Reply with JSON only, no prose: [{{"text": "..."}}, {{"text": "..."}}]'
       ).format(limit=MAX_CHARS, tags=" ".join(TAGS), lang=language_code)


    resp = httpx.post(
        f"{BASE_URL}/{'v1' if (model or LLM_MODEL).startswith('sarvam-') else 'v2'}/chat/completions",
        headers=_headers(),
        json={
            "model": model or LLM_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": script},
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
    if len(text) > MAX_CHARS:
        raise SarvamError(
            f"Beat is {len(text)} characters, over the {MAX_CHARS}-character limit for {TTS_MODEL}. Split it first."
        )

    if not TTS_MODEL:
        raise SarvamError("SARVAM_TTS_MODEL is not set. Put it in .env.")

    destination = cache_dir or CACHE_DIR
    destination.mkdir(parents=True, exist_ok=True)
    path = destination / f"{cache_key(text, language_code, speaker)}.wav"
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
        "stt_model": STT_MODEL,
        "translate_model": TRANSLATE_MODEL,
        "llm_model": LLM_MODEL,
        "open_model": OPEN_MODEL,
        "max_chars": MAX_CHARS,
        "tags": TAGS,
        "has_key": bool(os.getenv("SARVAM_API_KEY", "").strip()),
        "default_speaker": os.getenv("SARVAM_SPEAKER", ""),
    }


# --------------------------------------------------------------------------
# 3. Translate the script (Mayura)
# --------------------------------------------------------------------------

def translate_text(text: str, target_language_code: str, source_language_code: str = "en-IN") -> str:
    """Translate a script so the same voiceover can be made in another language."""
    if source_language_code not in SUPPORTED_LANGUAGES or target_language_code not in SUPPORTED_LANGUAGES:
        raise ValueError("Choose a supported source and target language.")
    if len(text) > 2000:
        raise ValueError("Translation text must be 2000 characters or fewer.")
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
    _raise_for(resp)
    return resp.json()["translated_text"]


# --------------------------------------------------------------------------
# 4. Round-trip check: speak it back with Saaras and see what words survived
# --------------------------------------------------------------------------

_TAG_RE = re.compile(r"\[[A-Za-z ]+\]|</?[A-Za-z]+>")
_WORD_RE = re.compile(r"[\w\u0900-\u0DFF]+", re.UNICODE)


def words(text: str) -> list[str]:
    """Lowercased words with tag tokens and punctuation removed."""
    return [w.lower() for w in _WORD_RE.findall(_TAG_RE.sub(" ", text))]


def transcribe(audio_path: str | Path, language_code: str) -> str:
    """Speech to text with Saaras (REST, multipart). Clips must be 30 s or less."""
    data = {"model": STT_MODEL, "mode": "transcribe"}
    if language_code and language_code != "auto":
        data["language_code"] = language_code
    with open(audio_path, "rb") as f:
        resp = httpx.post(
            f"{BASE_URL}/speech-to-text",
            headers={"api-subscription-key": api_key()},
            files={"file": (Path(audio_path).name, f, "audio/wav")},
            data=data,
            timeout=180,
        )
    _raise_for(resp)
    return resp.json().get("transcript", "")


def missing_words(expected: str, heard: str) -> list[str]:
    """Words in the script that the speech-to-text did not hear at all."""
    heard_set = set(words(heard))
    return [w for w in words(expected) if w not in heard_set]


def match_ratio(expected: str, heard: str) -> float:
    exp = words(expected)
    if not exp:
        return 1.0
    return round(1 - len(missing_words(expected, heard)) / len(exp), 2)


# --------------------------------------------------------------------------
# 5. Sarvam Prism: which tag fits this beat? (decisions API)
# --------------------------------------------------------------------------

def prism_tag(text: str) -> dict:
    """Ask Sarvam Prism to choose a sound tag (or 'none') for one beat."""
    criteria = {t: f"the speaker makes the {t} sound while saying the line" for t in TAGS}
    criteria["none"] = "the line needs no sound tag"
    resp = httpx.post(
        f"{BASE_URL}/v2/systemone",
        headers=_headers(),
        json={
            "model": "sarvam-prism",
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
    _raise_for(resp)
    answer = resp.json()["answers"]["tag"]
    return {"tag": answer.get("choice", "none"), "confidence": answer.get("confidence", 0.0)}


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

def parse_document(path: str | Path, language: str = "en-IN", poll_seconds: float = 3.0, max_polls: int = 60) -> str:
    """Submit a Parse job, wait for it, and return the Markdown text."""
    with open(path, "rb") as f:
        resp = httpx.post(
            f"{BASE_URL}/doc-ai/v1/job/parse",
            headers={"api-subscription-key": api_key()},
            files={"file": (Path(path).name, f, "application/pdf")},
            data={"language": language, "output_format": "md", "content_type": "printed"},
            timeout=180,
        )
    _raise_for(resp)
    job_id = resp.json()["job_id"]
    auth = {"api-subscription-key": api_key()}

    for _ in range(max_polls):
        st = httpx.get(f"{BASE_URL}/doc-ai/v1/job/{job_id}/status", headers=auth, timeout=60)
        _raise_for(st)
        status = st.json().get("status")
        if status in ("completed", "partially_completed"):
            break
        if status in ("failed", "rejected"):
            raise SarvamError(f"Document AI job {job_id} ended as {status}: {st.text[:300]}")
        time.sleep(poll_seconds)
    else:
        raise SarvamError(f"Document AI job {job_id} did not finish after {max_polls} checks")

    dl = httpx.get(f"{BASE_URL}/doc-ai/v1/job/{job_id}/download-url", headers=auth, timeout=60)
    _raise_for(dl)
    body = dl.json()
    url = body.get("url") or (body.get("data") or {}).get("url")
    if not url:
        raise SarvamError(f"No download url in the response: {dl.text[:200]}")

    z = httpx.get(url, timeout=180)
    if z.status_code >= 400:
        raise SarvamError(f"Document AI download failed with HTTP {z.status_code}")
    with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith((".md", ".markdown", ".txt"))]
        if not names:
            raise SarvamError(f"No markdown file in the parse output: {zf.namelist()[:10]}")
        return zf.read(names[0]).decode("utf-8", errors="replace")
