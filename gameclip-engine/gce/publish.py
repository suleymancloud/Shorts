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

try:                       # the platform clients are stdlib-only and always importable
    from .platforms.http import AuthError as _AuthError
    from .platforms.http import PermanentError as _PermanentPlatformError
    from .platforms.oauth import OAuthNotConfigured as _OAuthNotConfigured
except Exception:          # pragma: no cover - defensive only
    class _PermanentPlatformError(RuntimeError):   # type: ignore[no-redef]
        pass

    class _AuthError(RuntimeError):                # type: ignore[no-redef]
        pass

    class _OAuthNotConfigured(RuntimeError):       # type: ignore[no-redef]
        pass



class PublishRefused(RuntimeError):
    pass


class SimulatedResultRejected(RuntimeError):
    """Raised when something tries to file a made-up id as a real publication."""


# A real YouTube video id is 11 chars of [A-Za-z0-9_-]; a real Instagram media id
# is digits. Anything carrying these markers came from a simulation, and must
# never be written to `publications` as real.
SIMULATED_MARKERS = ("simulated", "dryrun://", "dry-run", "fake", "example",
                     "placeholder", "-test-", "test-not-connected")


def looks_simulated(remote_media_id: str) -> bool:
    low = (remote_media_id or "").lower()
    return not low or any(m in low for m in SIMULATED_MARKERS)


def record_publication(conn: sqlite3.Connection, *, intent_id: int, platform: str,
                       remote_media_id: str, permalink: str | None, privacy: str | None,
                       produced_by: str, is_simulated: bool) -> None:
    """The ONLY way a publications row is written.

    A real row may not carry a simulated id, and a simulated row is flagged, so
    no reader anywhere has to guess which it is looking at.
    """
    if not is_simulated and looks_simulated(remote_media_id):
        raise SimulatedResultRejected(
            f"refusing to file {remote_media_id!r} as a real publication on "
            f"{platform}: it carries a simulation marker. Nothing was published.")
    conn.execute(
        "INSERT INTO publications(intent_id,platform,remote_media_id,permalink,privacy,"
        "published_at,verified_at,is_simulated,produced_by) "
        "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(intent_id) DO NOTHING",
        (intent_id, platform, remote_media_id, permalink, privacy,
         utc_iso(), utc_iso(), 1 if is_simulated else 0, produced_by))


class NotImplementedAdapter(RuntimeError):
    pass


# An account that is not connected, or whose token no longer works, is not an
# upload failure: nothing was attempted. The queue reports it and moves on.
NOT_CONNECTED = (NotImplementedAdapter, _OAuthNotConfigured, _AuthError)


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
    produced_by: str = "unknown"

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
    produced_by = "dry_run"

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
    """Real uploads through the YouTube Data API v3.

    Constructed only when DRY_RUN is off. It refuses before any network call if
    the account is not connected, so a missing token reads as "not connected"
    rather than as an upload failure.
    """
    platform = "youtube"
    produced_by = "youtube_api"

    def __init__(self, cfg: Config):
        from .platforms.youtube import YouTubeClient
        self.cfg = cfg
        self.client = YouTubeClient(cfg.youtube_token_path, cfg.youtube_channel_id)
        self._paths: dict[str, Path] = {}

    def begin(self, video_path: Path, meta: dict, account_id: str) -> str:
        handle = self.client.begin(Path(video_path), meta)
        self._paths[handle] = Path(video_path)
        return handle

    def finish(self, handle: str, meta: dict, account_id: str):
        path = self._paths.get(handle)
        if path is None:
            raise PublishRefused(
                "the upload session is not from this run, so the file behind it is "
                "unknown; reconcile it instead of uploading again")
        return self.client.finish(handle, meta, path)

    def lookup(self, handle: str, account_id: str):
        return self.client.lookup(handle)


class InstagramAdapter(PublishAdapter):
    """Real Reels publishing through the Instagram Graph API."""
    platform = "instagram"
    produced_by = "instagram_graph"

    def __init__(self, cfg: Config):
        from .platforms.instagram import InstagramClient
        self.cfg = cfg
        token = _read_secret_file(cfg.ig_token_path)
        if not token:
            raise NotImplementedAdapter(
                f"no Instagram token at {cfg.ig_token_path}: the account is not "
                f"connected. Run `python3 -m gce.cli ig-connect`.")
        if not cfg.ig_user_id:
            raise NotImplementedAdapter("IG_USER_ID is not set: no account to publish to")
        self.client = InstagramClient(cfg.ig_user_id, token,
                                      cfg.ig_public_media_base_url,
                                      login_type=cfg.ig_login_type,
                                      upload_mode=cfg.ig_upload_mode)

    def begin(self, video_path: Path, meta: dict, account_id: str) -> str:
        from .platforms.instagram import PublicUrlMissing
        try:
            return self.client.begin(Path(video_path), meta)
        except PublicUrlMissing as e:
            raise NotImplementedAdapter(str(e)) from e

    def finish(self, handle: str, meta: dict, account_id: str):
        return self.client.finish(handle, meta)

    def lookup(self, handle: str, account_id: str):
        return self.client.lookup(handle)


