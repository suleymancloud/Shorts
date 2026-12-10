"""The approval gate and the duplicate-publish guard."""
import sqlite3
from datetime import timedelta

import pytest

from gce import approval as ap
from gce.timeutil import now_utc, utc_iso

TARGETS = (("youtube", "UC-chan"), ("instagram", "17841400000000000"))


def pkg(draft_id, **over):
    base = dict(
        draft_id=draft_id, draft_version=1, video_sha256="v" * 64, audio_sha256="a" * 64,
        youtube_title="Mobile Legends Miya Penta Kill",
        youtube_description="Mobile Legends Miya Penta Kill",
        instagram_caption="Mobile Legends Miya Penta Kill #MLBB",
        hashtags=("#MobileLegends", "#MLBB"), targets=TARGETS,
        publish_from="2026-12-11T09:00:00Z", publish_to="2026-12-11T21:00:00Z",
    )
    base.update(over)
    return ap.Package(**base)


# ---------------- who may approve ----------------
def test_approval_requires_a_live_owner_session(conn, draft):
    with pytest.raises(ap.ApprovalRefused):
        ap.approve(conn, pkg(draft), subject="owner", session_id="not-a-session")


def test_expired_session_cannot_approve(conn, draft):
    conn.execute(
        "INSERT INTO panel_sessions(id,subject,created_at,expires_at) VALUES(?,?,?,?)",
        ("old", "owner", utc_iso(), utc_iso(now_utc() - timedelta(hours=1))),
    )
    with pytest.raises(ap.ApprovalRefused):
        ap.approve(conn, pkg(draft), subject="owner", session_id="old")


def test_revoked_session_cannot_approve(conn, draft, owner_session):
    conn.execute("UPDATE panel_sessions SET revoked_at=? WHERE id=?",
                 (utc_iso(), owner_session))
    with pytest.raises(ap.ApprovalRefused):
        ap.approve(conn, pkg(draft), subject="owner", session_id=owner_session)


def test_approval_sets_draft_approved(conn, draft, owner_session):
    ap.approve(conn, pkg(draft), subject="owner", session_id=owner_session)
    assert conn.execute("SELECT status FROM drafts WHERE id=?",
                        (draft,)).fetchone()["status"] == "APPROVED"


# ---------------- what the approval is bound to ----------------
@pytest.mark.parametrize("field,value", [
    ("video_sha256", "b" * 64),
    ("audio_sha256", "c" * 64),
    ("youtube_title", "Mobile Legends Miya Gameplay"),
    ("instagram_caption", "different caption"),
    ("hashtags", ("#MobileLegends",)),
    ("targets", (("youtube", "UC-other"),)),
    ("publish_from", "2026-12-12T09:00:00Z"),
    ("draft_version", 2),
])
def test_material_change_breaks_the_approval(conn, draft, owner_session, field, value):
    aid = ap.approve(conn, pkg(draft), subject="owner", session_id=owner_session)
    assert ap.covers(conn, aid, pkg(draft))
    assert not ap.covers(conn, aid, pkg(draft, **{field: value}))


def test_changed_package_cannot_create_intents(conn, draft, owner_session):
    aid = ap.approve(conn, pkg(draft), subject="owner", session_id=owner_session)
    with pytest.raises(ap.ApprovalRefused):
        ap.ensure_intents(conn, aid, pkg(draft, youtube_title="edited after approval"))


def test_revoked_approval_cannot_create_intents(conn, draft, owner_session):
    aid = ap.approve(conn, pkg(draft), subject="owner", session_id=owner_session)
    ap.revoke(conn, aid, "owner cancelled")
    with pytest.raises(ap.ApprovalRefused):
        ap.ensure_intents(conn, aid, pkg(draft))


def test_change_after_approval_returns_draft_to_review_and_cancels_intents(
        conn, draft, owner_session):
    aid = ap.approve(conn, pkg(draft), subject="owner", session_id=owner_session)
    ap.ensure_intents(conn, aid, pkg(draft))
    ap.invalidate_on_change(conn, draft, "owner edited the title")
    assert conn.execute("SELECT status FROM drafts WHERE id=?",
                        (draft,)).fetchone()["status"] == "REVIEW_REQUIRED"
    states = {r["state"] for r in conn.execute("SELECT state FROM publish_intents")}
    assert states == {"CANCELLED"}


