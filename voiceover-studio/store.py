"""Tiny JSONL store for clips, flags (bug reports) and atlas votes."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

DATA_DIR = Path("data")
CLIPS = DATA_DIR / "clips.jsonl"
FLAGS = DATA_DIR / "flags.jsonl"
VOTES = DATA_DIR / "atlas_votes.jsonl"

ISSUES = [
    "tag ignored",
    "tag leaked into speech",
    "wrong number / currency",
    "wrong stress",
    "cut off / clipped",
    "wrong pronunciation",
    "other",
]


def _append(path: Path, row: dict) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def add_clip(text: str, language_code: str, speaker: str, model: str, audio_file: str) -> dict:
    return _append(
        CLIPS,
        {
            "id": new_id(),
            "text": text,
            "language_code": language_code,
            "speaker": speaker,
            "model": model,
            "audio_file": audio_file,
            "chars": len(text),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        },
    )


def list_clips() -> list[dict]:
    return _read(CLIPS)


def get_clip(clip_id: str) -> dict | None:
    for c in list_clips():
        if c["id"] == clip_id:
            return c
    return None


def add_flag(clip_id: str, issue: str, note: str) -> dict:
    return _append(
        FLAGS,
        {
            "id": new_id(),
            "clip_id": clip_id,
            "issue": issue,
            "note": note.strip(),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        },
    )


def list_flags() -> list[dict]:
    return _read(FLAGS)


def add_vote(entry_id: str, verdict: str) -> dict:
    return _append(VOTES, {"entry_id": entry_id, "verdict": verdict, "created_at": time.strftime("%Y-%m-%d %H:%M:%S")})


def list_votes() -> list[dict]:
    return _read(VOTES)