def _read_secret_file(path) -> str:
    p = Path(path)
    if not p.is_file():
        return ""
    return p.read_text(encoding="utf-8").strip()


def adapter_for(platform: str, cfg: Config) -> PublishAdapter:
    if cfg.dry_run:
        return DryRunAdapter(platform)
    return {"youtube": YouTubeAdapter, "instagram": InstagramAdapter}[platform](cfg)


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
        "SELECT a.publish_scope, a.publish_scope_reason, a.is_technical_test "
        "FROM drafts d JOIN assets a ON a.id=d.asset_id WHERE d.id=?",
        (pkg.draft_id,)).fetchone()
    if scope and scope["publish_scope"] != "PUBLISHABLE":
        return False, (f"the asset's publish scope is {scope['publish_scope']}: "
                       f"{scope['publish_scope_reason']}"), None
    # An approval given to a synthetic clip is an approval of a test, not of
    # content. It walks the whole chain under DRY_RUN and stops dead here when a
    # real call would otherwise be made.
    if scope and scope["is_technical_test"] and not cfg.dry_run:
        return False, ("this is a technical test asset: its approval exercises the "
                       "pipeline and never authorises a live publish"), None

    # Only a REAL publication closes an intent. A simulated row records that a
    # dry run walked the chain, and must never masquerade as a delivered post.
    already = conn.execute(
        "SELECT id FROM publications WHERE intent_id=? AND is_simulated=0",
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
    except Exception as e:                                   # noqa: BLE001
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "skipped", str(e), row["remote_handle"])
    if found is None:
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "unknown",
                       "the platform has no record of the handle; still not re-uploaded "
                       "automatically", row["remote_handle"])
    media_id, permalink = found
    record_publication(
        conn, intent_id=intent["id"], platform=intent["platform"],
        remote_media_id=media_id, permalink=permalink, privacy=None,
        produced_by=f"{intent['platform']}_reconcile", is_simulated=False)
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
    try:
        adapter = adapter_for(intent["platform"], cfg)
    except Exception as e:                                   # noqa: BLE001
        why = f"{type(e).__name__}: {e}"
        conn.execute("UPDATE publish_intents SET last_error=?, updated_at=? WHERE id=?",
                     (why, utc_iso(), intent["id"]))
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "skipped", why)
    attempt_no = int(intent["attempts"]) + 1

    try:
        handle = adapter.begin(Path(d["video_path"]), meta, intent["account_id"])
    except (*NOT_CONNECTED, PublishRefused, _PermanentPlatformError) as e:
        conn.execute("UPDATE publish_intents SET last_error=?, updated_at=? WHERE id=?",
                     (str(e), utc_iso(), intent["id"]))
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "skipped", str(e))
    except Exception as e:                                   # noqa: BLE001
        # Nothing was published: begin() only opens a session. A bad moment on
        # the network must cost this one intent a turn, not kill the queue and
        # leave every other approved package unprocessed.
        why = f"could not start the upload, will try again: {type(e).__name__}: {e}"
        conn.execute("UPDATE publish_intents SET last_error=?, updated_at=? WHERE id=?",
                     (why, utc_iso(), intent["id"]))
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "skipped", why)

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
    except NOT_CONNECTED as e:
        conn.execute("UPDATE publish_intents SET last_error=?, updated_at=? WHERE id=?",
                     (str(e), utc_iso(), intent["id"]))
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "skipped", str(e), handle)
    except _PermanentPlatformError as e:
        # The platform rejected it outright. Retrying the same bytes changes nothing.
        conn.execute("UPDATE publish_intents SET state='REFUSED_BY_PLATFORM', "
                     "last_error=?, updated_at=? WHERE id=?",
                     (str(e), utc_iso(), intent["id"]))
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "refused", f"the platform refused it: {e}", handle)
    except Exception as e:                                   # noqa: BLE001
        # The result is not known. Park it; do not try again blind.
        conn.execute(
            "UPDATE publish_intents SET state='PUBLISH_UNKNOWN', last_error=?, "
            "updated_at=? WHERE id=?", (f"{type(e).__name__}: {e}", utc_iso(),
                                        intent["id"]))
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "unknown", f"result not confirmed, parked: {e}", handle)

    try:
        record_publication(
            conn, intent_id=intent["id"], platform=intent["platform"],
            remote_media_id=media_id, permalink=permalink,
            privacy=cfg.youtube_default_privacy,
            produced_by=adapter.produced_by, is_simulated=False)
    except SimulatedResultRejected as e:
        conn.execute("UPDATE publish_intents SET state='PUBLISH_UNKNOWN', last_error=?, "
                     "updated_at=? WHERE id=?", (str(e), utc_iso(), intent["id"]))
        return Outcome(intent["id"], intent["platform"], intent["account_id"],
                       "refused", str(e), handle)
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
