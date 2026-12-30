"""Song mode: find a song's timed lyrics on LRCLIB and turn them into lines."""

from __future__ import annotations

import re

import httpx

LRCLIB = "https://lrclib.net/api/search"
HEADERS = {"User-Agent": "VoiceoverStudio/1.0 (Sarvam Year-End Hackathon)"}
_LRC_TS = re.compile(r"\[(\d+):(\d+(?:[.,]\d+)?)\]")


class SongError(RuntimeError):
    """LRCLIB call failed."""


def search(query: str, limit: int = 5) -> list[dict]:
    if limit <= 0:
        return []
    try:
        resp = httpx.get(
            LRCLIB,
            params={"q": query.strip()},
            headers=HEADERS,
            follow_redirects=True,
            timeout=30,
        )
    except httpx.HTTPError as e:
        raise SongError(f"LRCLIB request failed: {e}") from e
    if resp.status_code < 200 or resp.status_code >= 300:
        raise SongError(f"LRCLIB returned HTTP {resp.status_code}")
    try:
        payload = resp.json()
    except ValueError as e:
        raise SongError("LRCLIB returned non-JSON response") from e
    if not isinstance(payload, list):
        raise SongError("Unexpected LRCLIB response shape")
    out = []
    for r in payload[:limit]:
        if not isinstance(r, dict):
            continue
        synced = r.get("syncedLyrics")
        out.append({
            "id": r.get("id"),
            "title": r.get("trackName"),
            "artist": r.get("artistName"),
            "album": r.get("albumName"),
            "duration": r.get("duration"),
            "syncedLyrics": synced if isinstance(synced, str) else None,
        })
    return out


def pick_best(results: list[dict]) -> dict | None:
    for r in results:
        synced = r.get("syncedLyrics") if isinstance(r, dict) else None
        if isinstance(synced, str) and parse_lrc(synced):
            return r
    return None


def parse_lrc(lrc: str) -> list[dict]:
    """'[mm:ss.xx] text' -> [{'time': seconds, 'text': '...'}]"""
    if not isinstance(lrc, str) or not lrc.strip():
        return []
    lines = []
    for raw in lrc.splitlines():
        cleaned = raw.lstrip("\ufeff").strip()
        if not cleaned.startswith("["):
            continue
        timestamps: list[float] = []
        pos = 0
        while pos < len(cleaned):
            m = _LRC_TS.match(cleaned, pos)
            if not m:
                break
            minutes = int(m.group(1))
            seconds = float(m.group(2).replace(",", "."))
            timestamps.append(round(minutes * 60 + seconds, 2))
            pos = m.end()
        if not timestamps:
            continue
        text = cleaned[pos:].strip()
        if text:
            for ts in timestamps:
                lines.append({"time": ts, "text": text})
    lines.sort(key=lambda item: item["time"])
    return lines
