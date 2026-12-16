"""Accounts, workspaces, roles, sessions and the audit trail (OR-211 to OR-217).

Standard library only. Passwords are scrypt hashes with a per-user salt. Only a hash of a session
token is stored. Authorization lives in `can` and `may_manage`; the server is the authority and the
web app only mirrors it.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from typing import Any

ROLES = ("owner", "admin", "editor", "viewer")

# action -> roles that may do it. "edit_own" applies to links the user created.
PERMISSIONS: dict[str, tuple[str, ...]] = {
    "view_links": ROLES,
    "create_link": ("owner", "admin", "editor"),
    "edit_own": ("owner", "admin", "editor"),
    "edit_any": ("owner", "admin"),
    "view_team": ROLES,
    "manage_members": ("owner", "admin"),
    "view_activity": ("owner", "admin"),
}

SESSION_TTL = 12 * 3600
MAX_FAILURES = 5
LOCK_SECONDS = 60
EMAIL = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")
_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024}


class Invalid(ValueError):
    """Input that fails validation; the message is safe to show."""


class EmailTaken(Exception):
    pass


class BadLogin(Exception):
    pass


class Throttled(Exception):
    def __init__(self, seconds: int):
        super().__init__(f"too many attempts; try again in {seconds}s")
        self.seconds = seconds


class Forbidden(Exception):
    pass


class NotFound(Exception):
    pass


def can(role: str, action: str, *, own: bool = False) -> bool:
    """Whether `role` may do `action`. `own` says the target is the user's own link."""
    if action in ("rename_link", "disable_link"):
        return can(role, "edit_own" if own else "edit_any")
    return role in PERMISSIONS.get(action, ())


def may_manage(actor_role: str, target_role: str | None, new_role: str | None = None) -> bool:
    """Owners manage everyone. Admins manage anyone who is not an Owner and cannot make Owners."""
    if actor_role == "owner":
        return True
    if actor_role != "admin":
        return False
    return target_role != "owner" and new_role != "owner"


def _clean(text: Any, field: str, low: int, high: int) -> str:
    if not isinstance(text, str):
        raise Invalid(f"{field} must be text")
    if any(unicodedata.category(c).startswith("C") for c in text):
        raise Invalid(f"{field} must not contain control characters")
    cleaned = " ".join(text.split())
    if not low <= len(cleaned) <= high:
        raise Invalid(f"{field} must be {low} to {high} characters")
    return cleaned


def clean_email(email: Any) -> str:
    if not isinstance(email, str) or len(email) > 254 or not EMAIL.match(email.strip()):
        raise Invalid("enter a valid email address")
    return email.strip().lower()


