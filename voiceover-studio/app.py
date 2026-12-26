"""Voiceover Studio — script in, expressive Indian-language voiceover out,
with a "flag this line" button that turns a bad clip into a bug report.

Run:  uvicorn app:app --reload --port 8000
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import songs

import report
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
app.mount("/media", StaticFiles(directory=str(MEDIA)), name="media")
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")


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
    source_language_code: str = "auto"


class RoundtripIn(BaseModel):
    clip_id: str

class SongSearchIn(BaseModel):
    q: str = Field(min_length=1)


class SongLinesIn(BaseModel):
    lines: list[dict]
    target_language_code: str


class SongRenderIn(BaseModel):
    lines: list[dict]           # [{"time": 12.5, "text": "..."}]
    language_code: str = "te-IN"
    speaker: str = ""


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
    out = []
    for line in body.lines:
        try:
            text = sarvam_client.translate_text(line["text"], body.target_language_code)
        except sarvam_client.SarvamError as e:
            raise HTTPException(status_code=502, detail=str(e))
        out.append({"time": line["time"], "text": text})
    return {"lines": out}


@app.post("/api/song/render")
def song_render(body: SongRenderIn) -> dict:
    speaker = body.speaker.strip() or os.getenv("SARVAM_SPEAKER", "")
    out = []
    for line in body.lines:
        try:
            path, from_cache = sarvam_client.synthesize(line["text"], body.language_code, speaker)
        except sarvam_client.SarvamError as e:
            raise HTTPException(status_code=502, detail=str(e))
        out.append({"time": line["time"], "text": line["text"],
                    "audio_file": f"/media/{path.name}", "from_cache": from_cache})
    return {"lines": out}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(BASE / "static" / "index.html")


@app.get("/songs")
def songs_page() -> FileResponse:
    return FileResponse(BASE / "static" / "songs.html")

@app.get("/api/health")
def health() -> dict:
    return sarvam_client.health()


@app.post("/api/plan")
def plan(body: PlanIn) -> dict:
    model = sarvam_client.OPEN_MODEL if body.splitter == "open" else None
    try:
        return {"beats": sarvam_client.plan_beats(body.script, body.language_code, model=model)}
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/render")
def render(body: RenderIn) -> dict:
    speaker = body.speaker.strip() or os.getenv("SARVAM_SPEAKER", "")
    clips = []
    for beat in body.beats:
        try:
            path, from_cache = sarvam_client.synthesize(beat.text, body.language_code, speaker)
        except sarvam_client.SarvamError as e:
            raise HTTPException(status_code=502, detail=str(e))
        clip = store.add_clip(
            text=beat.text,
            language_code=body.language_code,
            speaker=speaker,
            model=sarvam_client.TTS_MODEL,
            audio_file=f"/media/{path.name}",
        )
        clips.append({**clip, "from_cache": from_cache})
    return {"clips": clips}


@app.post("/api/flag")
def flag(body: FlagIn) -> dict:
    if not store.get_clip(body.clip_id):
        raise HTTPException(status_code=404, detail="unknown clip id")
    if body.issue not in store.ISSUES:
        raise HTTPException(status_code=400, detail=f"issue must be one of {store.ISSUES}")
    return store.add_flag(body.clip_id, body.issue, body.note)


@app.get("/api/issues")
def issues() -> dict:
    return {"issues": store.ISSUES}


@app.get("/api/report")
def get_report() -> dict:
    return {"markdown": report.write_feedback(str(BASE / "FEEDBACK.md"))}


@app.get("/feedback.md", response_class=PlainTextResponse)
def feedback_md() -> str:
    return report.build_markdown()


@app.get("/api/atlas")
def atlas_data() -> dict:
    f = BASE / "atlas.json"
    if not f.exists():
        return {"entries": [], "votes": {}}
    entries = json.loads(f.read_text(encoding="utf-8"))
    votes: dict[str, dict[str, int]] = {}
    for v in store.list_votes():
        per = votes.setdefault(v["entry_id"], {})
        per[v["verdict"]] = per.get(v["verdict"], 0) + 1
    return {"entries": entries, "votes": votes}


@app.post("/api/atlas/vote")
def atlas_vote(body: VoteIn) -> dict:
    if body.verdict not in ("ok", "ignored", "leaked"):
        raise HTTPException(status_code=400, detail="verdict must be ok, ignored or leaked")
    return store.add_vote(body.entry_id, body.verdict)


@app.post("/api/translate")
def translate(body: TranslateIn) -> dict:
    try:
        return {"text": sarvam_client.translate_text(body.text, body.target_language_code, body.source_language_code)}
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/roundtrip")
def roundtrip(body: RoundtripIn) -> dict:
    """Speak a rendered clip back with Saaras and list the words it did not hear."""
    clip = store.get_clip(body.clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="unknown clip id")
    path = MEDIA / Path(clip["audio_file"]).name
    if not path.exists():
        raise HTTPException(status_code=404, detail="audio file is missing for this clip")
    try:
        transcript = sarvam_client.transcribe(path, clip["language_code"])
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))
    missing = sarvam_client.missing_words(clip["text"], transcript)
    match = sarvam_client.match_ratio(clip["text"], transcript)
    store.add_roundtrip(clip["id"], transcript, match, missing)
    return {"transcript": transcript, "missing": missing, "match": match}


class PrismIn(BaseModel):
    text: str = Field(min_length=1)


UPLOADS = MEDIA / "uploads"
UPLOADS.mkdir(exist_ok=True)


async def _save_upload(file: UploadFile) -> Path:
    name = Path(file.filename or "upload.bin").name
    dest = UPLOADS / name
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
async def dictate(file: UploadFile = File(...), language_code: str = Form("auto")) -> dict:
    """Dictate a voice note into the script box (30 s or less)."""
    dest = await _save_upload(file)
    try:
        return sarvam_client.dictate(dest, language_code)
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/document")
async def document(file: UploadFile = File(...), language: str = Form("en-IN")) -> dict:
    """Document AI Parse: a PDF or photo becomes the script."""
    dest = await _save_upload(file)
    try:
        return {"text": sarvam_client.parse_document(dest, language)}
    except sarvam_client.SarvamError as e:
        raise HTTPException(status_code=502, detail=str(e))