# ---------------- duplicate publishing ----------------
def test_one_intent_per_platform_and_account(conn, draft, owner_session):
    aid = ap.approve(conn, pkg(draft), subject="owner", session_id=owner_session)
    first = ap.ensure_intents(conn, aid, pkg(draft))
    assert len(first) == 2
    # a restart, a scheduler re-trigger and a re-render all land here again
    for _ in range(5):
        again = ap.ensure_intents(conn, aid, pkg(draft))
        assert again == first
    assert conn.execute("SELECT COUNT(*) c FROM publish_intents").fetchone()["c"] == 2


def test_db_refuses_a_second_intent_for_the_same_target(conn, draft, owner_session):
    aid = ap.approve(conn, pkg(draft), subject="owner", session_id=owner_session)
    ap.ensure_intents(conn, aid, pkg(draft))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO publish_intents(approval_id,platform,account_id,idempotency_key,"
            "state,created_at,updated_at) VALUES(?,?,?,?, 'PENDING',?,?)",
            (aid, "youtube", "UC-chan", "some-other-key", utc_iso(), utc_iso()),
        )


def test_platform_failure_does_not_republish_the_successful_platform(
        conn, draft, owner_session):
    aid = ap.approve(conn, pkg(draft), subject="owner", session_id=owner_session)
    yt, ig = sorted(ap.ensure_intents(conn, aid, pkg(draft)))
    # whichever intent is the youtube one, mark it published
    rows = {r["platform"]: r["id"] for r in conn.execute(
        "SELECT id,platform FROM publish_intents")}
    conn.execute("UPDATE publish_intents SET state='PUBLISHED' WHERE id=?",
                 (rows["youtube"],))
    conn.execute(
        "INSERT INTO publications(intent_id,platform,remote_media_id,published_at) "
        "VALUES(?,?,?,?)", (rows["youtube"], "youtube", "yt-video-1", utc_iso()))
    conn.execute("UPDATE publish_intents SET state='FAILED', last_error='ig 500' WHERE id=?",
                 (rows["instagram"],))

    claimable = ap.claimable_intents(conn)
    assert [r["id"] for r in claimable] == []          # FAILED needs an explicit retry
    conn.execute("UPDATE publish_intents SET state='PENDING' WHERE id=?",
                 (rows["instagram"],))
    claimable = ap.claimable_intents(conn)
    assert [r["platform"] for r in claimable] == ["instagram"]


def test_publish_unknown_is_reconcilable_not_republished(conn, draft, owner_session):
    aid = ap.approve(conn, pkg(draft), subject="owner", session_id=owner_session)
    ids = ap.ensure_intents(conn, aid, pkg(draft))
    conn.execute("UPDATE publish_intents SET state='PUBLISH_UNKNOWN' WHERE id=?", (ids[0],))
    # it stays claimable so the worker can ASK the platform, and the remote handle is on record
    conn.execute(
        "INSERT INTO publish_attempts(intent_id,attempt_no,phase,remote_handle,"
        "request_sent_at) VALUES(?,?,?,?,?)",
        (ids[0], 1, "upload_session", "https://upload.example/session/abc", utc_iso()))
    row = conn.execute("SELECT remote_handle FROM publish_attempts").fetchone()
    assert row["remote_handle"].endswith("/abc")
    assert ids[0] in [r["id"] for r in ap.claimable_intents(conn)]


def test_published_intent_is_never_claimable_again(conn, draft, owner_session):
    aid = ap.approve(conn, pkg(draft), subject="owner", session_id=owner_session)
    ids = ap.ensure_intents(conn, aid, pkg(draft))
    conn.execute("UPDATE publish_intents SET state='PUBLISH_UNKNOWN' WHERE id=?", (ids[0],))
    conn.execute(
        "INSERT INTO publications(intent_id,platform,remote_media_id,published_at) "
        "VALUES(?,?,?,?)", (ids[0], "instagram", "ig-media-1", utc_iso()))
    assert ids[0] not in [r["id"] for r in ap.claimable_intents(conn)]


def test_idempotency_key_is_stable_and_target_specific():
    p = pkg(1)
    k1 = ap.idempotency_key(p.hash(), "youtube", "UC-chan")
    assert k1 == ap.idempotency_key(p.hash(), "youtube", "UC-chan")
    assert k1 != ap.idempotency_key(p.hash(), "instagram", "UC-chan")
    assert k1 != ap.idempotency_key(pkg(1, youtube_title="x").hash(), "youtube", "UC-chan")
