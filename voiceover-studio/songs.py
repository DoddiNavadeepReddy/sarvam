"""Song mode: find a song's timed lyrics on LRCLIB and turn them into lines."""

from __future__ import annotations

import re

import httpx

LRCLIB = "https://lrclib.net/api/search"
HEADERS = {"User-Agent": "VoiceoverStudio/1.0 (Sarvam Year-End Hackathon)"}
_LRC_LINE = re.compile(r"^\[(\d+):(\d+(?:\.\d+)?)\]\s*(.*)$")


class SongError(RuntimeError):
    """LRCLIB call failed."""


def search(query: str, limit: int = 5) -> list[dict]:
    resp = httpx.get(LRCLIB, params={"q": query}, headers=HEADERS, timeout=30)
    if resp.status_code >= 400:
        raise SongError(f"LRCLIB returned HTTP {resp.status_code}")
    out = []
    for r in resp.json()[:limit]:
        out.append({
            "id": r.get("id"),
            "title": r.get("trackName"),
            "artist": r.get("artistName"),
            "album": r.get("albumName"),
            "duration": r.get("duration"),
            "syncedLyrics": r.get("syncedLyrics"),
        })
    return out


def pick_best(results: list[dict]) -> dict | None:
    for r in results:
        if r.get("syncedLyrics"):
            return r
    return None


def parse_lrc(lrc: str) -> list[dict]:
    """'[mm:ss.xx] text' -> [{'time': seconds, 'text': '...'}]"""
    lines = []
    for raw in lrc.splitlines():
        m = _LRC_LINE.match(raw.strip())
        if not m:
            continue
        minutes, seconds, text = int(m.group(1)), float(m.group(2)), m.group(3).strip()
        if text:
            lines.append({"time": round(minutes * 60 + seconds, 2), "text": text})
    return lines
