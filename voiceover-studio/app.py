"""Voiceover Studio — script in, expressive Indian-language voiceover out,
with a "flag this line" button that turns a bad clip into a bug report.

Run:  uvicorn app:app --reload --port 8000
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import uuid

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool
from typing import Literal
import sarvam_client  # loads .env before auth/store read env vars
import auth
import songs
import store
# python -c "import app"

BASE = Path(__file__).parent
MEDIA = Path(os.getenv("SARVAM_CACHE_DIR") or (BASE / "media"))
MEDIA.mkdir(parents=True, exist_ok=True)


def _load_dotenv() -> None:
    sarvam_client.load_dotenv(BASE / ".env")


_load_dotenv()

app = FastAPI(title="Voiceover Studio")
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")

SESSION_COOKIE = "voiceover_session"


def _session(request: Request) -> dict | None:
    return auth.get_session(request.cookies.get(SESSION_COOKIE))


def _workspace_id(request: Request) -> str | None:
    session = _session(request)
    return session["workspace"]["id"] if session else None


def _require_workspace_id(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE)
    session = auth.get_session(token)
    if token and not session:
        raise HTTPException(status_code=401, detail="Session expired or invalid. Please sign in again.")
    return session["workspace"]["id"] if session else None


def _audio_url(path: Path, workspace_id: str | None) -> str:
    if workspace_id:
        return f"/media/workspaces/{workspace_id}/{path.name}"
    return f"/media/{path.name}"


def _synthesize(text: str, language_code: str, speaker: str, workspace_id: str | None) -> tuple[Path, bool]:
    if workspace_id:
        return sarvam_client.synthesize(
            text,
            language_code,
            speaker,
            cache_dir=MEDIA / "workspaces" / workspace_id,
        )
    return sarvam_client.synthesize(text, language_code, speaker)


def _safe_rel_media_parts(audio_path: str) -> tuple[str, tuple[str, ...]] | None:
    rel = audio_path.strip("/")
    if not rel or "\\" in rel or ":" in rel or "\x00" in rel:
        return None
    parts = Path(rel).parts
    if not parts or any(
        part in ("", ".", "..") or part.endswith((" ", ".")) or any(ord(c) < 32 for c in part)
        for part in parts
    ):
        return None
    if any(part.lower() == "uploads" for part in parts):
        return None
    return rel, parts


def _load_atlas_entries() -> list[dict]:
    atlas_path = BASE / "atlas.json"
    if not atlas_path.is_file():
        return []
    try:
        raw = json.loads(atlas_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    return [
        entry
        for entry in raw
        if isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"].strip()
    ]


def _load_atlas_audio_paths(roots: tuple[Path, ...]) -> set[Path]:
    allowed: set[Path] = set()
    for entry in _load_atlas_entries():
        audio_file = entry.get("audio_file")
        if not isinstance(audio_file, str) or not audio_file.startswith("/media/"):
            continue
        parsed = _safe_rel_media_parts(audio_file.removeprefix("/media/"))
        if not parsed:
            continue
        rel, _ = parsed
        for root in roots:
            workspaces_root = (root / "workspaces").resolve()
            candidate = (root / rel).resolve()
            if (
                candidate.is_relative_to(root)
                and not candidate.is_relative_to(workspaces_root)
                and candidate.suffix.lower() == ".wav"
                and candidate.is_file()
            ):
                allowed.add(candidate)
    return allowed


def _resolve_media_path(audio_path: str, workspace_id: str | None) -> Path | None:
    parsed = _safe_rel_media_parts(audio_path)
    if not parsed:
        return None
    rel, _ = parsed

    media_root = MEDIA.resolve()
    cache_root = sarvam_client.CACHE_DIR.resolve()
    roots = (media_root,) if cache_root == media_root else (media_root, cache_root)

    candidate: Path | None = None
    chosen_root: Path | None = None
    for root in roots:
        c = (root / rel).resolve()
        if c.is_relative_to(root) and c.is_file() and c.suffix.lower() == ".wav":
            if not c.is_relative_to((root / "uploads").resolve()):
                candidate = c
                chosen_root = root
                break
    if candidate is None or chosen_root is None:
        return None

    workspaces_root = (chosen_root / "workspaces").resolve()
    if workspace_id:
        allowed_root = (MEDIA / "workspaces" / workspace_id).resolve()
        is_workspace_audio = (
            candidate.is_relative_to(allowed_root)
            and not candidate.is_relative_to((allowed_root / "uploads").resolve())
        )
        if is_workspace_audio:
            return candidate
        if candidate in _load_atlas_audio_paths(roots):
            return candidate
        return None

    if candidate.is_relative_to(workspaces_root):
        return None
    return candidate


@app.get("/media/{audio_path:path}")
def media_file(audio_path: str, request: Request) -> FileResponse:
    path = _resolve_media_path(audio_path, _require_workspace_id(request))
    if path is None:
        raise HTTPException(status_code=404, detail="audio file not found")
    return FileResponse(path, media_type="audio/wav", headers={"X-Content-Type-Options": "nosniff"})


def _require_non_blank(value: str, label: str) -> str:
    if not value.strip():
        raise ValueError(f"{label} must not be empty")
    return value


class PlanIn(BaseModel):
    script: str = Field(min_length=1)
    language_code: str = "hi-IN"
    splitter: Literal["sarvam", "open"] = "sarvam"  # "sarvam" = Sarvam 105B, "open" = open-weight model from Token Factory

    @field_validator("script")
    @classmethod
    def _non_empty_script(cls, v: str) -> str:
        return _require_non_blank(v, "script")


class Beat(BaseModel):
    text: str = Field(min_length=1)

    @field_validator("text")
    @classmethod
    def _non_empty_beat(cls, v: str) -> str:
        return _require_non_blank(v, "beat text")


class RenderIn(BaseModel):
    beats: list[Beat] = Field(min_length=1)
    language_code: str = "hi-IN"
    speaker: str = ""


class FlagIn(BaseModel):
    clip_id: str
    issue: str
    note: str = Field(default="", max_length=2000)


class VoteIn(BaseModel):
    entry_id: str = Field(min_length=1, max_length=200)
    verdict: str  # ok | ignored | leaked

    @field_validator("entry_id")
    @classmethod
    def _non_empty_entry_id(cls, v: str) -> str:
        return _require_non_blank(v, "entry_id")


class TranslateIn(BaseModel):
    text: str = Field(min_length=1)
    target_language_code: str
    source_language_code: str = "en-IN"

    @field_validator("text")
    @classmethod
    def _non_empty_text(cls, v: str) -> str:
        return _require_non_blank(v, "text")


class RoundtripIn(BaseModel):
    clip_id: str


class RegisterIn(BaseModel):
    email: str
    password: str


class LoginIn(BaseModel):
    email: str
    password: str


class TeamIn(BaseModel):
    name: str


class JoinTeamIn(BaseModel):
    invite_code: str


class ActivateWorkspaceIn(BaseModel):
    workspace_id: str


class SongSearchIn(BaseModel):
    q: str = Field(min_length=1)

    @field_validator("q")
    @classmethod
    def _non_empty_q(cls, v: str) -> str:
        return _require_non_blank(v, "q")


class SongLine(BaseModel):
    time: float = Field(ge=0)
    text: str = Field(min_length=1)

    @field_validator("time", mode="before")
    @classmethod
    def _valid_time(cls, v: object) -> float:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            raise ValueError("time must be a finite non-negative number")
        return float(v)

    @field_validator("text")
    @classmethod
    def _non_empty_song_text(cls, v: str) -> str:
        return _require_non_blank(v, "text")


class SongLinesIn(BaseModel):
    lines: list[SongLine] = Field(min_length=1)
    target_language_code: str
    source_language_code: str = "en-IN"


class SongRenderIn(BaseModel):
    lines: list[SongLine] = Field(min_length=1)  # [{"time": 12.5, "text": "..."}]
    language_code: str = "te-IN"
    speaker: str = ""


def _is_https(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or proto == "https"


def _set_session_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=auth.SESSION_DAYS * 86400,
        httponly=True,
        secure=_is_https(request),
        samesite="lax",
        path="/",
    )


async def _parse_auth_body(request: Request, model: type[RegisterIn] | type[LoginIn]):
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype in ("application/x-www-form-urlencoded", "multipart/form-data"):
        form = await request.form()
        raw = {k: v for k, v in form.items() if isinstance(v, str)}
    else:
        try:
            raw = await request.json()
        except ValueError as e:
            raise HTTPException(status_code=422, detail="Invalid JSON request body.") from e
        if not isinstance(raw, dict):
            raise HTTPException(status_code=422, detail="Request body must be a JSON object.")
    try:
        return model.model_validate(raw)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=e.errors(include_url=False)) from e


@app.post("/api/auth/register")
async def register(request: Request, response: Response) -> dict:
    body = await _parse_auth_body(request, RegisterIn)
    try:
        token, user = auth.register(body.email, body.password)
    except auth.AuthError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _set_session_cookie(response, request, token)
    return {"user": user, "workspaces": auth.list_workspaces(user["id"])}


@app.post("/api/auth/login")
async def login(request: Request, response: Response) -> dict:
    body = await _parse_auth_body(request, LoginIn)
    try:
        token, user = auth.login(body.email, body.password)
    except auth.AuthError as e:
        raise HTTPException(status_code=401, detail=str(e))
    _set_session_cookie(response, request, token)
    return {"user": user, "workspaces": auth.list_workspaces(user["id"])}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response) -> dict:
    auth.logout(request.cookies.get(SESSION_COOKIE))
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        secure=_is_https(request),
        samesite="lax",
    )
    return {"ok": True}


@app.get("/api/auth/me")
def auth_me(request: Request, response: Response) -> dict:
    token = request.cookies.get(SESSION_COOKIE)
    session = auth.get_session(token)
    if not session:
        if token:
            response.delete_cookie(
                SESSION_COOKIE,
                path="/",
                httponly=True,
                secure=_is_https(request),
                samesite="lax",
            )
        return {
            "authenticated": False,
            "workspace": {"id": "guest", "name": "Guest workspace", "kind": "guest"},
            "workspaces": [],
        }
    return {
        "authenticated": True,
        **session,
        "workspaces": auth.list_workspaces(session["user"]["id"]),
    }


@app.post("/api/workspaces")
def create_workspace(body: TeamIn, request: Request) -> dict:
    session = _session(request)
    if not session:
        raise HTTPException(status_code=401, detail="Sign in to create a team workspace.")
    try:
        workspace = auth.create_team(session["user"]["id"], body.name)
        auth.set_active_workspace(
            request.cookies[SESSION_COOKIE],
            session["user"]["id"],
            workspace["id"],
        )
    except auth.AuthError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"workspace": workspace, "workspaces": auth.list_workspaces(session["user"]["id"])}


@app.post("/api/workspaces/join")
def join_workspace(body: JoinTeamIn, request: Request) -> dict:
    session = _session(request)
    if not session:
        raise HTTPException(status_code=401, detail="Sign in to join a team workspace.")
    try:
        workspace = auth.join_team(session["user"]["id"], body.invite_code)
        auth.set_active_workspace(
            request.cookies[SESSION_COOKIE],
            session["user"]["id"],
            workspace["id"],
        )
    except auth.AuthError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"workspace": workspace, "workspaces": auth.list_workspaces(session["user"]["id"])}


@app.post("/api/workspaces/activate")
def activate_workspace(body: ActivateWorkspaceIn, request: Request) -> dict:
    session = _session(request)
    if not session:
        raise HTTPException(status_code=401, detail="Sign in to switch workspaces.")
    try:
        workspace = auth.set_active_workspace(
            request.cookies[SESSION_COOKIE],
            session["user"]["id"],
            body.workspace_id,
        )
    except auth.AuthError as e:
        raise HTTPException(status_code=403, detail=str(e))
    return {"workspace": workspace}


@app.post("/api/song/search")
def song_search(body: SongSearchIn) -> dict:
    try:
        hits = songs.search(body.q)
    except songs.SongError as e:
        raise HTTPException(status_code=502, detail=str(e))
    for h in hits:
        synced = h.get("syncedLyrics")
        h["lines"] = songs.parse_lrc(synced) if isinstance(synced, str) else []
    return {"results": hits}


@app.post("/api/song/lines")
def song_lines(body: SongLinesIn) -> dict:
    if body.source_language_code not in sarvam_client.SUPPORTED_LANGUAGES or body.target_language_code not in sarvam_client.SUPPORTED_LANGUAGES:
        raise HTTPException(status_code=400, detail="Choose a supported source and target language.")
    if body.source_language_code == body.target_language_code:
        raise HTTPException(status_code=400, detail="Choose a different source and target language.")
    if any(len(line.text) > 2000 for line in body.lines):
        raise HTTPException(status_code=400, detail="Each lyric line must be 2000 characters or fewer.")
    out = []
    for line in body.lines:
        try:
            text = sarvam_client.translate_text(
                line.text,
                body.target_language_code,
                body.source_language_code,
            )
        except sarvam_client.SarvamError as e:
            raise HTTPException(status_code=502, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        out.append({"time": line.time, "text": text})
    return {"lines": out}


@app.post("/api/song/render")
def song_render(body: SongRenderIn, request: Request) -> dict:
    if body.language_code not in sarvam_client.VOICE_LANGUAGES:
        raise HTTPException(status_code=400, detail="Text only: voice not available yet.")
    if any(len(line.text) > sarvam_client.MAX_CHARS for line in body.lines):
        raise HTTPException(
            status_code=400,
            detail=f"Each line must be {sarvam_client.MAX_CHARS} characters or fewer.",
        )
    speaker = body.speaker.strip() or os.getenv("SARVAM_SPEAKER", "").strip()
    workspace_id = _require_workspace_id(request)
    out = []
    for line in body.lines:
        try:
            path, from_cache = _synthesize(line.text, body.language_code, speaker, workspace_id)
        except sarvam_client.SarvamError as e:
            raise HTTPException(status_code=502, detail=str(e))
        out.append({"time": line.time, "text": line.text,
                    "audio_file": _audio_url(path, workspace_id), "from_cache": from_cache})
    return {"lines": out}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(BASE / "static" / "index.html")


@app.get("/songs")
def songs_page() -> FileResponse:
    return FileResponse(BASE / "static" / "songs.html")

@app.get("/atlas")
def atlas_page() -> FileResponse:
    return FileResponse(BASE / "static" / "atlas.html")

@app.get("/api/health")
def health() -> dict:
    return sarvam_client.health()


@app.post("/api/plan")
def plan(body: PlanIn) -> dict:
    if body.language_code not in sarvam_client.SUPPORTED_LANGUAGES:
        raise HTTPException(status_code=400, detail="Choose a supported language.")
    if body.language_code not in sarvam_client.VOICE_LANGUAGES:
        return {
            "beats": [
                {"text": beat}
                for beat in sarvam_client._split_long(body.script, sarvam_client.MAX_CHARS)
            ]
        }
    model = sarvam_client.OPEN_MODEL if body.splitter == "open" else None
    try:
        return {"beats": sarvam_client.plan_beats(body.script, body.language_code, model=model)}
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/render")
def render(body: RenderIn, request: Request) -> dict:
    if body.language_code not in sarvam_client.VOICE_LANGUAGES:
        raise HTTPException(status_code=400, detail="Text only: voice not available yet.")
    if any(len(beat.text) > sarvam_client.MAX_CHARS for beat in body.beats):
        raise HTTPException(
            status_code=400,
            detail=f"Each beat must be {sarvam_client.MAX_CHARS} characters or fewer.",
        )
    speaker = body.speaker.strip() or os.getenv("SARVAM_SPEAKER", "").strip()
    workspace_id = _require_workspace_id(request)
    rendered = []
    for beat in body.beats:
        try:
            path, from_cache = _synthesize(beat.text, body.language_code, speaker, workspace_id)
        except sarvam_client.SarvamError as e:
            raise HTTPException(status_code=502, detail=str(e))
        rendered.append((beat.text, path, from_cache))

    clips = []
    for text, path, from_cache in rendered:
        clip = store.add_clip(
            text=text,
            language_code=body.language_code,
            speaker=speaker,
            model=sarvam_client.TTS_MODEL,
            audio_file=_audio_url(path, workspace_id),
            workspace_id=workspace_id,
        )
        clips.append({**clip, "from_cache": from_cache})
    return {"clips": clips}


@app.post("/api/flag")
def flag(body: FlagIn, request: Request) -> dict:
    workspace_id = _require_workspace_id(request)
    if not store.get_clip(body.clip_id, workspace_id):
        raise HTTPException(status_code=404, detail="unknown clip id")
    if body.issue not in store.ISSUES:
        raise HTTPException(status_code=400, detail=f"issue must be one of {store.ISSUES}")
    return store.add_flag(body.clip_id, body.issue, body.note, workspace_id)


@app.get("/api/issues")
def issues() -> dict:
    return {"issues": store.ISSUES}


@app.post("/api/feedback", response_class=PlainTextResponse, status_code=201)
async def submit_feedback(
    request: Request,
    message: str = Form(..., min_length=5, max_length=2000),
    category: str | None = Form(None),
) -> str:
    form_data = await request.form()
    if "category" in form_data and not str(form_data["category"]).strip():
        raise HTTPException(status_code=400, detail="Choose a valid feedback category.")
    chosen_category = "general" if category is None else category
    if chosen_category not in ("general", "bug", "suggestion"):
        raise HTTPException(status_code=400, detail="Choose a valid feedback category.")
    cleaned = message.strip()
    if len(cleaned) < 5:
        raise HTTPException(status_code=422, detail="Feedback message must be at least 5 characters.")
    store.add_feedback(chosen_category, cleaned, _require_workspace_id(request))
    return "Thanks for sharing your feedback."


@app.get("/api/atlas")
def atlas_data(request: Request) -> dict:
    workspace_id = _require_workspace_id(request)
    entries = _load_atlas_entries()
    if not entries:
        return {"entries": [], "votes": {}}
    votes: dict[str, dict[str, int]] = {}
    for v in store.list_votes(workspace_id):
        entry_id = v.get("entry_id")
        verdict = v.get("verdict")
        if not isinstance(entry_id, str) or verdict not in ("ok", "ignored", "leaked"):
            continue
        per = votes.setdefault(entry_id, {})
        per[verdict] = per.get(verdict, 0) + 1
    return {"entries": entries, "votes": votes}


@app.post("/api/atlas/vote")
def atlas_vote(body: VoteIn, request: Request) -> dict:
    workspace_id = _require_workspace_id(request)
    if body.verdict not in ("ok", "ignored", "leaked"):
        raise HTTPException(status_code=400, detail="verdict must be ok, ignored or leaked")
    valid_ids = {entry["id"] for entry in _load_atlas_entries()}
    if body.entry_id not in valid_ids:
        raise HTTPException(status_code=404, detail="unknown atlas entry id")
    return store.add_vote(body.entry_id, body.verdict, workspace_id)


@app.post("/api/translate")
def translate(body: TranslateIn) -> dict:
    try:
        return {"text": sarvam_client.translate_text(body.text, body.target_language_code, body.source_language_code)}
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/roundtrip")
def roundtrip(body: RoundtripIn, request: Request) -> dict:
    """Speak a rendered clip back with Saaras and list the words it did not hear."""
    workspace_id = _require_workspace_id(request)
    clip = store.get_clip(body.clip_id, workspace_id)
    if not clip:
        raise HTTPException(status_code=404, detail="unknown clip id")
    audio_file = str(clip.get("audio_file") or "")
    if not audio_file.startswith("/media/"):
        raise HTTPException(status_code=404, detail="audio file is missing for this clip")
    path = _resolve_media_path(audio_file.removeprefix("/media/"), workspace_id)
    if path is None:
        raise HTTPException(status_code=404, detail="audio file is missing for this clip")
    try:
        transcript = sarvam_client.transcribe(path, clip["language_code"])
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))
    missing = sarvam_client.missing_words(clip["text"], transcript)
    match = sarvam_client.match_ratio(clip["text"], transcript)
    store.add_roundtrip(clip["id"], transcript, match, missing, workspace_id)
    return {"transcript": transcript, "missing": missing, "match": match}


class PrismIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def _non_empty_text(cls, v: str) -> str:
        return _require_non_blank(v, "text")


UPLOADS = MEDIA / "uploads"
UPLOADS.mkdir(exist_ok=True)


MAX_UPLOAD_BYTES = 25 * 1024 * 1024


def _validate_upload_bytes(suffix: str, data: bytes) -> None:
    if suffix == ".wav":
        if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
            raise HTTPException(status_code=400, detail="Upload a valid WAV audio file.")
    elif suffix == ".pdf":
        if not data.lstrip().startswith(b"%PDF-"):
            raise HTTPException(status_code=400, detail="Upload a valid PDF file.")
    elif suffix == ".png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(status_code=400, detail="Upload a valid PNG image.")
    elif suffix in {".jpg", ".jpeg"}:
        if not data.startswith(b"\xff\xd8\xff"):
            raise HTTPException(status_code=400, detail="Upload a valid JPEG image.")


async def _save_upload(
    file: UploadFile,
    workspace_id: str | None = None,
    allowed_suffixes: set[str] | None = None,
    max_bytes: int | None = None,
) -> Path:
    if workspace_id is not None and not re.fullmatch(r"[a-f0-9]{32}", workspace_id):
        raise HTTPException(status_code=400, detail="Invalid workspace id.")
    allowed = allowed_suffixes or {".wav", ".pdf", ".png", ".jpg", ".jpeg"}
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in allowed:
        expected = ", ".join(sorted(allowed))
        raise HTTPException(status_code=400, detail=f"Unsupported file type. Expected: {expected}.")

    limit = MAX_UPLOAD_BYTES if max_bytes is None else max_bytes
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(status_code=413, detail=f"Uploaded file exceeds the {max(1, limit // (1024 * 1024))} MB limit.")
        chunks.append(chunk)

    data = b"".join(chunks)
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    _validate_upload_bytes(suffix, data)

    upload_dir = UPLOADS if not workspace_id else MEDIA / "workspaces" / workspace_id / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / f"{uuid.uuid4().hex}{suffix}"
    dest.write_bytes(data)
    return dest


@app.post("/api/prism")
def prism(body: PrismIn) -> dict:
    """Sarvam Prism picks the tag that fits a beat, or says none is needed."""
    try:
        return sarvam_client.prism_tag(body.text)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/dictate")
async def dictate(request: Request, file: UploadFile = File(...), language_code: str = Form("auto")) -> dict:
    """Dictate a voice note into the script box (30 s or less)."""
    if language_code != "auto" and language_code not in sarvam_client.SUPPORTED_LANGUAGES:
        raise HTTPException(status_code=400, detail="Choose a supported language or 'auto'.")
    dest = await _save_upload(file, _require_workspace_id(request), allowed_suffixes={".wav"})
    try:
        return await run_in_threadpool(sarvam_client.dictate, dest, language_code)
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        dest.unlink(missing_ok=True)


@app.post("/api/document")
async def document(request: Request, file: UploadFile = File(...), language: str = Form("en-IN")) -> dict:
    """Document AI Parse: a PDF or photo becomes the script."""
    if language not in sarvam_client.SUPPORTED_LANGUAGES:
        raise HTTPException(status_code=400, detail="Choose a supported language.")
    dest = await _save_upload(
        file,
        _require_workspace_id(request),
        allowed_suffixes={".pdf", ".png", ".jpg", ".jpeg"},
    )
    try:
        return {"text": await run_in_threadpool(sarvam_client.parse_document, dest, language)}
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        dest.unlink(missing_ok=True)
