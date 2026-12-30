import pytest

import report
import store


def test_local_report_contains_only_the_selected_workspace(monkeypatch, tmp_path):
    data = tmp_path / "data"
    monkeypatch.setattr(store, "DATA_DIR", data)
    monkeypatch.setattr(store, "CLIPS", data / "clips.jsonl")
    monkeypatch.setattr(store, "FLAGS", data / "flags.jsonl")
    monkeypatch.setattr(store, "VOTES", data / "atlas_votes.jsonl")
    monkeypatch.setattr(report, "ATLAS", tmp_path / "atlas.json")
    own_workspace = "a" * 32
    other_workspace = "b" * 32

    own_clip = store.add_clip("my private script", "en-IN", "", "model", "/media/own.wav", own_workspace)
    other_clip = store.add_clip("someone else's script", "en-IN", "", "model", "/media/other.wav", other_workspace)
    store.add_flag(own_clip["id"], "other", "my private note", own_workspace)
    store.add_flag(other_clip["id"], "other", "someone else's note", other_workspace)

    markdown = report.build_markdown(own_workspace)
    assert "my private script" in markdown
    assert "my private note" in markdown
    assert "someone else's script" not in markdown
    assert "someone else's note" not in markdown

    with pytest.raises(ValueError):
        report.build_markdown("guest")
    with pytest.raises(ValueError):
        report.build_markdown(None)  # type: ignore[arg-type]


def test_report_escapes_markdown_and_curl_and_store_concurrent_writes(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    data = tmp_path / "data"
    monkeypatch.setattr(store, "DATA_DIR", data)
    monkeypatch.setattr(store, "CLIPS", data / "clips.jsonl")
    monkeypatch.setattr(store, "FLAGS", data / "flags.jsonl")
    monkeypatch.setattr(store, "VOTES", data / "atlas_votes.jsonl")
    monkeypatch.setattr(report, "BASE", tmp_path)
    monkeypatch.setattr(report, "ATLAS", tmp_path / "atlas.json")
    (tmp_path / "atlas.json").write_text("{corrupt", encoding="utf-8")

    ws = "c" * 32
    clip = store.add_clip(
        "It's `broken`\n# Heading | col",
        "hi-IN",
        "spk`\n# Bad",
        "model",
        "/media/c.wav",
        ws,
    )
    store.add_flag(
        clip["id"],
        "other",
        "heard\n\n## Forged\n![img](https://evil.test) <script>alert(1)</script>",
        ws,
    )
    store.add_roundtrip(clip["id"], "heard\n# Injected", 0.5, ["`bad`"], ws)

    md = report.build_markdown(ws)
    assert "\n## Forged" not in md
    assert "\n# Heading" not in md
    assert "<script>" not in md
    assert "It'\\''s" in md

    out_file = tmp_path / "custom.md"
    report.write_feedback(ws, out_file)
    assert out_file.is_file()

    # Concurrent appends do not drop rows
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: store.add_flag(clip["id"], "other", f"note-{i}", ws), range(40)))
    assert len(store.list_flags(ws)) == 41
