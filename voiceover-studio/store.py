"""Tiny JSONL store for clips, flags (bug reports) and atlas votes."""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path

_DEFAULT_DATA_DIR = Path(__file__).resolve().parent / "data"
DATA_DIR = _DEFAULT_DATA_DIR
CLIPS = DATA_DIR / "clips.jsonl"
FLAGS = DATA_DIR / "flags.jsonl"
VOTES = DATA_DIR / "atlas_votes.jsonl"
FEEDBACK = DATA_DIR / "feedback.jsonl"
_FILE_LOCKS: dict[Path, threading.Lock] = {}
_FILE_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
    resolved = path.resolve()
    with _FILE_LOCKS_GUARD:
        lock = _FILE_LOCKS.get(resolved)
        if lock is None:
            lock = threading.Lock()
            _FILE_LOCKS[resolved] = lock
        return lock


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
    line = json.dumps(row, ensure_ascii=False) + "\n"
    with _lock_for(path):
        with path.open("a", encoding="utf-8") as f:
            f.write(line)
    return row


def _workspace_path(path: Path, workspace_id: str | None) -> Path:
    if workspace_id is None or workspace_id == "guest":
        if path.parent == _DEFAULT_DATA_DIR and DATA_DIR != _DEFAULT_DATA_DIR:
            return DATA_DIR / path.name
        return path
    if not isinstance(workspace_id, str) or not re.fullmatch(r"[a-f0-9]{32}", workspace_id):
        raise ValueError("Invalid workspace id.")
    return DATA_DIR / "workspaces" / workspace_id / path.name


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def add_clip(text: str, language_code: str, speaker: str, model: str, audio_file: str, workspace_id: str | None = None) -> dict:
    return _append(
        _workspace_path(CLIPS, workspace_id),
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


def list_clips(workspace_id: str | None = None) -> list[dict]:
    return _read(_workspace_path(CLIPS, workspace_id))


def get_clip(clip_id: str, workspace_id: str | None = None) -> dict | None:
    for c in list_clips(workspace_id):
        if c.get("id") == clip_id:
            return c
    return None


def add_flag(clip_id: str, issue: str, note: str, workspace_id: str | None = None) -> dict:
    return _append(
        _workspace_path(FLAGS, workspace_id),
        {
            "id": new_id(),
            "clip_id": clip_id,
            "issue": issue,
            "note": note.strip(),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        },
    )


def list_flags(workspace_id: str | None = None) -> list[dict]:
    return _read(_workspace_path(FLAGS, workspace_id))


def add_vote(entry_id: str, verdict: str, workspace_id: str | None = None) -> dict:
    return _append(_workspace_path(VOTES, workspace_id), {"entry_id": entry_id, "verdict": verdict, "created_at": time.strftime("%Y-%m-%d %H:%M:%S")})


def list_votes(workspace_id: str | None = None) -> list[dict]:
    return _read(_workspace_path(VOTES, workspace_id))


def add_roundtrip(clip_id: str, transcript: str, match: float, missing: list[str], workspace_id: str | None = None) -> dict:
    return _append(
        _workspace_path(DATA_DIR / "roundtrips.jsonl", workspace_id),
        {
            "clip_id": clip_id,
            "transcript": transcript,
            "match": match,
            "missing": missing,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        },
    )


def list_roundtrips(workspace_id: str | None = None) -> list[dict]:
    return _read(_workspace_path(DATA_DIR / "roundtrips.jsonl", workspace_id))


def add_feedback(category: str, message: str, workspace_id: str | None = None) -> dict:
    return _append(
        _workspace_path(FEEDBACK, workspace_id),
        {
            "id": new_id(),
            "category": category,
            "message": message.strip(),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        },
    )


def list_feedback(workspace_id: str | None = None) -> list[dict]:
    return _read(_workspace_path(FEEDBACK, workspace_id))
