"""Panel authentication. Approval may only come from a live owner session."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import sqlite3
from datetime import timedelta

from ..timeutil import now_utc, utc_iso

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 15, 8, 1
# 128 * N * r bytes are needed; OpenSSL's default ceiling is lower than that.
SCRYPT_MAXMEM = 128 * SCRYPT_N * SCRYPT_R * 2
SESSION_HOURS = 12


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R,
                         p=SCRYPT_P, dklen=32, maxmem=SCRYPT_MAXMEM)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(key).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_b64, key_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt, expected = base64.b64decode(salt_b64), base64.b64decode(key_b64)
    except Exception:  # noqa: BLE001
        return False
    got = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R,
                         p=SCRYPT_P, dklen=len(expected), maxmem=SCRYPT_MAXMEM)
    return hmac.compare_digest(got, expected)


def new_session(conn: sqlite3.Connection, subject: str) -> str:
    sid = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO panel_sessions(id,subject,created_at,expires_at) VALUES(?,?,?,?)",
        (sid, subject, utc_iso(), utc_iso(now_utc() + timedelta(hours=SESSION_HOURS))),
    )
    return sid


def live_session(conn: sqlite3.Connection, sid: str | None) -> sqlite3.Row | None:
    if not sid:
        return None
    row = conn.execute(
        "SELECT * FROM panel_sessions WHERE id=? AND revoked_at IS NULL AND expires_at > ?",
        (sid, utc_iso()),
    ).fetchone()
    return row


def revoke_session(conn: sqlite3.Connection, sid: str) -> None:
    conn.execute("UPDATE panel_sessions SET revoked_at=? WHERE id=?", (utc_iso(), sid))


def csrf_token(secret: str, sid: str) -> str:
    return hmac.new(secret.encode(), sid.encode(), hashlib.sha256).hexdigest()


def csrf_ok(secret: str, sid: str, token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(csrf_token(secret, sid), token)
