"""Voiceover Studio — script in, expressive Indian-language voiceover out,
with a "flag this line" button that turns a bad clip into a bug report.

Run:  uvicorn app:app --reload --port 8000
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import uuid

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import songs

import auth
import sarvam_client
import store
# python -c "import app"

BASE = Path(__file__).parent
MEDIA = BASE / "media"
MEDIA.mkdir(exist_ok=True)


def _load_dotenv() -> None:
    env = BASE / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

app = FastAPI(title="Voiceover Studio")
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")

SESSION_COOKIE = "voiceover_session"


def _session(request: Request) -> dict | None:
    return auth.get_session(request.cookies.get(SESSION_COOKIE))


def _workspace_id(request: Request) -> str | None:
    session = _session(request)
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


@app.get("/media/{audio_path:path}")
def media_file(audio_path: str, request: Request) -> FileResponse:
    media_root = MEDIA.resolve()
    path = (MEDIA / audio_path).resolve()
    if not path.is_relative_to(media_root) or not path.is_file():
        raise HTTPException(status_code=404, detail="audio file not found")

    workspace_id = _workspace_id(request)
    if workspace_id:
        allowed_root = (MEDIA / "workspaces" / workspace_id).resolve()
        is_workspace_audio = path.is_relative_to(allowed_root)
        atlas_path = BASE / "atlas.json"
        atlas_audio = set()
        if atlas_path.exists():
            atlas_audio = {str(entry.get("audio_file", "")).removeprefix("/media/") for entry in json.loads(atlas_path.read_text(encoding="utf-8"))}
        if not is_workspace_audio and audio_path not in atlas_audio:
            raise HTTPException(status_code=404, detail="audio file not found")
    elif Path(audio_path).parts and Path(audio_path).parts[0].lower() == "workspaces":
        raise HTTPException(status_code=404, detail="audio file not found")

    return FileResponse(path)


class PlanIn(BaseModel):
    script: str = Field(min_length=1)
    language_code: str = "hi-IN"
    splitter: str = "sarvam"  # "sarvam" = Sarvam 105B, "open" = open-weight model from Token Factory


class Beat(BaseModel):
    text: str = Field(min_length=1)


class RenderIn(BaseModel):
    beats: list[Beat] = Field(min_length=1)
    language_code: str = "hi-IN"
    speaker: str = ""


class FlagIn(BaseModel):
    clip_id: str
    issue: str
    note: str = ""


class VoteIn(BaseModel):
    entry_id: str
    verdict: str  # ok | ignored | leaked


class TranslateIn(BaseModel):
    text: str = Field(min_length=1)
    target_language_code: str
    source_language_code: str = "en-IN"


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


class SongLinesIn(BaseModel):
    lines: list[dict]
    target_language_code: str
    source_language_code: str = "en-IN"


class SongRenderIn(BaseModel):
    lines: list[dict]           # [{"time": 12.5, "text": "..."}]
    language_code: str = "te-IN"
    speaker: str = ""


def _set_session_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=auth.SESSION_DAYS * 86400,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/",
    )


@app.post("/api/auth/register")
def register(body: RegisterIn, request: Request, response: Response) -> dict:
    try:
        token, user = auth.register(body.email, body.password)
    except auth.AuthError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _set_session_cookie(response, request, token)
    return {"user": user, "workspaces": auth.list_workspaces(user["id"])}


@app.post("/api/auth/login")
def login(body: LoginIn, request: Request, response: Response) -> dict:
    try:
        token, user = auth.login(body.email, body.password)
    except auth.AuthError as e:
        raise HTTPException(status_code=401, detail=str(e))
    _set_session_cookie(response, request, token)
    return {"user": user, "workspaces": auth.list_workspaces(user["id"])}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response) -> dict:
    auth.logout(request.cookies.get(SESSION_COOKIE))
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="lax")
    return {"ok": True}


@app.get("/api/auth/me")
def auth_me(request: Request) -> dict:
    session = _session(request)
    if not session:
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
        h["lines"] = songs.parse_lrc(h["syncedLyrics"]) if h.get("syncedLyrics") else []
    return {"results": hits}


@app.post("/api/song/lines")
def song_lines(body: SongLinesIn) -> dict:
    if body.source_language_code not in sarvam_client.SUPPORTED_LANGUAGES or body.target_language_code not in sarvam_client.SUPPORTED_LANGUAGES:
        raise HTTPException(status_code=400, detail="Choose a supported source and target language.")
    out = []
    for line in body.lines:
        try:
            text = sarvam_client.translate_text(
                line["text"],
                body.target_language_code,
                body.source_language_code,
            )
        except sarvam_client.SarvamError as e:
            raise HTTPException(status_code=502, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        out.append({"time": line["time"], "text": text})
    return {"lines": out}


@app.post("/api/song/render")
def song_render(body: SongRenderIn, request: Request) -> dict:
    if body.language_code not in sarvam_client.VOICE_LANGUAGES:
        raise HTTPException(status_code=400, detail="Text only: voice not available yet.")
    speaker = body.speaker.strip() or os.getenv("SARVAM_SPEAKER", "")
    workspace_id = _workspace_id(request)
    out = []
    for line in body.lines:
        try:
            path, from_cache = _synthesize(line["text"], body.language_code, speaker, workspace_id)
        except sarvam_client.SarvamError as e:
            raise HTTPException(status_code=502, detail=str(e))
        out.append({"time": line["time"], "text": line["text"],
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
    speaker = body.speaker.strip() or os.getenv("SARVAM_SPEAKER", "")
    workspace_id = _workspace_id(request)
    clips = []
    for beat in body.beats:
        try:
            path, from_cache = _synthesize(beat.text, body.language_code, speaker, workspace_id)
        except sarvam_client.SarvamError as e:
            raise HTTPException(status_code=502, detail=str(e))
        clip = store.add_clip(
            text=beat.text,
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
    workspace_id = _workspace_id(request)
    if not store.get_clip(body.clip_id, workspace_id):
        raise HTTPException(status_code=404, detail="unknown clip id")
    if body.issue not in store.ISSUES:
        raise HTTPException(status_code=400, detail=f"issue must be one of {store.ISSUES}")
    return store.add_flag(body.clip_id, body.issue, body.note, workspace_id)


@app.get("/api/issues")
def issues() -> dict:
    return {"issues": store.ISSUES}


@app.post("/api/feedback", response_class=PlainTextResponse, status_code=201)
def submit_feedback(
    request: Request,
    message: str = Form(..., min_length=5, max_length=2000),
    category: str = Form("general"),
) -> str:
    if category not in ("general", "bug", "suggestion"):
        raise HTTPException(status_code=400, detail="Choose a valid feedback category.")
    store.add_feedback(category, message, _workspace_id(request))
    return "Thanks for sharing your feedback."


@app.get("/api/atlas")
def atlas_data(request: Request) -> dict:
    f = BASE / "atlas.json"
    if not f.exists():
        return {"entries": [], "votes": {}}
    entries = json.loads(f.read_text(encoding="utf-8"))
    votes: dict[str, dict[str, int]] = {}
    for v in store.list_votes(_workspace_id(request)):
        per = votes.setdefault(v["entry_id"], {})
        per[v["verdict"]] = per.get(v["verdict"], 0) + 1
    return {"entries": entries, "votes": votes}


@app.post("/api/atlas/vote")
def atlas_vote(body: VoteIn, request: Request) -> dict:
    if body.verdict not in ("ok", "ignored", "leaked"):
        raise HTTPException(status_code=400, detail="verdict must be ok, ignored or leaked")
    return store.add_vote(body.entry_id, body.verdict, _workspace_id(request))


@app.post("/api/translate")
def translate(body: TranslateIn) -> dict:
    try:
        return {"text": sarvam_client.translate_text(body.text, body.target_language_code, body.source_language_code)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/roundtrip")
def roundtrip(body: RoundtripIn, request: Request) -> dict:
    """Speak a rendered clip back with Saaras and list the words it did not hear."""
    workspace_id = _workspace_id(request)
    clip = store.get_clip(body.clip_id, workspace_id)
    if not clip:
        raise HTTPException(status_code=404, detail="unknown clip id")
    audio_path = clip["audio_file"].removeprefix("/media/")
    path = (MEDIA / audio_path).resolve()
    if not path.is_relative_to(MEDIA.resolve()):
        raise HTTPException(status_code=404, detail="audio file is missing for this clip")
    if not path.exists():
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
    text: str = Field(min_length=1)


UPLOADS = MEDIA / "uploads"
UPLOADS.mkdir(exist_ok=True)


async def _save_upload(file: UploadFile, workspace_id: str | None = None) -> Path:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".wav", ".pdf", ".png", ".jpg", ".jpeg"}:
        suffix = ".bin"
    upload_dir = UPLOADS if not workspace_id else MEDIA / "workspaces" / workspace_id / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / f"{uuid.uuid4().hex}{suffix}"
    dest.write_bytes(await file.read())
    return dest


@app.post("/api/prism")
def prism(body: PrismIn) -> dict:
    """Sarvam Prism picks the tag that fits a beat, or says none is needed."""
    try:
        return sarvam_client.prism_tag(body.text)
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/dictate")
async def dictate(request: Request, file: UploadFile = File(...), language_code: str = Form("auto")) -> dict:
    """Dictate a voice note into the script box (30 s or less)."""
    dest = await _save_upload(file, _workspace_id(request))
    try:
        return sarvam_client.dictate(dest, language_code)
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        dest.unlink(missing_ok=True)


@app.post("/api/document")
async def document(request: Request, file: UploadFile = File(...), language: str = Form("en-IN")) -> dict:
    """Document AI Parse: a PDF or photo becomes the script."""
    dest = await _save_upload(file, _workspace_id(request))
    try:
        return {"text": sarvam_client.parse_document(dest, language)}
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        dest.unlink(missing_ok=True)
