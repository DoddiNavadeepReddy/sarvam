"""Offline tests — no API key and no network. Run: pytest -q"""

import base64
import json

import pytest
from fastapi.testclient import TestClient

import sarvam_client


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.setenv("SARVAM_TTS_MODEL", "latest-tts-model")
    monkeypatch.setenv("SARVAM_TTS_MAX_CHARS", "60")
    monkeypatch.setenv("SARVAM_TAGS", "[LAUGH],[SIGH]")
    monkeypatch.setattr(sarvam_client, "MAX_CHARS", 60)
    monkeypatch.setattr(sarvam_client, "TAGS", ["[LAUGH]", "[SIGH]"])
    monkeypatch.setattr(sarvam_client, "TTS_MODEL", "test-model")
    monkeypatch.setattr(sarvam_client, "CACHE_DIR", tmp_path / "media")
    yield


class FakeResp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text or json.dumps(self._payload)

    def json(self):
        return self._payload


def test_split_long_keeps_every_word_under_limit():
    text = "One sentence here. " * 8
    parts = sarvam_client._split_long(text, 60)
    assert all(len(p) <= 60 for p in parts)
    assert " ".join(parts).split() == text.split()


def test_plan_beats_parses_model_json(monkeypatch):
    reply = {"choices": [{"message": {"content": 'Here you go: [{"text": "[LAUGH] Hi there."}, {"text": "Second beat."}]'}}]}
    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(payload=reply))
    beats = sarvam_client.plan_beats("some script", "hi-IN")
    assert [b["text"] for b in beats] == ["[LAUGH] Hi there.", "Second beat."]


def test_plan_beats_falls_back_when_reply_is_not_json(monkeypatch):
    reply = {"choices": [{"message": {"content": "sorry, no json here"}}]}
    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(payload=reply))
    beats = sarvam_client.plan_beats("Ek chhota script.", "hi-IN")
    assert beats == [{"text": "Ek chhota script."}]


def test_synthesize_writes_audio_and_caches(monkeypatch):
    calls = {"n": 0}

    def fake_post(*a, **k):
        calls["n"] += 1
        return FakeResp(payload={"audios": [base64.b64encode(b"RIFFfake").decode()]})

    monkeypatch.setattr(sarvam_client.httpx, "post", fake_post)
    p1, cached1 = sarvam_client.synthesize("नमस्ते", "hi-IN", "")
    p2, cached2 = sarvam_client.synthesize("नमस्ते", "hi-IN", "")
    assert p1 == p2 and p1.read_bytes() == b"RIFFfake"
    assert (cached1, cached2) == (False, True)
    assert calls["n"] == 1


def test_synthesize_rejects_text_over_limit(monkeypatch):
    with pytest.raises(sarvam_client.SarvamError):
        sarvam_client.synthesize("x" * 61, "hi-IN")

def test_parse_lrc_and_search(monkeypatch):
    import songs
    lines = songs.parse_lrc("[00:12.50] first line\n[01:05.00] second line\n[ar: someone]")
    assert lines == [{"time": 12.5, "text": "first line"}, {"time": 65.0, "text": "second line"}]

    class R:
        status_code = 200
        def json(self): return [{"id": 1, "trackName": "T", "artistName": "A", "duration": 200,
                                 "syncedLyrics": "[00:01.00] hi"}]
    monkeypatch.setattr(songs.httpx, "get", lambda *a, **k: R())
    hits = songs.search("T")
    assert hits[0]["title"] == "T"
    assert songs.pick_best(hits)["syncedLyrics"] == "[00:01.00] hi"

def test_synthesize_surfaces_api_error(monkeypatch):
    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(status=400, text="bad model id"))
    with pytest.raises(sarvam_client.SarvamError) as e:
        sarvam_client.synthesize("hello", "en-IN")
    assert "400" in str(e.value) and "bad model id" in str(e.value)


def test_end_to_end_plan_render_flag_report(monkeypatch, tmp_path):
    import app as app_module
    import report
    import store

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(store, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "CLIPS", tmp_path / "data" / "clips.jsonl")
    monkeypatch.setattr(store, "FLAGS", tmp_path / "data" / "flags.jsonl")
    monkeypatch.setattr(store, "VOTES", tmp_path / "data" / "atlas_votes.jsonl")
    monkeypatch.setattr(report, "ATLAS", tmp_path / "atlas.json")
    monkeypatch.setattr(app_module, "BASE", tmp_path)
    monkeypatch.setattr(sarvam_client, "MAX_CHARS", 60)
    monkeypatch.setattr(app_module.sarvam_client, "MAX_CHARS", 60)

    audio = tmp_path / "media" / "x.wav"
    audio.parent.mkdir(parents=True, exist_ok=True)
    audio.write_bytes(b"RIFFfake")
    monkeypatch.setattr(sarvam_client, "synthesize", lambda text, lang, speaker="": (audio, False))

    client = TestClient(app_module.app)
    r = client.post("/api/render", json={"beats": [{"text": "[LAUGH] नमस्ते दोस्तों"}], "language_code": "hi-IN"})
    assert r.status_code == 200, r.text
    clip = r.json()["clips"][0]
    assert clip["audio_file"].startswith("/media/")

    r = client.post("/api/flag", json={"clip_id": clip["id"], "issue": "tag leaked into speech", "note": "LAUGH was read out"})
    assert r.status_code == 200
    r = client.post("/api/flag", json={"clip_id": "nope", "issue": "other"})
    assert r.status_code == 404

    r = client.get("/api/report")
    md = r.json()["markdown"]
    assert "tag leaked into speech" in md
    assert "LAUGH was read out" in md
    assert "api-subscription-key: $SARVAM_API_KEY" in md
    assert "test-key" not in md  # the key never leaks into the report
