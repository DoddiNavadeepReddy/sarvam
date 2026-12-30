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
    assert client.post("/api/feedback", data={"category": "general", "message": "     "}).status_code == 422
    assert client.post("/api/feedback", data={"category": "", "message": "Valid feedback message"}).status_code == 400
    assert client.post("/api/flag", json={"clip_id": clip["id"], "issue": "other", "note": "n" * 2001}).status_code == 422
    assert client.get("/api/report").status_code == 404
    assert client.get("/feedback.md").status_code == 404


def test_plan_beats_edge_cases_and_validation(monkeypatch):
    import app as app_module

    # Oversized unbreakable word + Indic double danda + Urdu punctuation
    parts = sarvam_client._split_long("क" * 125, 60)
    assert [len(p) for p in parts] == [60, 60, 5]
    shloka = "यह पहला श्लोक है॥ यह दूसरा श्लोक है॥"
    assert len(sarvam_client._split_long(shloka, 22)) == 2
    urdu = "یہ پہلا جملہ ہے ۔ یہ دوسرا جملہ ہے؟"
    assert len(sarvam_client._split_long(urdu, 20)) == 2

    # Prose containing [LAUGH] / [SIGH] around JSON array
    reply_tags = {"choices": [{"message": {"content": 'Added [LAUGH] tag: [{"text": "[LAUGH] Hello"}] Consider [SIGH] too.'}}]}
    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(payload=reply_tags))
    assert sarvam_client.plan_beats("Hello", "hi-IN") == [{"text": "[LAUGH] Hello"}]

    # {"text": null} falls back to user script rather than "None"
    reply_null = {"choices": [{"message": {"content": '[{"text": null}]'}}]}
    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(payload=reply_null))
    assert sarvam_client.plan_beats("Actual script.", "hi-IN") == [{"text": "Actual script."}]

    # content: None and choices: [] fall back cleanly instead of 500
    for payload in ({"choices": [{"message": {"content": None}}]}, {"choices": []}):
        monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(payload=payload))
        assert sarvam_client.plan_beats("Fallback text.", "hi-IN") == [{"text": "Fallback text."}]

    # Transport error and non-JSON 200 raise SarvamError -> HTTP 502
    client = TestClient(app_module.app)
    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(sarvam_client.httpx.ReadTimeout("timeout")))
    assert client.post("/api/plan", json={"script": "Hello", "language_code": "hi-IN"}).status_code == 502

    class BadJsonResp(FakeResp):
        def json(self):
            raise ValueError("bad json")

    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: BadJsonResp(status=200, text="<html>err</html>"))
    assert client.post("/api/plan", json={"script": "Hello", "language_code": "hi-IN"}).status_code == 502

    # Invalid splitter and whitespace-only script return 422
    assert client.post("/api/plan", json={"script": "Hello", "language_code": "hi-IN", "splitter": "invalid"}).status_code == 422
    assert client.post("/api/plan", json={"script": "   \n\t ", "language_code": "hi-IN"}).status_code == 422