def _check_password(password: Any) -> str:
    if not isinstance(password, str) or not 10 <= len(password) <= 128:
        raise Invalid("password must be 10 to 128 characters")
    return password


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, **_SCRYPT)  # type: ignore[arg-type]


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AccountStore:
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self._disabled: set[str] = set()
        self._dummy_salt = secrets.token_bytes(16)
        with self.lock:
            self.db.executescript(
                """
                CREATE TABLE IF NOT EXISTS users(
                  id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
                  salt BLOB NOT NULL, pw BLOB NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS workspaces(
                  id INTEGER PRIMARY KEY, name TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS members(
                  user_id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL,
                  role TEXT NOT NULL, added REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions(
                  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS link_owners(
                  code TEXT PRIMARY KEY, workspace_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                  title TEXT, disabled INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS link_ws ON link_owners(workspace_id, created);
                CREATE TABLE IF NOT EXISTS audit(
                  id INTEGER PRIMARY KEY, workspace_id INTEGER, ts REAL NOT NULL,
                  actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT, detail TEXT);
                CREATE TABLE IF NOT EXISTS failures(
                  key TEXT PRIMARY KEY, count INTEGER NOT NULL, locked_until REAL NOT NULL);
                """
            )
            self._disabled = {
                r["code"] for r in self.db.execute("SELECT code FROM link_owners WHERE disabled=1")
            }

    def close(self) -> None:
        with self.lock:
            self.db.close()

    # ---- sign-up and sign-in --------------------------------------------------------------
    def signup(self, email: Any, name: Any, password: Any, workspace: Any) -> dict[str, Any]:
        email = clean_email(email)
        name = _clean(name, "name", 1, 80)
        workspace = _clean(workspace, "workspace name", 1, 80)
        salt = secrets.token_bytes(16)
        pw = _hash(_check_password(password), salt)
        now = time.time()
        with self.lock:
            try:
                cur = self.db.execute(
                    "INSERT INTO users(email,name,salt,pw,created) VALUES (?,?,?,?,?)",
                    (email, name, salt, pw, now),
                )
            except sqlite3.IntegrityError as exc:
                raise EmailTaken(email) from exc
            uid = cur.lastrowid
            ws = self.db.execute(
                "INSERT INTO workspaces(name,created) VALUES (?,?)", (workspace, now)
            ).lastrowid
            self.db.execute(
                "INSERT INTO members(user_id,workspace_id,role,added) VALUES (?,?,?,?)",
                (uid, ws, "owner", now),
            )
            self.db.commit()
            self._audit(ws, email, "workspace.created", workspace, "")
        return self.user(uid)  # type: ignore[arg-type]

    def login(self, email: Any, password: Any) -> str:
        """Returns a session token. Unknown email and wrong password look the same."""
        key = str(email).strip().lower()[:254]
        now = time.time()
        with self.lock:
            row = self.db.execute("SELECT * FROM failures WHERE key=?", (key,)).fetchone()
            if row and row["locked_until"] > now:
                raise Throttled(int(row["locked_until"] - now) + 1)
            user = None
            if isinstance(email, str) and isinstance(password, str) and len(password) <= 128:
                user = self.db.execute("SELECT * FROM users WHERE email=?", (key,)).fetchone()
        salt = user["salt"] if user else self._dummy_salt  # same work either way
        candidate = _hash(password if isinstance(password, str) else "", salt)
        ok = bool(user) and hmac.compare_digest(candidate, user["pw"] if user else b"")
        with self.lock:
            if not ok:
                count = (row["count"] if row else 0) + 1
                locked = now + LOCK_SECONDS if count >= MAX_FAILURES else 0
                self.db.execute(
                    "INSERT OR REPLACE INTO failures(key,count,locked_until) VALUES (?,?,?)",
                    (key, 0 if locked else count, locked),
                )
                self.db.commit()
                raise BadLogin("incorrect email or password")
            self.db.execute("DELETE FROM failures WHERE key=?", (key,))
            token = secrets.token_urlsafe(32)
            self.db.execute(
                "INSERT INTO sessions(token_hash,user_id,expires) VALUES (?,?,?)",
                (_token_hash(token), user["id"], now + SESSION_TTL),
            )
            self.db.commit()
            ws = self.db.execute(
                "SELECT workspace_id FROM members WHERE user_id=?", (user["id"],)
            ).fetchone()
            self._audit(ws["workspace_id"] if ws else None, key, "auth.login", "", "")
        return token

    def logout(self, token: str) -> None:
        with self.lock:
            self.db.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))
            self.db.commit()

    def user_for_token(self, token: str | None) -> dict[str, Any] | None:
        if not token or len(token) > 200:
            return None
        with self.lock:
            row = self.db.execute(
                "SELECT user_id, expires FROM sessions WHERE token_hash=?", (_token_hash(token),)
            ).fetchone()
            if row is None:
                return None
            if row["expires"] < time.time():
                self.db.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))
                self.db.commit()
                return None
            return self.user(row["user_id"])

    def user(self, uid: int) -> dict[str, Any] | None:
        with self.lock:
            r = self.db.execute(
                "SELECT u.id, u.email, u.name, m.workspace_id, m.role, w.name AS workspace"
                " FROM users u JOIN members m ON m.user_id=u.id"
                " JOIN workspaces w ON w.id=m.workspace_id WHERE u.id=?",
                (uid,),
            ).fetchone()
        return dict(r) if r else None

    # ---- team -------------------------------------------------------------------------------
    def members(self, ws: int) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute(
                "SELECT u.id, u.email, u.name, m.role, m.added FROM members m"
                " JOIN users u ON u.id=m.user_id WHERE m.workspace_id=? ORDER BY m.added, u.id",
                (ws,),
            ).fetchall()
        return [dict(r) for r in rows]

    def _owners(self, ws: int) -> int:
        return self.db.execute(
            "SELECT COUNT(*) FROM members WHERE workspace_id=? AND role='owner'", (ws,)
        ).fetchone()[0]

    def add_member(self, actor: dict[str, Any], email: Any, name: Any, role: Any) -> dict[str, Any]:
        if role not in ROLES:
            raise Invalid("role must be owner, admin, editor or viewer")
        if not can(actor["role"], "manage_members") or not may_manage(actor["role"], None, role):
            raise Forbidden("your role cannot add this role")
        email, name = clean_email(email), _clean(name, "name", 1, 80)
        temp = secrets.token_urlsafe(9)  # shown once; the person should change it on first use
        salt, now = secrets.token_bytes(16), time.time()
        with self.lock:
            try:
                uid = self.db.execute(
                    "INSERT INTO users(email,name,salt,pw,created) VALUES (?,?,?,?,?)",
                    (email, name, salt, _hash(temp, salt), now),
                ).lastrowid
            except sqlite3.IntegrityError as exc:
                raise EmailTaken(email) from exc
            self.db.execute(
                "INSERT INTO members(user_id,workspace_id,role,added) VALUES (?,?,?,?)",
                (uid, actor["workspace_id"], role, now),
            )
            self.db.commit()
            self._audit(actor["workspace_id"], actor["email"], "member.added", email, role)
        return {"id": uid, "email": email, "name": name, "role": role, "temporary_password": temp}

    def _target(self, actor: dict[str, Any], uid: int) -> dict[str, Any]:
        target = self.user(uid)
        if target is None or target["workspace_id"] != actor["workspace_id"]:
            raise NotFound("no such member")
        return target

    def set_role(self, actor: dict[str, Any], uid: int, role: Any) -> dict[str, Any]:
        if role not in ROLES:
            raise Invalid("role must be owner, admin, editor or viewer")
        with self.lock:
            target = self._target(actor, uid)
            if not can(actor["role"], "manage_members") or not may_manage(
                actor["role"], target["role"], role
            ):
                raise Forbidden("your role cannot make this change")
            if (
                target["role"] == "owner"
                and role != "owner"
                and self._owners(actor["workspace_id"]) <= 1
            ):
                raise Forbidden("a workspace needs at least one owner")
            self.db.execute("UPDATE members SET role=? WHERE user_id=?", (role, uid))
            self.db.commit()
            self._audit(
                actor["workspace_id"],
                actor["email"],
                "member.role_changed",
                target["email"],
                f"{target['role']} -> {role}",
            )
        return {"id": uid, "role": role}

    def remove_member(self, actor: dict[str, Any], uid: int) -> None:
        with self.lock:
            target = self._target(actor, uid)
            if uid == actor["id"]:
                raise Forbidden("you cannot remove yourself")
            if not can(actor["role"], "manage_members") or not may_manage(
                actor["role"], target["role"]
            ):
                raise Forbidden("your role cannot remove this member")
            if target["role"] == "owner" and self._owners(actor["workspace_id"]) <= 1:
                raise Forbidden("a workspace needs at least one owner")
            self.db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            self.db.execute("DELETE FROM members WHERE user_id=?", (uid,))
            self.db.execute("DELETE FROM users WHERE id=?", (uid,))
            self.db.commit()
            self._audit(
                actor["workspace_id"], actor["email"], "member.removed", target["email"], ""
            )

    # ---- links ------------------------------------------------------------------------------
    def register_link(self, ws: int, user: dict[str, Any], code: str, title: str | None) -> None:
        with self.lock:
            self.db.execute(
                "INSERT INTO link_owners(code,workspace_id,user_id,title,created)"
                " VALUES (?,?,?,?,?)",
                (code, ws, user["id"], title, time.time()),
            )
            self.db.commit()
            self._audit(ws, user["email"], "link.created", code, title or "")

    def link_row(self, ws: int, code: str) -> dict[str, Any] | None:
        with self.lock:
            r = self.db.execute(
                "SELECT l.*, u.email AS owner_email FROM link_owners l"
                " JOIN users u ON u.id=l.user_id WHERE l.code=? AND l.workspace_id=?",
                (code, ws),
            ).fetchone()
        return dict(r) if r else None

    def link_rows(self, ws: int, limit: int = 50, query: str = "") -> list[dict[str, Any]]:
        escaped = query.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
        empty = 1 if not query else 0
        with self.lock:
            rows = self.db.execute(
                "SELECT l.*, u.email AS owner_email FROM link_owners l"
                " JOIN users u ON u.id=l.user_id WHERE l.workspace_id=?"
                " AND (? OR lower(l.code) LIKE ? ESCAPE '\\'"
                " OR lower(COALESCE(l.title,'')) LIKE ? ESCAPE '\\')"
                " ORDER BY l.created DESC LIMIT ?",
                (ws, empty, like, like, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def update_link(
        self, actor: dict[str, Any], code: str, *, title: Any = ..., enabled: Any = ...
    ) -> dict[str, Any]:
        with self.lock:
            row = self.link_row(actor["workspace_id"], code)
            if row is None:
                raise NotFound("unknown link")
            own = row["user_id"] == actor["id"]
            if not can(actor["role"], "edit_own" if own else "edit_any"):
                raise Forbidden("your role cannot change this link")
            if title is not ...:
                new_title = None if title is None else _clean(title, "title", 0, 120) or None
                self.db.execute("UPDATE link_owners SET title=? WHERE code=?", (new_title, code))
                self._audit(
                    actor["workspace_id"], actor["email"], "link.renamed", code, new_title or ""
                )
            if enabled is not ...:
                if not isinstance(enabled, bool):
                    raise Invalid("enabled must be true or false")
                self.db.execute(
                    "UPDATE link_owners SET disabled=? WHERE code=?", (0 if enabled else 1, code)
                )
                (self._disabled.discard if enabled else self._disabled.add)(code)
                self._audit(
                    actor["workspace_id"],
                    actor["email"],
                    "link.enabled" if enabled else "link.disabled",
                    code,
                    "",
                )
            self.db.commit()
            return self.link_row(actor["workspace_id"], code) or {}

    def is_disabled(self, code: str) -> bool:
        return code in self._disabled

    # ---- audit ------------------------------------------------------------------------------
    def _audit(self, ws: int | None, actor: str, action: str, target: str, detail: str) -> None:
        self.db.execute(
            "INSERT INTO audit(workspace_id,ts,actor,action,target,detail) VALUES (?,?,?,?,?,?)",
            (ws, time.time(), actor, action, target[:200], detail[:200]),
        )
        self.db.commit()

    def activity(self, ws: int, limit: int = 100) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute(
                "SELECT ts, actor, action, target, detail FROM audit WHERE workspace_id=?"
                " ORDER BY id DESC LIMIT ?",
                (ws, limit),
            ).fetchall()
        return [dict(r) for r in rows]
