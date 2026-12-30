"""Local accounts, sessions, and unlimited-membership workspaces."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
import uuid
from typing import Iterator

DB_PATH = Path(os.getenv("SARVAM_AUTH_DB", Path(__file__).parent / "data" / "auth.sqlite3"))
SESSION_DAYS = 30
PASSWORD_ITERATIONS = 310_000
_DUMMY_SALT = b"\x00" * 16
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+$")
_SCHEMA_PATHS: set[str] = set()
_SCHEMA_LOCK = threading.Lock()
_SCHEMA = """
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        email TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        created_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS workspaces (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('personal', 'team')),
        invite_code TEXT UNIQUE,
        created_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS memberships (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
        role TEXT NOT NULL CHECK (role IN ('owner', 'member')),
        created_at INTEGER NOT NULL,
        PRIMARY KEY (user_id, workspace_id)
    );
    CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        active_workspace_id TEXT NOT NULL REFERENCES workspaces(id),
        expires_at INTEGER NOT NULL
    );
    CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires_at);
"""


class AuthError(ValueError):
    pass


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    database_path = DB_PATH.resolve()
    schema_key = str(database_path)
    needs_schema = (
        schema_key not in _SCHEMA_PATHS
        or not database_path.exists()
        or database_path.stat().st_size == 0
    )
    if needs_schema:
        with _SCHEMA_LOCK:
            if (
                schema_key not in _SCHEMA_PATHS
                or not database_path.exists()
                or database_path.stat().st_size == 0
            ):
                database_path.parent.mkdir(parents=True, exist_ok=True)
                setup = sqlite3.connect(database_path, timeout=10)
                try:
                    setup.execute("PRAGMA journal_mode = WAL")
                    setup.executescript(_SCHEMA)
                finally:
                    setup.close()
                _SCHEMA_PATHS.add(schema_key)
    connection = sqlite3.connect(database_path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _password_hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    return f"{salt.hex()}:{digest.hex()}"


def _password_matches(password: str, stored: str) -> bool:
    if not isinstance(stored, str) or ":" not in stored:
        _password_hash(password, _DUMMY_SALT)
        return False
    salt_hex, digest_hex = stored.split(":", 1)
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        _password_hash(password, _DUMMY_SALT)
        return False
    if len(salt) < 16 or len(digest_hex) != 64:
        _password_hash(password, _DUMMY_SALT)
        return False
    actual = _password_hash(password, salt).split(":", 1)[1]
    return hmac.compare_digest(actual, digest_hex)


def _issue_session(db: sqlite3.Connection, user_id: str, workspace_id: str) -> str:
    token = secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO sessions (token_hash, user_id, active_workspace_id, expires_at) VALUES (?, ?, ?, ?)",
        (hashlib.sha256(token.encode()).hexdigest(), user_id, workspace_id, int(time.time()) + SESSION_DAYS * 86400),
    )
    return token


def register(email: str, password: str) -> tuple[str, dict]:
    email = email.strip().lower()
    if (
        len(email) > 254
        or any(ord(c) < 32 or ord(c) == 127 for c in email)
        or not _EMAIL_RE.fullmatch(email)
    ):
        raise AuthError("Enter a valid email address.")
    if len(password) < 10 or len(password) > 1024 or not password.strip():
        raise AuthError("Use a password with 10 to 1024 characters.")

    password_digest = _password_hash(password)
    user_id, workspace_id = uuid.uuid4().hex, uuid.uuid4().hex
    now = int(time.time())
    with _db() as db:
        if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise AuthError("An account with that email already exists.")
        try:
            db.execute(
                "INSERT INTO users (id, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (user_id, email, password_digest, now),
            )
        except sqlite3.IntegrityError as e:
            raise AuthError("An account with that email already exists.") from e
        db.execute(
            "INSERT INTO workspaces (id, name, kind, created_at) VALUES (?, ?, 'personal', ?)",
            (workspace_id, "Personal", now),
        )
        db.execute(
            "INSERT INTO memberships (user_id, workspace_id, role, created_at) VALUES (?, ?, 'owner', ?)",
            (user_id, workspace_id, now),
        )
        token = _issue_session(db, user_id, workspace_id)
    return token, {"id": user_id, "email": email}


def login(email: str, password: str) -> tuple[str, dict]:
    email = email.strip().lower()
    if not email or len(email) > 254 or not password or len(password) > 1024:
        raise AuthError("Email or password is incorrect.")
    with _db() as db:
        row = db.execute("SELECT id, email, password_hash FROM users WHERE email = ?", (email,)).fetchone()
        if not row:
            _password_hash(password, _DUMMY_SALT)
            raise AuthError("Email or password is incorrect.")
        if not _password_matches(password, row["password_hash"]):
            raise AuthError("Email or password is incorrect.")
        workspace = db.execute(
            "SELECT m.workspace_id FROM memberships m "
            "JOIN workspaces w ON w.id = m.workspace_id "
            "WHERE m.user_id = ? "
            "ORDER BY CASE m.role WHEN 'owner' THEN 0 ELSE 1 END, "
            "CASE w.kind WHEN 'personal' THEN 0 ELSE 1 END, m.created_at LIMIT 1",
            (row["id"],),
        ).fetchone()
        if not workspace:
            raise AuthError("No active workspace is available for this account.")
        token = _issue_session(db, row["id"], workspace["workspace_id"])
    return token, {"id": row["id"], "email": row["email"]}


def get_session(token: str | None) -> dict | None:
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with _db() as db:
        row = db.execute(
            "SELECT s.user_id, s.active_workspace_id, s.expires_at, u.email "
            "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
            (token_hash,),
        ).fetchone()
        if not row:
            return None
        if row["expires_at"] <= int(time.time()):
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            return None
        membership = db.execute(
            "SELECT 1 FROM memberships WHERE user_id = ? AND workspace_id = ?",
            (row["user_id"], row["active_workspace_id"]),
        ).fetchone()
        if not membership:
            return None
        workspace = db.execute(
            "SELECT id, name, kind, invite_code FROM workspaces WHERE id = ?",
            (row["active_workspace_id"],),
        ).fetchone()
        return {
            "user": {"id": row["user_id"], "email": row["email"]},
            "workspace": dict(workspace),
        }


def list_workspaces(user_id: str) -> list[dict]:
    with _db() as db:
        rows = db.execute(
            "SELECT w.id, w.name, w.kind, w.invite_code, m.role "
            "FROM workspaces w JOIN memberships m ON m.workspace_id = w.id "
            "WHERE m.user_id = ? ORDER BY w.kind, w.name",
            (user_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def create_team(user_id: str, name: str) -> dict:
    name = name.strip()
    if not name or len(name) > 80 or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise AuthError("Team name must be between 1 and 80 printable characters.")
    workspace_id = uuid.uuid4().hex
    now = int(time.time())
    with _db() as db:
        while True:
            invite_code = secrets.token_urlsafe(9)
            if not db.execute("SELECT 1 FROM workspaces WHERE invite_code = ?", (invite_code,)).fetchone():
                break
        db.execute(
            "INSERT INTO workspaces (id, name, kind, invite_code, created_at) VALUES (?, ?, 'team', ?, ?)",
            (workspace_id, name, invite_code, now),
        )
        try:
            db.execute(
                "INSERT INTO memberships (user_id, workspace_id, role, created_at) VALUES (?, ?, 'owner', ?)",
                (user_id, workspace_id, now),
            )
        except sqlite3.IntegrityError as e:
            raise AuthError("Account does not exist.") from e
    return {"id": workspace_id, "name": name, "kind": "team", "invite_code": invite_code, "role": "owner"}


def join_team(user_id: str, invite_code: str) -> dict:
    with _db() as db:
        workspace = db.execute(
            "SELECT id, name, kind, invite_code FROM workspaces WHERE invite_code = ? AND kind = 'team'",
            (invite_code.strip(),),
        ).fetchone()
        if not workspace:
            raise AuthError("That team invite code is not valid.")
        db.execute(
            "INSERT OR IGNORE INTO memberships (user_id, workspace_id, role, created_at) VALUES (?, ?, 'member', ?)",
            (user_id, workspace["id"], int(time.time())),
        )
        membership = db.execute(
            "SELECT role FROM memberships WHERE user_id = ? AND workspace_id = ?",
            (user_id, workspace["id"]),
        ).fetchone()
        return {**dict(workspace), "role": membership["role"]}


def activate_workspace(user_id: str, workspace_id: str) -> dict:
    with _db() as db:
        row = db.execute(
            "SELECT w.id, w.name, w.kind, w.invite_code, m.role "
            "FROM workspaces w JOIN memberships m ON m.workspace_id = w.id "
            "WHERE w.id = ? AND m.user_id = ?",
            (workspace_id, user_id),
        ).fetchone()
        if not row:
            raise AuthError("You are not a member of that workspace.")
        return dict(row)


def set_active_workspace(token: str, user_id: str, workspace_id: str) -> dict:
    workspace = activate_workspace(user_id, workspace_id)
    with _db() as db:
        cur = db.execute(
            "UPDATE sessions SET active_workspace_id = ? WHERE token_hash = ? AND user_id = ?",
            (workspace_id, hashlib.sha256(token.encode()).hexdigest(), user_id),
        )
        if cur.rowcount != 1:
            raise AuthError("Session not found.")
    return workspace


def logout(token: str | None) -> None:
    if not token:
        return
    with _db() as db:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (hashlib.sha256(token.encode()).hexdigest(),))
