"""Approval binding and the single-publish-intent guard.

An approval is a signature over a package: exact video bytes, exact audio,
exact text, exact targets, exact publish window. If any of those change
materially, the old approval no longer covers the new package and the draft goes
back to REVIEW_REQUIRED.

Only an authenticated owner panel session may create an approval. A model, a
quality score, a scheduler, a file name or a folder location cannot.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass

from .timeutil import utc_iso


class ApprovalRefused(PermissionError):
    pass


@dataclass(frozen=True)
class Package:
    draft_id: int
    draft_version: int
    video_sha256: str
    audio_sha256: str | None
    youtube_title: str
    youtube_description: str
    instagram_caption: str
    hashtags: tuple[str, ...]
    targets: tuple[tuple[str, str], ...]      # ((platform, account_id), ...)
    publish_from: str | None                  # UTC
    publish_to: str | None                    # UTC

    def hash(self) -> str:
        payload = {
            "draft_id": self.draft_id,
            "draft_version": self.draft_version,
            "video_sha256": self.video_sha256,
            "audio_sha256": self.audio_sha256,
            "youtube_title": self.youtube_title,
            "youtube_description": self.youtube_description,
            "instagram_caption": self.instagram_caption,
            "hashtags": list(self.hashtags),
            "targets": [list(t) for t in sorted(self.targets)],
            "publish_from": self.publish_from,
            "publish_to": self.publish_to,
        }
        blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()


def approve(conn: sqlite3.Connection, pkg: Package, *, subject: str,
            session_id: str) -> int:
    """Record an approval. `session_id` must be a live, unrevoked panel session."""
    row = conn.execute(
        "SELECT subject, revoked_at, expires_at FROM panel_sessions WHERE id=?",
        (session_id,),
    ).fetchone()
    if row is None:
        raise ApprovalRefused("no such panel session; approval can only come from the owner UI")
    if row["revoked_at"]:
        raise ApprovalRefused("panel session was revoked")
    if row["expires_at"] <= utc_iso():
        raise ApprovalRefused("panel session has expired")
    if row["subject"] != subject:
        raise ApprovalRefused("session subject does not match the approving subject")

    cur = conn.execute(
        "INSERT INTO approvals(draft_id,package_hash,video_sha256,draft_version,targets,"
        "publish_from,publish_to,approved_by,approved_at,session_id) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (pkg.draft_id, pkg.hash(), pkg.video_sha256, pkg.draft_version,
         json.dumps([{"platform": p, "account_id": a} for p, a in sorted(pkg.targets)]),
         pkg.publish_from, pkg.publish_to, subject, utc_iso(), session_id),
    )
    approval_id = int(cur.lastrowid)
    conn.execute("UPDATE drafts SET status='APPROVED', updated_at=? WHERE id=?",
                 (utc_iso(), pkg.draft_id))
    return approval_id


def covers(conn: sqlite3.Connection, approval_id: int, pkg: Package) -> bool:
    """True only if this approval was granted for exactly this package."""
    row = conn.execute(
        "SELECT package_hash, revoked_at FROM approvals WHERE id=?", (approval_id,)
    ).fetchone()
    if row is None or row["revoked_at"]:
        return False
    return row["package_hash"] == pkg.hash()


def revoke(conn: sqlite3.Connection, approval_id: int, reason: str) -> None:
    conn.execute(
        "UPDATE approvals SET revoked_at=?, revoke_reason=? WHERE id=? AND revoked_at IS NULL",
        (utc_iso(), reason, approval_id),
    )


def invalidate_on_change(conn: sqlite3.Connection, draft_id: int, reason: str) -> int:
    """Any material change to a draft sends it back for approval. Returns rows hit."""
    cur = conn.execute(
        "UPDATE approvals SET revoked_at=?, revoke_reason=? "
        "WHERE draft_id=? AND revoked_at IS NULL",
        (utc_iso(), reason, draft_id),
    )
    conn.execute(
        "UPDATE drafts SET status='REVIEW_REQUIRED', updated_at=? WHERE id=?",
        (utc_iso(), draft_id),
    )
    # Pending intents for a revoked approval must not fire.
    conn.execute(
        "UPDATE publish_intents SET state='CANCELLED', updated_at=?, last_error=? "
        "WHERE state IN ('PENDING','IN_PROGRESS') AND approval_id IN "
        "(SELECT id FROM approvals WHERE draft_id=? AND revoked_at IS NOT NULL)",
        (utc_iso(), f"approval revoked: {reason}", draft_id),
    )
    return cur.rowcount


def idempotency_key(package_hash: str, platform: str, account_id: str) -> str:
    return hashlib.sha256(
        f"{package_hash}|{platform}|{account_id}".encode("utf-8")
    ).hexdigest()


def ensure_intents(conn: sqlite3.Connection, approval_id: int, pkg: Package,
                   not_before: str | None = None) -> list[int]:
    """Create exactly one publish intent per (approval, platform, account).

    Calling this again - after a restart, a retry, or a re-render that produced
    the same package - returns the existing intent ids and creates nothing new.
    """
    if not covers(conn, approval_id, pkg):
        raise ApprovalRefused(
            "this approval does not cover the current package; re-approval required"
        )
    ids: list[int] = []
    pkg_hash = pkg.hash()
    for platform, account_id in sorted(pkg.targets):
        key = idempotency_key(pkg_hash, platform, account_id)
        conn.execute(
            "INSERT INTO publish_intents(approval_id,platform,account_id,idempotency_key,"
            "state,not_before,created_at,updated_at) VALUES(?,?,?,?, 'PENDING',?,?,?) "
            "ON CONFLICT(idempotency_key) DO NOTHING",
            (approval_id, platform, account_id, key, not_before, utc_iso(), utc_iso()),
        )
        row = conn.execute(
            "SELECT id FROM publish_intents WHERE idempotency_key=?", (key,)
        ).fetchone()
        ids.append(int(row["id"]))
    return ids


def claimable_intents(conn: sqlite3.Connection, platform: str | None = None) -> list[sqlite3.Row]:
    """Intents that may be worked on: approval alive, state actionable.

    A failure on one platform never resurrects a platform that already published,
    because state is stored per intent.
    """
    sql = (
        "SELECT i.* FROM publish_intents i JOIN approvals a ON a.id = i.approval_id "
        "WHERE a.revoked_at IS NULL AND i.state IN ('PENDING','PUBLISH_UNKNOWN') "
        # A simulated row is not a publication. Only a real one blocks a retry.
        "AND NOT EXISTS (SELECT 1 FROM publications p WHERE p.intent_id = i.id "
        "                AND p.is_simulated = 0)"
    )
    params: tuple = ()
    if platform:
        sql += " AND i.platform = ?"
        params = (platform,)
    return list(conn.execute(sql + " ORDER BY i.id", params))
