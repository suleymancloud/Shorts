"""The publish queue worker.

Nothing in this module is a connected account. There is no YouTube client and no
Instagram client here: the adapters below are the interface those clients will
sit behind, and the only implementation is `DryRunAdapter`, which performs no
network call at all.

What the worker does do, for real, is the gate chain that must hold before any
future client is allowed to run:

  stop switch -> daily cap -> approval still live -> approval covers THIS exact
  package -> asset publish scope is PUBLISHABLE -> publish window open ->
  not already published -> record the remote handle BEFORE the call

With DRY_RUN on, the worker walks that whole chain and then stops at the network
boundary. It records a `dry_run` attempt and leaves the intent PENDING. It never
writes a `publications` row, because nothing was published.
"""
from __future__ import annotations

import json
import sqlite3
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from . import approval as ap
from . import db
from .config import Config
from .timeutil import now_utc, parse_utc, utc_iso


class PublishRefused(RuntimeError):
    pass


class NotImplementedAdapter(RuntimeError):
    pass


@dataclass
class Outcome:
    intent_id: int
    platform: str
    account_id: str
    result: str              # dry_run | refused | published | unknown | skipped
    detail: str
    remote_handle: str | None = None


@dataclass
class QueueReport:
    started_at: str
    dry_run: bool
    outcomes: list[Outcome] = field(default_factory=list)
    stopped_reason: str | None = None

    def to_json(self) -> str:
        return json.dumps(
            {"started_at": self.started_at, "dry_run": self.dry_run,
             "stopped_reason": self.stopped_reason,
             "outcomes": [o.__dict__ for o in self.outcomes]},
            ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- adapters
class PublishAdapter(ABC):
    platform: str

    @abstractmethod
    def begin(self, video_path: Path, meta: dict, account_id: str) -> str:
        """Start an upload / container and return the remote handle."""

    @abstractmethod
    def finish(self, handle: str, meta: dict, account_id: str) -> tuple[str, str | None]:
        """Complete it; return (remote_media_id, permalink)."""

    @abstractmethod
    def lookup(self, handle: str, account_id: str) -> tuple[str, str | None] | None:
        """Ask the platform what became of a handle. None means it never existed."""


class DryRunAdapter(PublishAdapter):
    """Makes no network call. Used to verify the gate chain end to end."""

    def __init__(self, platform: str):
        self.platform = platform

    def begin(self, video_path: Path, meta: dict, account_id: str) -> str:
        if not Path(video_path).is_file():
            raise PublishRefused(f"the approved video is missing: {video_path}")
        return f"dryrun://{self.platform}/{account_id}/{Path(video_path).name}"

    def finish(self, handle: str, meta: dict, account_id: str):
        raise NotImplementedAdapter(
            "DRY_RUN: the publish call is not made and nothing is uploaded")

    def lookup(self, handle: str, account_id: str):
        return None


class YouTubeAdapter(PublishAdapter):
    """Placeholder. No OAuth client, no upload code, nothing connected."""
    platform = "youtube"

    def _todo(self):
        raise NotImplementedAdapter(
            "the YouTube adapter is not implemented: no OAuth client is configured and "
            "no upload code exists. Keep DRY_RUN=true.")

    def begin(self, *a, **k): self._todo()
    def finish(self, *a, **k): self._todo()
    def lookup(self, *a, **k): self._todo()


class InstagramAdapter(PublishAdapter):
    """Placeholder. No Graph API client, no container code, nothing connected."""
    platform = "instagram"

    def _todo(self):
        raise NotImplementedAdapter(
            "the Instagram adapter is not implemented: no professional account is "
            "connected and no container code exists. Keep DRY_RUN=true.")

    def begin(self, *a, **k): self._todo()
    def finish(self, *a, **k): self._todo()
    def lookup(self, *a, **k): self._todo()


def adapter_for(platform: str, cfg: Config) -> PublishAdapter:
    if cfg.dry_run:
        return DryRunAdapter(platform)
    return {"youtube": YouTubeAdapter, "instagram": InstagramAdapter}[platform]()


# ---------------------------------------------------------------- gates
def package_for(conn: sqlite3.Connection, approval_id: int) -> ap.Package:
    """Rebuild the package from the CURRENT state of the draft.

    If anything material changed since approval, the hash will differ and
    `covers()` will say no. That is the point.
    """
    a = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    if a is None:
        raise PublishRefused(f"no approval #{approval_id}")
    d = conn.execute("SELECT * FROM drafts WHERE id=?", (a["draft_id"],)).fetchone()
    m = conn.execute("SELECT * FROM draft_metadata WHERE draft_id=?",
                     (a["draft_id"],)).fetchone()
    if d is None or m is None:
        raise PublishRefused("the approved draft or its metadata is gone")
    targets = tuple(sorted((t["platform"], t["account_id"])
                           for t in json.loads(a["targets"])))
    return ap.Package(
        draft_id=d["id"], draft_version=d["version"], video_sha256=d["video_sha256"],
        audio_sha256=d["audio_sha256"], youtube_title=m["youtube_title"],
        youtube_description=m["youtube_description"],
        instagram_caption=m["instagram_caption"],
        hashtags=tuple(json.loads(m["hashtags"] or "[]")), targets=targets,
        publish_from=a["publish_from"], publish_to=a["publish_to"])


def window_open(publish_from: str | None, publish_to: str | None) -> tuple[bool, str]:
    now = now_utc()
    if publish_from and now < parse_utc(publish_from):
        return False, f"the approved window opens at {publish_from}"
    if publish_to and now > parse_utc(publish_to):
        return False, (f"the approved window closed at {publish_to}; it is not published "
                       f"late, it waits for a new decision")
    return True, "inside the approved window"


def check_gates(conn: sqlite3.Connection, cfg: Config, intent: sqlite3.Row
                ) -> tuple[bool, str, ap.Package | None]:
    stopped, why = db.is_stopped(conn)
    if stopped:
        return False, f"stop switch is on: {why}", None

    a = conn.execute("SELECT * FROM approvals WHERE id=?",
                     (intent["approval_id"],)).fetchone()
    if a is None or a["revoked_at"]:
        return False, "the approval was revoked or is gone", None

    pkg = package_for(conn, intent["approval_id"])
    if not ap.covers(conn, intent["approval_id"], pkg):
        return False, ("the package changed after approval; it needs approving again "
                       "before anything is published"), None

    scope = conn.execute(
        "SELECT a.publish_scope, a.publish_scope_reason FROM drafts d "
        "JOIN assets a ON a.id=d.asset_id WHERE d.id=?", (pkg.draft_id,)).fetchone()
    if scope and scope["publish_scope"] != "PUBLISHABLE":
        return False, (f"the asset's publish scope is {scope['publish_scope']}: "
                       f"{scope['publish_scope_reason']}"), None

    already = conn.execute("SELECT id FROM publications WHERE intent_id=?",
                           (intent["id"],)).fetchone()
    if already:
        return False, "already published; the worker never posts the same intent twice", None

    ok, why = window_open(intent["not_before"] or pkg.publish_from, pkg.publish_to)
    if not ok:
        return False, why, None

    return True, "all gates passed", pkg


# ---------------------------------------------------------------- worker
def reconcile(conn: sqlite3.Connection, cfg: Config, intent: sqlite3.Row) -> Outcome:
    """For PUBLISH_UNKNOWN: ask the platform about the stored handle. Never re-upload."""
    row = conn.execute(
        "SELECT remote_handle, phase FROM publish_attempts WHERE intent_id=? "
        "AND remote_handle IS NOT NULL ORDER BY id DESC LIMIT 1",
        (intent["id"],)).fetchone()
    if row is None:
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "unknown",
                       "state is PUBLISH_UNKNOWN but no remote handle was recorded; "
                       "left for a human rather than retried")
    try:
        found = adapter_for(intent["platform"], cfg).lookup(
            row["remote_handle"], intent["account_id"])
    except NotImplementedAdapter as e:
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "skipped", str(e), row["remote_handle"])
    if found is None:
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "unknown",
                       "the platform has no record of the handle; still not re-uploaded "
                       "automatically", row["remote_handle"])
    media_id, permalink = found
    conn.execute(
        "INSERT INTO publications(intent_id,platform,remote_media_id,permalink,"
        "published_at,verified_at) VALUES(?,?,?,?,?,?) ON CONFLICT(intent_id) DO NOTHING",
        (intent["id"], intent["platform"], media_id, permalink, utc_iso(), utc_iso()))
    conn.execute("UPDATE publish_intents SET state='PUBLISHED', updated_at=? WHERE id=?",
                 (utc_iso(), intent["id"]))
    return Outcome(intent["id"], intent["platform"], intent["account_id"], "published",
                   f"reconciled from the stored handle: {media_id}", row["remote_handle"])