def test_synthesize_and_render_edge_cases(monkeypatch, tmp_path):
    import app as app_module
    import store
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setattr(store, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "CLIPS", tmp_path / "data" / "clips.jsonl")
    monkeypatch.setattr(app_module, "MEDIA", tmp_path / "media")

    # Cache key must not collide across delimiter boundaries
    assert sarvam_client.cache_key("b|c", "hi-IN", "a") != sarvam_client.cache_key("c", "hi-IN", "a|b")

    # Corrupt cache file is refreshed instead of served
    corrupt = tmp_path / "media" / f"{sarvam_client.cache_key('fresh', 'hi-IN', '')}.wav"
    corrupt.parent.mkdir(parents=True, exist_ok=True)
    corrupt.write_bytes(b"NOT_A_WAV_FILE")
    monkeypatch.setattr(
        sarvam_client.httpx,
        "post",
        lambda *a, **k: FakeResp(payload={"audios": [base64.b64encode(b"RIFFgood").decode()]}),
    )
    path, cached = sarvam_client.synthesize("fresh", "hi-IN")
    assert cached is False and path.read_bytes() == b"RIFFgood"

    # Concurrent synthesize calls for the same uncached beat only call upstream once
    calls = {"n": 0}

    def counting_post(*a, **k):
        calls["n"] += 1
        return FakeResp(payload={"audios": [base64.b64encode(b"RIFFconcurrent").decode()]})

    monkeypatch.setattr(sarvam_client.httpx, "post", counting_post)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: sarvam_client.synthesize("race beat", "hi-IN"), range(4)))
    assert calls["n"] == 1
    assert all(r[0].read_bytes() == b"RIFFconcurrent" for r in results)

    # Empty, whitespace, invalid base64, malformed payloads, and network errors raise SarvamError -> 502
    client = TestClient(app_module.app)
    for bad_payload in (
        {"audios": [""]},
        {"audios": ["   \n "]},
        {"audios": ["!!!not_base64!!!"]},
        {"audios": [12345]},
        {"audios": {"0": "QUJD"}},
    ):
        monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(payload=bad_payload))
        assert client.post("/api/render", json={"beats": [{"text": "bad"}], "language_code": "hi-IN"}).status_code == 502

    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(sarvam_client.httpx.ReadTimeout("slow")))
    assert client.post("/api/render", json={"beats": [{"text": "timeout"}], "language_code": "hi-IN"}).status_code == 502

    # Whitespace-only beat -> 422; oversized beat -> 400 (not 502)
    assert client.post("/api/render", json={"beats": [{"text": "   "}], "language_code": "hi-IN"}).status_code == 422
    assert client.post("/api/render", json={"beats": [{"text": "x" * 61}], "language_code": "hi-IN"}).status_code == 400

    # Multi-beat render does not leak beat 1 into clips.jsonl if beat 2 fails
    calls["n"] = 0

    def fail_second(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeResp(payload={"audios": [base64.b64encode(b"RIFFfirst").decode()]})
        return FakeResp(status=500, text="boom")

    monkeypatch.setattr(sarvam_client.httpx, "post", fail_second)
    assert client.post("/api/render", json={"beats": [{"text": "one"}, {"text": "two"}], "language_code": "hi-IN"}).status_code == 502
    assert store.list_clips() == []


def test_indic_word_matching_and_roundtrip_edge_cases(monkeypatch, tmp_path):
    import app as app_module
    import store

    monkeypatch.setattr(store, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "CLIPS", tmp_path / "data" / "clips.jsonl")
    monkeypatch.setattr(app_module, "MEDIA", tmp_path / "media")

    # Indic danda/double-danda stripped; NFC/NFD & ZWJ normalized; Arabic/Meetei vowel marks kept
    assert sarvam_client.words("नमस्ते! हिंदी। తెలుగు, தமிழ்!") == ["नमस्ते", "हिंदी", "తెలుగు", "தமிழ்"]
    assert sarvam_client.missing_words("मैंने काम पूरा कर लिया।", "मैंने काम पूरा कर लिया") == []
    assert sarvam_client.words("स\u0921\u093cक") == sarvam_client.words("\u0938\u095c\u0915")
    assert sarvam_client.words("क\u094d\u200cष") == ["क्ष"]
    assert len(sarvam_client.words("اُردُو زَبان")) == 2

    # Parametrized/self-closing tags stripped; repetition counts & tag leakage caught
    assert sarvam_client.words('[PAUSE 1s] <break time="500ms"/> नमस्ते') == ["नमस्ते"]
    assert sarvam_client.missing_words("हाँ हाँ ठीक है", "हाँ ठीक है") == ["हाँ"]
    assert sarvam_client.match_ratio("हाँ हाँ ठीक है", "हाँ ठीक है") == 0.75
    assert sarvam_client.match_ratio("[LAUGH] नमस्ते", "laugh नमस्ते") == 0.0

    # Roundtrip handles SARVAM_CACHE_DIR, null transcript, bad payloads, timeouts, and directory audio_file
    audio = tmp_path / "cache" / "sample.wav"
    audio.parent.mkdir(parents=True, exist_ok=True)
    audio.write_bytes(b"RIFFfake")
    monkeypatch.setattr(sarvam_client, "CACHE_DIR", tmp_path / "cache")

    clip = store.add_clip("नमस्ते दोस्तों।", "hi-IN", "", "test-model", "/media/sample.wav")
    client = TestClient(app_module.app)

    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(payload={"transcript": None}))
    r = client.post("/api/roundtrip", json={"clip_id": clip["id"]})
    assert r.status_code == 200 and r.json()["transcript"] == "" and r.json()["match"] == 0.0

    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(payload=["unexpected"]))
    assert client.post("/api/roundtrip", json={"clip_id": clip["id"]}).status_code == 502

    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(sarvam_client.httpx.ReadTimeout("slow")))
    assert client.post("/api/roundtrip", json={"clip_id": clip["id"]}).status_code == 502

    dir_clip = store.add_clip("bad path", "hi-IN", "", "test-model", "/media/")
    assert client.post("/api/roundtrip", json={"clip_id": dir_clip["id"]}).status_code == 404


