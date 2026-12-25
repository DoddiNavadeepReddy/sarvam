"""Voiceover Studio — script in, expressive Indian-language voiceover out,
with a "flag this line" button that turns a bad clip into a bug report.

Run:  uvicorn app:app --reload --port 8000
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import report
import sarvam_client
import store

BASE = Path(__file__).parent
MEDIA = BASE / "media"
MEDIA.mkdir(exist_ok=True)


def _load_dotenv() -> None:
    env = BASE / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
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


@app.get("/")
def index() -> FileResponse:
    return FileResponse(BASE / "static" / "index.html")


@app.get("/atlas")
def atlas_page() -> FileResponse:
    return FileResponse(BASE / "static" / "atlas.html")


@app.get("/api/health")
def health() -> dict:
    return sarvam_client.health()


@app.post("/api/plan")
def plan(body: PlanIn) -> dict:
    try:
        return {"beats": sarvam_client.plan_beats(body.script, body.language_code)}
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
