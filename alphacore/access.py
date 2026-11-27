"""Local workspace identities, expiring sessions and scoped service credentials.

This is the optional native application's credential authority. Runtime/provider
secrets are not stored here, and importing this module starts no services.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

ROLE_SCOPES = {
    "viewer": frozenset({"read"}),
    "reviewer": frozenset({"read", "review"}),
    "editor": frozenset({"read", "review", "edit", "trial", "experiment"}),
    "admin": frozenset(
        {
            "read",
            "review",
            "edit",
            "trial",
            "experiment",
            "notify",
            "manage",
            "private_export",
            "retain",
        }
    ),
}


class AccessDenied(PermissionError):
    """A credential or workspace capability is absent, expired or revoked."""


@dataclass(frozen=True)
class Principal:
    subject: str
    label: str
    workspace_id: str
    role: str
    scopes: frozenset[str]
    credential_id: str
    profile: str = "authenticated"

    @classmethod
    def local(cls, workspace_id="local"):
        return cls(
            "local", "Local operator", workspace_id, "admin", ROLE_SCOPES["admin"], "local", "local"
        )

    def require(self, scope):
        if scope not in self.scopes:
            raise AccessDenied(f"Workspace permission required: {scope}")

    def public(self):
        return {
            "subject": self.subject,
            "label": self.label,
            "workspace_id": self.workspace_id,
            "role": self.role,
            "scopes": sorted(self.scopes),
            "profile": self.profile,
        }


def _name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_.@-]{3,128}", value):
        raise ValueError("identity must contain 3–128 letters, digits, _, ., @ or -")
    return value.casefold()


def _password(value, salt):
    if not isinstance(value, str) or not 12 <= len(value) <= 1024:
        raise ValueError("password must contain 12–1024 characters")
    return hashlib.scrypt(
        value.encode(), salt=bytes.fromhex(salt), n=131072, r=8, p=1, maxmem=256 * 1024 * 1024
    ).hex()


def _token_hash(token):
    if not isinstance(token, str) or len(token) > 512:
        raise AccessDenied("Invalid credential")
    return hashlib.sha256(token.encode()).hexdigest()


class AccessStore:
    """One private SQLite credential authority shared by registered workspaces."""

    SCHEMA: ClassVar[int] = 1

    def __init__(self, directory):
        self.directory = Path(directory).expanduser().resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        os.chmod(self.directory, 0o700)
        self.path = self.directory / "identity.sqlite3"
        if self.path.is_symlink():
            raise ValueError("identity database must not be a symbolic link")
        with self._db(write=True) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in {0, self.SCHEMA}:
                raise ValueError("unsupported identity schema")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    salt TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    active INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workspaces (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    root TEXT UNIQUE NOT NULL
                );
                CREATE TABLE IF NOT EXISTS members (
                    workspace_id TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    role TEXT NOT NULL,
                    PRIMARY KEY(workspace_id,subject)
                );
                CREATE TABLE IF NOT EXISTS credentials (
                    id TEXT PRIMARY KEY,
                    secret_hash TEXT UNIQUE NOT NULL,
                    subject TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    workspace_id TEXT,
                    scopes TEXT,
                    expires REAL NOT NULL,
                    revoked REAL
                );
                CREATE TABLE IF NOT EXISTS invitations (
                    id TEXT PRIMARY KEY,
                    secret_hash TEXT UNIQUE NOT NULL,
                    username TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    expires REAL NOT NULL,
                    accepted REAL
                );
                CREATE TABLE IF NOT EXISTS history (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    subject TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target TEXT NOT NULL,
                    at REAL NOT NULL
                );
            """)
            db.execute(f"PRAGMA user_version={self.SCHEMA}")
        os.chmod(self.path, 0o600)

    @contextmanager
    def _db(self, *, write=False):
        if self.path.is_symlink():
            raise ValueError("identity database must not be a symbolic link")
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _history(db, subject, action, target):
        db.execute(
            "INSERT INTO history(subject,action,target,at) VALUES (?,?,?,?)",
            (subject, action, target, time.time()),
        )

    def register_workspace(self, workspace_id, name, root):
        workspace_id = _name(workspace_id)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("workspace name is required")
        root = str(Path(root).expanduser().resolve())
        with self._db(write=True) as db:
            previous = db.execute(
                "SELECT root FROM workspaces WHERE id=?", (workspace_id,)
            ).fetchone()
            if previous and previous["root"] != root:
                raise ValueError("workspace is already bound to another result directory")
            db.execute(
                "INSERT INTO workspaces VALUES (?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name",
                (workspace_id, name, root),
            )
        return workspace_id

    def root_for(self, workspace_id):
        with self._db() as db:
            row = db.execute("SELECT root FROM workspaces WHERE id=?", (workspace_id,)).fetchone()
        if row is None:
            raise AccessDenied("Workspace is unavailable")
        return Path(row["root"])

    def bootstrap(self, username, password, workspace_ids):
        username = _name(username)
        salt = secrets.token_hex(16)
        encoded = _password(password, salt)
        with self._db(write=True) as db:
            if db.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
                raise AccessDenied("Identity authority is already initialized")
            subject = secrets.token_hex(16)
            for workspace_id in workspace_ids:
                if (
                    db.execute("SELECT 1 FROM workspaces WHERE id=?", (workspace_id,)).fetchone()
                    is None
                ):
                    raise ValueError("unknown workspace")
            if not workspace_ids:
                raise ValueError("bootstrap requires a workspace")
            db.execute("INSERT INTO users VALUES (?,?,?,?,1)", (subject, username, salt, encoded))
            db.executemany(
                "INSERT INTO members VALUES (?,?,?)", [(w, subject, "admin") for w in workspace_ids]
            )
            self._history(db, subject, "bootstrap", subject)
            return subject

    def login(self, username, password, *, ttl=3600):
        username = _name(username)
        if type(ttl) is not int or not 60 <= ttl <= 86400:
            raise ValueError("session lifetime must be 60–86400 seconds")
        with self._db(write=True) as db:
            user = db.execute(
                "SELECT * FROM users WHERE username=? AND active=1", (username,)
            ).fetchone()
            # A missing identity still performs the same expensive password check.
            salt = user["salt"] if user else "00" * 16
            try:
                encoded = _password(password, salt)
            except ValueError as exc:
                raise AccessDenied("Invalid username or password") from exc
            if user is None or not hmac.compare_digest(encoded, user["password_hash"]):
                raise AccessDenied("Invalid username or password")
            token = secrets.token_urlsafe(32)
            identity = secrets.token_hex(16)
            expires = time.time() + ttl
            db.execute(
                "INSERT INTO credentials VALUES (?,?,?,?,?,?,?,NULL)",
                (identity, _token_hash(token), user["id"], "session", None, None, expires),
            )
            self._history(db, user["id"], "login", identity)
            return {"token": token, "expires": expires, "credential_id": identity}

    def authenticate(self, token, workspace_id):
        now = time.time()
        with self._db() as db:
            row = db.execute(
                """SELECT c.*, u.username, m.role FROM credentials c
                JOIN users u ON u.id=c.subject AND u.active=1
                JOIN members m ON m.subject=c.subject AND m.workspace_id=?
                WHERE c.secret_hash=? AND c.revoked IS NULL AND c.expires>?""",
                (workspace_id, _token_hash(token), now),
            ).fetchone()
        if row is None or (row["workspace_id"] is not None and row["workspace_id"] != workspace_id):
            raise AccessDenied("Credential is invalid, expired, revoked or outside this workspace")
        scopes = ROLE_SCOPES[row["role"]]
        if row["scopes"] is not None:
            scopes &= frozenset(json.loads(row["scopes"]))
        return Principal(
            row["subject"], row["username"], workspace_id, row["role"], scopes, row["id"]
        )

    def refresh(self, actor):
        """Recheck an admitted background principal without retaining its bearer token."""
        if actor.profile != "authenticated":
            raise AccessDenied("Only an authenticated credential can be refreshed")
        with self._db() as db:
            row = db.execute(
                """SELECT c.*,u.username,m.role FROM credentials c
                JOIN users u ON u.id=c.subject AND u.active=1
                JOIN members m ON m.subject=c.subject AND m.workspace_id=?
                WHERE c.id=? AND c.subject=? AND c.revoked IS NULL AND c.expires>?""",
                (actor.workspace_id, actor.credential_id, actor.subject, time.time()),
            ).fetchone()
        if row is None or row["workspace_id"] not in {None, actor.workspace_id}:
            raise AccessDenied("Credential is invalid, expired, revoked or outside this workspace")
        scopes = ROLE_SCOPES[row["role"]] & actor.scopes
        if row["scopes"] is not None:
            scopes &= frozenset(json.loads(row["scopes"]))
        return Principal(
            row["subject"], row["username"], actor.workspace_id, row["role"], scopes, row["id"]
        )

    def workspaces(self, token):
        with self._db() as db:
            credential = db.execute(
                "SELECT * FROM credentials WHERE secret_hash=? AND revoked IS NULL AND expires>?",
                (_token_hash(token), time.time()),
            ).fetchone()
            if credential is None:
                raise AccessDenied("Invalid credential")
            rows = db.execute(
                "SELECT w.id,w.name,m.role FROM workspaces w "
                "JOIN members m ON w.id=m.workspace_id "
                "JOIN users u ON u.id=m.subject AND u.active=1 WHERE m.subject=?",
                (credential["subject"],),
            ).fetchall()
            return [dict(row) for row in rows if credential["workspace_id"] in {None, row["id"]}]

    def invite(self, actor, *, username, role, ttl=86400):
        actor.require("manage")
        username = _name(username)
        if role not in ROLE_SCOPES or type(ttl) is not int or not 60 <= ttl <= 604800:
            raise ValueError("invalid invitation role or lifetime")
        token, identity = secrets.token_urlsafe(32), secrets.token_hex(16)
        with self._db(write=True) as db:
            db.execute(
                "INSERT INTO invitations VALUES (?,?,?,?,?,?,NULL)",
                (
                    identity,
                    _token_hash(token),
                    username,
                    actor.workspace_id,
                    role,
                    time.time() + ttl,
                ),
            )
            self._history(db, actor.subject, "invite", identity)
        return {
            "invitation_id": identity,
            "token": token,
            "username": username,
            "workspace_id": actor.workspace_id,
            "role": role,
        }

    def accept_invitation(self, token, password):
        with self._db(write=True) as db:
            invite = db.execute(
                "SELECT * FROM invitations WHERE secret_hash=? AND accepted IS NULL AND expires>?",
                (_token_hash(token), time.time()),
            ).fetchone()
            if invite is None:
                raise AccessDenied("Invitation is invalid, expired or already accepted")
            user = db.execute(
                "SELECT * FROM users WHERE username=?", (invite["username"],)
            ).fetchone()
            if user:
                # Existing accounts must prove their current password; an invite
                # never resets another user's password or changes attribution.
                if not hmac.compare_digest(
                    _password(password, user["salt"]), user["password_hash"]
                ):
                    raise AccessDenied("Existing account password does not match")
                subject = user["id"]
            else:
                subject, salt = secrets.token_hex(16), secrets.token_hex(16)
                db.execute(
                    "INSERT INTO users VALUES (?,?,?,?,1)",
                    (subject, invite["username"], salt, _password(password, salt)),
                )
            db.execute(
                "INSERT INTO members VALUES (?,?,?) ON CONFLICT(workspace_id,subject) "
                "DO UPDATE SET role=excluded.role",
                (invite["workspace_id"], subject, invite["role"]),
            )
            db.execute("UPDATE invitations SET accepted=? WHERE id=?", (time.time(), invite["id"]))
            self._history(db, subject, "accept_invitation", invite["id"])
        return {"subject": subject, "username": invite["username"]}

    def people(self, actor):
        """Workspace-visible participant identities for review mentions/assignment."""
        actor.require("read")
        with self._db() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT u.id AS subject,u.username,m.role FROM members m "
                    "JOIN users u ON u.id=m.subject AND u.active=1 "
                    "WHERE m.workspace_id=? ORDER BY u.username",
                    (actor.workspace_id,),
                )
            ]

    def members(self, actor):
        actor.require("manage")
        with self._db() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT u.id AS subject,u.username,m.role FROM members m "
                    "JOIN users u ON u.id=m.subject "
                    "WHERE m.workspace_id=? ORDER BY u.username",
                    (actor.workspace_id,),
                )
            ]

    def set_role(self, actor, *, subject, role):
        actor.require("manage")
        if role is not None and role not in ROLE_SCOPES:
            raise ValueError("unknown role")
        with self._db(write=True) as db:
            previous = db.execute(
                "SELECT role FROM members WHERE workspace_id=? AND subject=?",
                (actor.workspace_id, subject),
            ).fetchone()
            if previous is None:
                raise ValueError("workspace member does not exist")
            if previous["role"] == "admin" and role != "admin":
                admins = db.execute(
                    "SELECT COUNT(*) FROM members WHERE workspace_id=? AND role='admin'",
                    (actor.workspace_id,),
                ).fetchone()[0]
                if admins <= 1:
                    raise AccessDenied("Cannot remove the last workspace administrator")
            if role is None:
                db.execute(
                    "DELETE FROM members WHERE workspace_id=? AND subject=?",
                    (actor.workspace_id, subject),
                )
            else:
                db.execute(
                    "UPDATE members SET role=? WHERE workspace_id=? AND subject=?",
                    (role, actor.workspace_id, subject),
                )
            self._history(db, actor.subject, "set_role", subject)
        return {"subject": subject, "role": role}

    def create_key(self, actor, *, scopes, ttl=86400):
        actor.require("manage")
        if not isinstance(scopes, list) or not scopes or not set(scopes) <= actor.scopes:
            raise AccessDenied("Service scopes must be an explicit subset of the issuer's rights")
        if type(ttl) is not int or not 60 <= ttl <= 31536000:
            raise ValueError("invalid service-key lifetime")
        token, identity = secrets.token_urlsafe(32), secrets.token_hex(16)
        with self._db(write=True) as db:
            db.execute(
                "INSERT INTO credentials VALUES (?,?,?,?,?,?,?,NULL)",
                (
                    identity,
                    _token_hash(token),
                    actor.subject,
                    "service",
                    actor.workspace_id,
                    json.dumps(sorted(set(scopes))),
                    time.time() + ttl,
                ),
            )
            self._history(db, actor.subject, "create_key", identity)
        return {
            "credential_id": identity,
            "token": token,
            "scopes": sorted(set(scopes)),
            "workspace_id": actor.workspace_id,
        }

    def revoke(self, actor, *, credential_id):
        with self._db(write=True) as db:
            credential = db.execute(
                "SELECT * FROM credentials WHERE id=?", (credential_id,)
            ).fetchone()
            if credential is None:
                raise AccessDenied("Credential is unavailable")
            if credential["subject"] != actor.subject:
                actor.require("manage")
                if credential["workspace_id"] != actor.workspace_id:
                    raise AccessDenied("Credential is outside this workspace")
            db.execute("UPDATE credentials SET revoked=? WHERE id=?", (time.time(), credential_id))
            self._history(db, actor.subject, "revoke", credential_id)
        return {"credential_id": credential_id, "revoked": True}

    def rebind_workspace_root(self, actor, *, new_root, expected_root_sha256):
        """Explicit local operator migration after restoring to a new host/path."""
        actor.require("manage")
        root = str(Path(new_root).expanduser().resolve())
        with self._db(write=True) as db:
            previous = db.execute(
                "SELECT root FROM workspaces WHERE id=?", (actor.workspace_id,)
            ).fetchone()
            if (
                previous is None
                or hashlib.sha256(previous["root"].encode()).hexdigest() != expected_root_sha256
            ):
                raise AccessDenied(
                    "Restored workspace root no longer matches the admitted migration"
                )
            db.execute("UPDATE workspaces SET root=? WHERE id=?", (root, actor.workspace_id))
            self._history(db, actor.subject, "rebind_workspace_root", actor.workspace_id)
        return {"workspace_id": actor.workspace_id, "root_rebound": True}