def test_translate_edge_cases_and_validation(monkeypatch):
    import app as app_module

    # Empty, whitespace, and same-language pairs rejected locally without calling upstream
    with pytest.raises(ValueError):
        sarvam_client.translate_text("", "hi-IN", "en-IN")
    with pytest.raises(ValueError):
        sarvam_client.translate_text("   \n ", "hi-IN", "en-IN")
    with pytest.raises(ValueError):
        sarvam_client.translate_text("hello", "hi-IN", "hi-IN")

    client = TestClient(app_module.app)
    assert client.post("/api/translate", json={"text": "   ", "target_language_code": "hi-IN"}).status_code == 422
    assert client.post("/api/translate", json={"text": "hello", "source_language_code": "en-IN", "target_language_code": "en-IN"}).status_code == 400

    # Upstream non-JSON, 3xx, non-dict, null/empty translated_text, and timeouts all return 502 (not 400/500/200)
    class NonJsonResp(FakeResp):
        def json(self):
            raise ValueError("not json")

    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: NonJsonResp(status=200, text="<html>oops</html>"))
    assert client.post("/api/translate", json={"text": "hello", "target_language_code": "hi-IN"}).status_code == 502

    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(status=302, text=""))
    assert client.post("/api/translate", json={"text": "hello", "target_language_code": "hi-IN"}).status_code == 502

    for bad in (["x"], {}, {"translated_text": None}, {"translated_text": "   "}):
        monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(payload=bad))
        assert client.post("/api/translate", json={"text": "hello", "target_language_code": "hi-IN"}).status_code == 502

    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(sarvam_client.httpx.ReadTimeout("timeout")))
    assert client.post("/api/translate", json={"text": "hello", "target_language_code": "hi-IN"}).status_code == 502


def test_dictate_upload_security_and_validation(monkeypatch, tmp_path):
    import app as app_module

    monkeypatch.setattr(app_module, "MEDIA", tmp_path / "media")
    monkeypatch.setattr(app_module, "UPLOADS", tmp_path / "media" / "uploads")
    client = TestClient(app_module.app)

    # Empty file, non-wav extension, spoofed bytes, invalid language_code all rejected locally
    assert client.post("/api/dictate", files={"file": ("empty.wav", b"", "audio/wav")}).status_code == 400
    assert client.post("/api/dictate", files={"file": ("bad.txt", b"RIFF\x00\x00\x00\x00WAVE", "text/plain")}).status_code == 400
    assert client.post("/api/dictate", files={"file": ("spoof.wav", b"<html>not wav</html>", "audio/wav")}).status_code == 400
    assert client.post(
        "/api/dictate",
        files={"file": ("good.wav", b"RIFF\x24\x00\x00\x00WAVEfmt ", "audio/wav")},
        data={"language_code": "fr-FR"},
    ).status_code == 400

    # Oversized upload rejected with 413
    monkeypatch.setattr(app_module, "MAX_UPLOAD_BYTES", 16)
    assert client.post(
        "/api/dictate",
        files={"file": ("big.wav", b"RIFF\x24\x00\x00\x00WAVE" + b"0" * 16, "audio/wav")},
    ).status_code == 413
    monkeypatch.setattr(app_module, "MAX_UPLOAD_BYTES", 25 * 1024 * 1024)

    # Missing transcript key raises SarvamError -> 502 and temp upload is cleaned up
    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(payload={"ok": True}))
    r = client.post(
        "/api/dictate",
        files={"file": ("../../evil.wav", b"RIFF\x24\x00\x00\x00WAVEfmt ", "audio/wav")},
        data={"language_code": "hi-IN"},
    )
    assert r.status_code == 502
    assert list((tmp_path / "media" / "uploads").glob("*")) == []

    # Valid WAV upload succeeds and cleans up temp file
    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(payload={"transcript": "नमस्ते"}))
    r = client.post(
        "/api/dictate",
        files={"file": ("note.wav", b"RIFF\x24\x00\x00\x00WAVEfmt ", "audio/wav")},
        data={"language_code": "auto"},
    )
    assert r.status_code == 200 and r.json()["text"] == "नमस्ते"
    assert list((tmp_path / "media" / "uploads").glob("*")) == []


