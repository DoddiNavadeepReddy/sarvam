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