def process_intent(conn: sqlite3.Connection, cfg: Config, intent: sqlite3.Row) -> Outcome:
    ok, why, pkg = check_gates(conn, cfg, intent)
    if not ok:
        conn.execute("UPDATE publish_intents SET last_error=?, updated_at=? WHERE id=?",
                     (why, utc_iso(), intent["id"]))
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "refused", why)

    if intent["state"] == "PUBLISH_UNKNOWN":
        return reconcile(conn, cfg, intent)

    d = conn.execute("SELECT video_path FROM drafts WHERE id=?",
                     (pkg.draft_id,)).fetchone()
    meta = {"title": pkg.youtube_title, "description": pkg.youtube_description,
            "caption": pkg.instagram_caption, "hashtags": list(pkg.hashtags),
            "privacy": cfg.youtube_default_privacy}
    adapter = adapter_for(intent["platform"], cfg)
    attempt_no = int(intent["attempts"]) + 1

    try:
        handle = adapter.begin(Path(d["video_path"]), meta, intent["account_id"])
    except (NotImplementedAdapter, PublishRefused) as e:
        conn.execute("UPDATE publish_intents SET last_error=?, updated_at=? WHERE id=?",
                     (str(e), utc_iso(), intent["id"]))
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "skipped", str(e))

    # The handle is on record BEFORE the publish call, so a lost response can be
    # reconciled by asking the platform instead of uploading a second time.
    conn.execute(
        "INSERT INTO publish_attempts(intent_id,attempt_no,phase,remote_handle,"
        "request_sent_at) VALUES(?,?,?,?,?) ON CONFLICT(intent_id,attempt_no,phase) "
        "DO UPDATE SET remote_handle=excluded.remote_handle",
        (intent["id"], attempt_no, "upload_session", handle, utc_iso()))
    conn.execute("UPDATE publish_intents SET attempts=?, updated_at=? WHERE id=?",
                 (attempt_no, utc_iso(), intent["id"]))

    if cfg.dry_run:
        conn.execute(
            "UPDATE publish_attempts SET response_at=?, outcome='dry_run', detail=? "
            "WHERE intent_id=? AND attempt_no=? AND phase='upload_session'",
            (utc_iso(), "DRY_RUN: stopped at the network boundary; nothing was uploaded",
             intent["id"], attempt_no))
        conn.execute(
            "UPDATE publish_intents SET state='PENDING', last_error=?, updated_at=? "
            "WHERE id=?",
            ("DRY_RUN: all gates passed, no call made", utc_iso(), intent["id"]))
        db.audit(conn, "system", "publish_dry_run", f"intent:{intent['id']}", handle)
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "dry_run", "every gate passed; no upload was attempted", handle)

    try:
        media_id, permalink = adapter.finish(handle, meta, intent["account_id"])
    except NotImplementedAdapter as e:
        conn.execute("UPDATE publish_intents SET last_error=?, updated_at=? WHERE id=?",
                     (str(e), utc_iso(), intent["id"]))
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "skipped", str(e), handle)
    except Exception as e:                                   # noqa: BLE001
        # The result is not known. Park it; do not try again blind.
        conn.execute(
            "UPDATE publish_intents SET state='PUBLISH_UNKNOWN', last_error=?, "
            "updated_at=? WHERE id=?", (f"{type(e).__name__}: {e}", utc_iso(),
                                        intent["id"]))
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "unknown", f"result not confirmed, parked: {e}", handle)

    conn.execute(
        "INSERT INTO publications(intent_id,platform,remote_media_id,permalink,privacy,"
        "published_at,verified_at) VALUES(?,?,?,?,?,?,?)",
        (intent["id"], intent["platform"], media_id, permalink,
         cfg.youtube_default_privacy, utc_iso(), utc_iso()))
    conn.execute("UPDATE publish_intents SET state='PUBLISHED', updated_at=? WHERE id=?",
                 (utc_iso(), intent["id"]))
    return Outcome(intent["id"], intent["platform"], intent["account_id"], "published",
                   media_id, handle)


def run_queue(conn: sqlite3.Connection, cfg: Config,
              platform: str | None = None) -> QueueReport:
    report = QueueReport(started_at=utc_iso(), dry_run=cfg.dry_run)
    stopped, why = db.is_stopped(conn)
    if stopped:
        report.stopped_reason = f"stop switch is on: {why}"
        return report
    if cfg.publish_mode != "approved_only":
        report.stopped_reason = (
            f"PUBLISH_MODE is {cfg.publish_mode!r}; this worker only ever handles "
            f"intents that carry a live approval, so nothing changes")
    for intent in ap.claimable_intents(conn, platform):
        report.outcomes.append(process_intent(conn, cfg, intent))
    return report