def test_document_ai_validation_polling_and_zip_handling(monkeypatch, tmp_path):
    import io
    import zipfile
    import app as app_module

    monkeypatch.setattr(app_module, "MEDIA", tmp_path / "media")
    monkeypatch.setattr(app_module, "UPLOADS", tmp_path / "media" / "uploads")
    client = TestClient(app_module.app)

    # Rejects .wav, spoofed bytes, and invalid language locally
    assert client.post("/api/document", files={"file": ("voice.wav", b"RIFF\x24\x00\x00\x00WAVEfmt ", "audio/wav")}).status_code == 400
    assert client.post("/api/document", files={"file": ("bad.pdf", b"<html>nope</html>", "application/pdf")}).status_code == 400
    assert client.post(
        "/api/document",
        files={"file": ("doc.pdf", b"%PDF-1.4 sample", "application/pdf")},
        data={"language": "auto"},
    ).status_code == 400

    # Happy path: prefers .md over .txt, forwards image/png MIME for PNGs, cleans temp file
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.txt", "metadata")
        zf.writestr("page_1.md", "# नमस्ते\n\nपहला संवाद।")
    zip_bytes = buf.getvalue()

    seen_files = []

    def fake_post(url, **kwargs):
        seen_files.append(kwargs.get("files"))
        return FakeResp(payload={"job_id": "job-1"})

    def fake_get(url, **kwargs):
        if url.endswith("/status"):
            return FakeResp(payload={"status": "partially_completed"})
        if url.endswith("/download-url"):
            return FakeResp(payload={"data": {"url": "https://cdn.example/out.zip"}})
        resp = FakeResp(status=200)
        resp.content = zip_bytes
        return resp

    monkeypatch.setattr(sarvam_client.httpx, "post", fake_post)
    monkeypatch.setattr(sarvam_client.httpx, "get", fake_get)
    r = client.post(
        "/api/document",
        files={"file": ("scan.png", b"\x89PNG\r\n\x1a\npngdata", "image/png")},
        data={"language": "hi-IN"},
    )
    assert r.status_code == 200
    assert r.json()["text"] == "# नमस्ते\n\nपहला संवाद।"
    assert seen_files[0]["file"][2] == "image/png"
    assert list((tmp_path / "media" / "uploads").glob("*")) == []

    # Corrupt ZIP, non-ZIP 302/HTML, missing job_id, and timeout all return 502 cleanly
    def bad_zip_get(url, **kwargs):
        if url.endswith("/status"):
            return FakeResp(payload={"status": "completed"})
        if url.endswith("/download-url"):
            return FakeResp(payload={"url": "https://cdn.example/bad.zip"})
        resp = FakeResp(status=200)
        resp.content = b"NOT_A_ZIP"
        return resp

    monkeypatch.setattr(sarvam_client.httpx, "get", bad_zip_get)
    assert client.post("/api/document", files={"file": ("doc.pdf", b"%PDF-1.4", "application/pdf")}).status_code == 502

    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(payload={}))
    assert client.post("/api/document", files={"file": ("doc.pdf", b"%PDF-1.4", "application/pdf")}).status_code == 502

    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(sarvam_client.httpx.ReadTimeout("slow")))
    assert client.post("/api/document", files={"file": ("doc.pdf", b"%PDF-1.4", "application/pdf")}).status_code == 502


def test_prism_tag_decisions_and_validation(monkeypatch):
    import app as app_module

    client = TestClient(app_module.app)

    assert client.post("/api/prism", json={"text": "   \n\t "}).status_code == 422
    assert client.post("/api/prism", json={"text": "x" * 2001}).status_code == 422

    monkeypatch.setattr(sarvam_client, "TAGS", [])
    assert client.post("/api/prism", json={"text": "Hello world"}).status_code == 502
    monkeypatch.setattr(sarvam_client, "TAGS", ["[LAUGH]", "[SIGH]"])

    monkeypatch.setattr(
        sarvam_client.httpx,
        "post",
        lambda *a, **k: FakeResp(payload={"answers": {"tag": {"choice": "[LAUGH]", "confidence": 0.92}}}),
    )
    r = client.post("/api/prism", json={"text": "Haha, that worked!"})
    assert r.status_code == 200 and r.json() == {"tag": "[LAUGH]", "confidence": 0.92}

    for bad in (
        ["not-a-dict"],
        {},
        {"answers": None},
        {"answers": {"tag": None}},
        {"answers": {"tag": {"choice": "[BOGUS]", "confidence": 0.5}}},
        {"answers": {"tag": {"choice": "[LAUGH]", "confidence": None}}},
        {"answers": {"tag": {"choice": "[LAUGH]", "confidence": 85}}},
        {"answers": {"tag": {"choice": "[LAUGH]", "confidence": -0.2}}},
        {"answers": {"tag": {"choice": "[LAUGH]", "confidence": True}}},
    ):
        monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: FakeResp(payload=bad))
        assert client.post("/api/prism", json={"text": "Hello"}).status_code == 502

    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(sarvam_client.httpx.ReadTimeout("slow")))
    assert client.post("/api/prism", json={"text": "Hello"}).status_code == 502


