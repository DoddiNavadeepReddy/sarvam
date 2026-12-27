"""Offline tests — no API key and no network. Run: pytest -q"""

import base64
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import sarvam_client


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.setenv("SARVAM_TTS_MODEL", "test-model")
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


def test_synthesize_supports_a_workspace_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(
        sarvam_client.httpx,
        "post",
        lambda *a, **k: FakeResp(payload={"audios": [base64.b64encode(b"RIFFfake").decode()]}),
    )
    workspace_cache = tmp_path / "workspace-media"
    audio, cached = sarvam_client.synthesize("नमस्ते", "hi-IN", cache_dir=workspace_cache)
    assert audio.parent == workspace_cache
    assert audio.read_bytes() == b"RIFFfake"
    assert cached is False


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


def test_translate_uses_sarvam_translate_and_exact_language_codes(monkeypatch):
    request = {}

    def fake_post(url, **kwargs):
        request["url"] = url
        request["json"] = kwargs["json"]
        return FakeResp(payload={"translated_text": "translated"})

    monkeypatch.setattr(sarvam_client.httpx, "post", fake_post)
    assert sarvam_client.translate_text("hello", "ur-IN", "en-IN") == "translated"
    assert request["url"].endswith("/translate")
    assert request["json"] == {
        "input": "hello",
        "source_language_code": "en-IN",
        "target_language_code": "ur-IN",
        "model": "sarvam-translate:v1",
        "mode": "formal",
    }


def test_translate_rejects_auto_source_and_oversized_input():
    with pytest.raises(ValueError):
        sarvam_client.translate_text("hello", "hi-IN", "auto")
    with pytest.raises(ValueError):
        sarvam_client.translate_text("x" * 2001, "hi-IN", "en-IN")


def test_dictate_uses_saaras_for_all_languages_and_auto_detection(monkeypatch, tmp_path):
    monkeypatch.setattr(sarvam_client, "STT_MODEL", "saaras:v4")
    audio = tmp_path / "voice.wav"
    audio.write_bytes(b"RIFFfake")
    requests = []

    def fake_post(url, **kwargs):
        requests.append((url, kwargs))
        return FakeResp(payload={"transcript": "recognized words"})

    monkeypatch.setattr(sarvam_client.httpx, "post", fake_post)
    result = sarvam_client.dictate(audio, "as-IN")
    assert result == {"text": "recognized words", "transcript": "recognized words"}
    assert requests[0][0].endswith("/speech-to-text")
    assert requests[0][1]["data"] == {
        "model": "saaras:v4",
        "mode": "transcribe",
        "language_code": "as-IN",
    }

    requests.clear()
    sarvam_client.dictate(audio, "auto")
    assert "language_code" not in requests[0][1]["data"]


def test_language_support_and_voice_allowlist_are_exact():
    assert set(sarvam_client.SUPPORTED_LANGUAGES) == {
        "as-IN", "bn-IN", "brx-IN", "doi-IN", "gu-IN", "hi-IN", "kn-IN",
        "ks-IN", "kok-IN", "mai-IN", "ml-IN", "mni-IN", "mr-IN", "ne-IN",
        "od-IN", "pa-IN", "sa-IN", "sat-IN", "sd-IN", "ta-IN", "te-IN",
        "ur-IN", "en-IN",
    }
    assert sarvam_client.VOICE_LANGUAGES == {
        "bn-IN", "gu-IN", "hi-IN", "kn-IN", "ml-IN", "mr-IN",
        "od-IN", "pa-IN", "ta-IN", "te-IN", "en-IN",
    }
    for page in ("index.html", "songs.html"):
        html = (Path(__file__).parents[1] / "static" / page).read_text(encoding="utf-8")
        assert all(f'value="{code}"' in html for code in sarvam_client.SUPPORTED_LANGUAGES)
        assert "Text only: voice not available yet" in html


def test_non_voice_language_plan_is_local_and_render_is_rejected(monkeypatch):
    import app as app_module

    monkeypatch.setattr(
        app_module.sarvam_client,
        "plan_beats",
        lambda *a, **k: pytest.fail("text-only scripts must not call the voice-model planner"),
    )
    monkeypatch.setattr(app_module.sarvam_client, "MAX_CHARS", 5)
    client = TestClient(app_module.app)
    plan = client.post("/api/plan", json={"script": "one two three", "language_code": "as-IN"})
    assert plan.status_code == 200
    assert plan.json()["beats"] == [{"text": "one"}, {"text": "two"}, {"text": "three"}]

    render = client.post(
        "/api/render",
        json={"beats": [{"text": "hello"}], "language_code": "as-IN"},
    )
    assert render.status_code == 400
    assert render.json()["detail"] == "Text only: voice not available yet."

    song_render = client.post(
        "/api/song/render",
        json={"lines": [{"time": 0, "text": "hello"}], "language_code": "as-IN"},
    )
    assert song_render.status_code == 400
    assert song_render.json()["detail"] == "Text only: voice not available yet."


def test_end_to_end_render_flag_and_private_user_feedback(monkeypatch, tmp_path):
    import app as app_module
    import store

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(store, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "CLIPS", tmp_path / "data" / "clips.jsonl")
    monkeypatch.setattr(store, "FLAGS", tmp_path / "data" / "flags.jsonl")
    monkeypatch.setattr(store, "VOTES", tmp_path / "data" / "atlas_votes.jsonl")
    monkeypatch.setattr(store, "FEEDBACK", tmp_path / "data" / "feedback.jsonl")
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

    r = client.post("/api/feedback", data={"category": "suggestion", "message": "Please add more voices."})
    assert r.status_code == 201
    assert r.text == "Thanks for sharing your feedback."
    assert store.list_feedback()[0]["message"] == "Please add more voices."
    assert client.get("/api/report").status_code == 404
    assert client.get("/feedback.md").status_code == 404
