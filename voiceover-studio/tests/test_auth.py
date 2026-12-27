import sqlite3

from fastapi.testclient import TestClient

import auth
import store


def _use_temporary_storage(monkeypatch, tmp_path):
    data = tmp_path / "data"
    monkeypatch.setattr(auth, "DB_PATH", data / "auth.sqlite3")
    monkeypatch.setattr(store, "DATA_DIR", data)
    monkeypatch.setattr(store, "CLIPS", data / "clips.jsonl")
    monkeypatch.setattr(store, "FLAGS", data / "flags.jsonl")
    monkeypatch.setattr(store, "VOTES", data / "atlas_votes.jsonl")
    monkeypatch.setattr(store, "FEEDBACK", data / "feedback.jsonl")


def test_passwords_are_salted_hashed_and_not_logged(monkeypatch, tmp_path, caplog):
    _use_temporary_storage(monkeypatch, tmp_path)
    password = "long enough password"

    auth.register("first@example.com", password)
    auth.register("second@example.com", password)

    with sqlite3.connect(auth.DB_PATH) as db:
        hashes = [row[0] for row in db.execute("SELECT password_hash FROM users")]

    assert len(hashes) == 2
    assert all(password not in password_hash for password_hash in hashes)
    assert hashes[0] != hashes[1]
    assert auth._password_matches(password, hashes[0])
    assert not auth._password_matches("wrong password", hashes[0])
    assert password not in caplog.text


def test_users_cannot_access_another_users_workspace_data(monkeypatch, tmp_path):
    _use_temporary_storage(monkeypatch, tmp_path)
    import app as app_module

    owner_client = TestClient(app_module.app)
    other_client = TestClient(app_module.app)
    owner_client.post(
        "/api/auth/register",
        json={"email": "owner@example.com", "password": "owner password 1"},
    )
    other_client.post(
        "/api/auth/register",
        json={"email": "other@example.com", "password": "other password 1"},
    )

    owner_workspace = owner_client.get("/api/auth/me").json()["workspace"]["id"]
    store.add_clip("private owner clip", "en-IN", "", "model", "/media/private.wav", owner_workspace)
    clip = store.list_clips(owner_workspace)[0]

    response = other_client.post(
        "/api/flag",
        json={"clip_id": clip["id"], "issue": "other"},
    )
    assert response.status_code == 404

    response = other_client.post(
        "/api/workspaces/activate",
        json={"workspace_id": owner_workspace},
    )
    assert response.status_code == 403
    assert store.list_flags(owner_workspace) == []