def test_media_security_traversal_uploads_and_malformed_atlas(monkeypatch, tmp_path):
    import app as app_module

    media = tmp_path / "media"
    ws_b = "b" * 32
    ws_b_dir = media / "workspaces" / ws_b
    (ws_b_dir / "uploads").mkdir(parents=True)
    (media / "uploads").mkdir(parents=True)
    (media / "guest.wav").write_bytes(b"RIFFguest")
    (media / "page.html").write_text("<script>alert(1)</script>", encoding="utf-8")
    (media / "uploads" / "temp.wav").write_bytes(b"RIFFtmp")
    (ws_b_dir / "b.wav").write_bytes(b"RIFFpriv")
    (ws_b_dir / "uploads" / "b_tmp.wav").write_bytes(b"RIFFprivtmp")

    monkeypatch.setattr(app_module, "BASE", tmp_path)
    monkeypatch.setattr(app_module, "MEDIA", media)
    monkeypatch.setattr(sarvam_client, "CACHE_DIR", media)

    # Corrupt atlas.json must not break media endpoint
    (tmp_path / "atlas.json").write_text("{corrupt json", encoding="utf-8")

    client = TestClient(app_module.app)
    assert client.get("/media/guest.wav").status_code == 200
    assert client.get("/media/guest.wav").headers["x-content-type-options"] == "nosniff"
    assert client.get("/media/page.html").status_code == 404
    assert client.get("/media/uploads/temp.wav").status_code == 404
    assert client.get(f"/media/workspaces/{ws_b}/b.wav").status_code == 404
    assert client.get(f"/media/workspaces./{ws_b}/b.wav").status_code == 404
    assert client.get(f"/media/workspaces /{ws_b}/b.wav").status_code == 404
    assert client.get(f"/media/C:workspaces/{ws_b}/b.wav").status_code == 404
    assert app_module._resolve_media_path(f"C:workspaces/{ws_b}/b.wav", None) is None
    assert app_module._resolve_media_path(f"workspaces./{ws_b}/b.wav", None) is None

    # Stale cookie fails closed with 401
    client.cookies.set(app_module.SESSION_COOKIE, "bad-token")
    assert client.get("/media/guest.wav").status_code == 401


