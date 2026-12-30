import sqlite3

import pytest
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


def test_auth_hardening_email_concurrent_register_and_corrupt_hashes(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    _use_temporary_storage(monkeypatch, tmp_path)
    import app as app_module

    client = TestClient(app_module.app)

    # Invalid emails and blank passwords rejected cleanly
    for bad_email in ("user name@example.com", "a@.", "a@.com", "a@b.", "a@b..c", "a@b", "user\n@example.com"):
        assert client.post("/api/auth/register", json={"email": bad_email, "password": "valid password 1"}).status_code == 400
    assert client.post("/api/auth/register", json={"email": "ok@example.com", "password": " " * 10}).status_code == 400

    # Concurrent registration for the same email produces 400, never 500 IntegrityError
    def attempt(_):
        return TestClient(app_module.app).post(
            "/api/auth/register",
            json={"email": "race@example.com", "password": "valid password 1"},
        ).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(attempt, range(4)))
    assert statuses.count(200) == 1 and all(s in (200, 400) for s in statuses)

    # Corrupt password_hash in DB fails closed with 401 instead of 500
    from contextlib import closing
    with closing(sqlite3.connect(auth.DB_PATH)) as db, db:
        db.execute("UPDATE users SET password_hash = 'corrupt_no_colon' WHERE email = 'race@example.com'")
    assert client.post("/api/auth/login", json={"email": "race@example.com", "password": "valid password 1"}).status_code == 401

    # Deleting DB at runtime recreates schema seamlessly
    auth.DB_PATH.unlink()
    assert client.get("/api/auth/me").status_code == 200


def test_stale_cookie_does_not_fall_back_to_guest_and_workspace_validation(monkeypatch, tmp_path):
    _use_temporary_storage(monkeypatch, tmp_path)
    import app as app_module

    client = TestClient(app_module.app)
    client.cookies.set(app_module.SESSION_COOKIE, "stale-or-forged-token")

    # Mutating workspace-scoped endpoint refuses expired/forged cookie with 401 instead of writing to Guest
    r = client.post("/api/feedback", data={"category": "general", "message": "Should not leak to guest"})
    assert r.status_code == 401
    assert store.list_feedback() == []

    # /api/auth/me clears dead cookie and reports guest
    me = client.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["authenticated"] is False


def test_auth_endpoints_accept_form_encoded_fallback(monkeypatch, tmp_path):
    _use_temporary_storage(monkeypatch, tmp_path)
    import app as app_module

    client = TestClient(app_module.app)
    reg = client.post(
        "/api/auth/register",
        data={"email": "form@example.com", "password": "valid password 1"},
    )
    assert reg.status_code == 200
    assert reg.json()["user"]["email"] == "form@example.com"

    client.cookies.clear()
    login_resp = client.post(
        "/api/auth/login",
        data={"email": "form@example.com", "password": "valid password 1"},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["user"]["email"] == "form@example.com"


    # Numeric/invalid workspace IDs rejected cleanly by store._workspace_path
    with pytest.raises(ValueError):
        store._workspace_path(store.CLIPS, 123)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        store._workspace_path(store.CLIPS, "../escape")

    # Team creation rejects control chars and activate returns role
    client.post("/api/auth/register", json={"email": "team@example.com", "password": "valid password 1"})
    assert client.post("/api/workspaces", json={"name": "Bad\nTeam"}).status_code == 400
    created = client.post("/api/workspaces", json={"name": "Alpha Team"})
    assert created.status_code == 200
    ws_id = created.json()["workspace"]["id"]
    activated = client.post("/api/workspaces/activate", json={"workspace_id": ws_id})
    assert activated.status_code == 200 and activated.json()["workspace"]["role"] == "owner"