def test_atlas_api_validation_resilience_and_generation(monkeypatch, tmp_path):
    import app as app_module
    import atlas
    import store

    monkeypatch.setattr(app_module, "BASE", tmp_path)
    monkeypatch.setattr(store, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(store, "VOTES", tmp_path / "data" / "atlas_votes.jsonl")

    client = TestClient(app_module.app)

    # Corrupt atlas.json does not crash GET /api/atlas and rejects votes
    (tmp_path / "atlas.json").write_text("{corrupt", encoding="utf-8")
    r = client.get("/api/atlas")
    assert r.status_code == 200 and r.json() == {"entries": [], "votes": {}}
    assert client.post("/api/atlas/vote", json={"entry_id": "en-IN-laugh", "verdict": "ok"}).status_code == 404

    # Valid atlas.json + malformed vote rows handled safely; unknown/blank entry_id rejected
    entries = [{"id": "en-IN-laugh", "language_code": "en-IN", "tag": "[LAUGH]", "text": "[LAUGH] Hi", "audio_file": "/media/a.wav"}]
    (tmp_path / "atlas.json").write_text(json.dumps(entries), encoding="utf-8")
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / "atlas_votes.jsonl").write_text(
        '{"entry_id": ["bad"], "verdict": "ok"}\n{"entry_id": "en-IN-laugh", "verdict": "ok"}\n',
        encoding="utf-8",
    )
    res = client.get("/api/atlas")
    assert res.status_code == 200 and res.json()["votes"] == {"en-IN-laugh": {"ok": 1}}

    assert client.post("/api/atlas/vote", json={"entry_id": "   ", "verdict": "ok"}).status_code == 422
    assert client.post("/api/atlas/vote", json={"entry_id": "nope", "verdict": "ok"}).status_code == 404
    assert client.post("/api/atlas/vote", json={"entry_id": "en-IN-laugh", "verdict": "bad"}).status_code == 400
    assert client.post("/api/atlas/vote", json={"entry_id": "en-IN-laugh", "verdict": "leaked"}).status_code == 200

    # Stale session cookie returns 401 on GET /api/atlas too
    client.cookies.set(app_module.SESSION_COOKIE, "stale-token")
    assert client.get("/api/atlas").status_code == 401

    # atlas.py generates unique IDs and does not clobber existing atlas.json when all synthesize calls fail
    atlas_target = tmp_path / "gen_atlas.json"
    atlas_target.write_text('[{"id": "keep"}]', encoding="utf-8")
    monkeypatch.setattr(atlas, "ATLAS_FILE", atlas_target)
    monkeypatch.setattr(sarvam_client, "TAGS", ["[LAUGH]", "<LAUGH>"])
    monkeypatch.setattr(sarvam_client, "synthesize", lambda *a, **k: (_ for _ in ()).throw(sarvam_client.SarvamError("down")))
    assert atlas.main() == 1
    assert atlas_target.read_text(encoding="utf-8") == '[{"id": "keep"}]'
    seen = set()
    id1 = atlas._entry_id("en-IN", "[LAUGH]", seen)
    id2 = atlas._entry_id("en-IN", "<LAUGH>", seen)
    assert id1 != id2 and " " not in id1 and "<" not in id2


def test_song_mode_lrc_edge_cases_and_validation(monkeypatch):
    import app as app_module
    import songs

    # Multi-timestamp, BOM, comma decimals, and sorting
    parsed = songs.parse_lrc("\ufeff[00:30,50] second\n[00:10.00][00:20.00] chorus\n[00:40.00]   ")
    assert parsed == [
        {"time": 10.0, "text": "chorus"},
        {"time": 20.0, "text": "chorus"},
        {"time": 30.5, "text": "second"},
    ]
    assert songs.pick_best([{"syncedLyrics": "[ar: X]\n[00:01.00]   "}, {"syncedLyrics": "[00:01.00] valid"}])["syncedLyrics"] == "[00:01.00] valid"

    client = TestClient(app_module.app)

    # Whitespace search -> 422; LRCLIB errors/non-list/timeouts -> 502
    assert client.post("/api/song/search", json={"q": "   "}).status_code == 422
    monkeypatch.setattr(songs.httpx, "get", lambda *a, **k: FakeResp(payload={"error": "bad"}))
    assert client.post("/api/song/search", json={"q": "hello"}).status_code == 502
    monkeypatch.setattr(songs.httpx, "get", lambda *a, **k: (_ for _ in ()).throw(songs.httpx.ReadTimeout("slow")))
    assert client.post("/api/song/search", json={"q": "hello"}).status_code == 502

    # SongLinesIn & SongRenderIn validation before upstream calls
    monkeypatch.setattr(sarvam_client.httpx, "post", lambda *a, **k: pytest.fail("must validate before calling Sarvam"))
    assert client.post("/api/song/lines", json={"lines": [], "target_language_code": "hi-IN"}).status_code == 422
    assert client.post("/api/song/lines", json={"lines": [{"time": 1.0}], "target_language_code": "hi-IN"}).status_code == 422
    assert client.post("/api/song/lines", json={"lines": [{"time": -1, "text": "hi"}], "target_language_code": "hi-IN"}).status_code == 422
    assert client.post("/api/song/lines", json={"lines": [{"time": 1.0, "text": "hi"}], "source_language_code": "hi-IN", "target_language_code": "hi-IN"}).status_code == 400
    assert client.post("/api/song/render", json={"lines": [{"time": 1.0, "text": "x" * 61}], "language_code": "hi-IN"}).status_code == 400
    assert client.post("/api/song/render", json={"lines": [{"time": 1.0, "text": "   "}], "language_code": "hi-IN"}).status_code == 422
