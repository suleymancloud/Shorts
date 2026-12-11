"""The publish queue gate chain, verified with DRY_RUN and with no real client."""
import json
from datetime import timedelta

from pathlib import Path

import pytest

from gce import approval as ap
from gce import db, publish
from gce.timeutil import now_utc, utc_iso

TARGETS = (("instagram", "ig-acct"), ("youtube", "yt-chan"))


@pytest.fixture()
def queued(conn, cfg, clip_factory, owner_session):
    """A real rendered draft, approved for two platforms."""
    from gce import games, ingest, pipeline
    games.seed(conn)
    src = clip_factory(width=1280, height=720, seconds=70)
    asset = ingest.from_local(conn, src, rights_basis="own_recording",
                              publisher_policy_state="PERMITS",
                              label="TECHNICAL TEST VIDEO")
    out = pipeline.process_asset(conn, cfg, asset.asset_id, clip_s=25.0,
                                 game="Mobile Legends", character="Miya")
    d = conn.execute("SELECT * FROM drafts WHERE id=?", (out.draft_id,)).fetchone()
    m = conn.execute("SELECT * FROM draft_metadata WHERE draft_id=?",
                     (out.draft_id,)).fetchone()
    pkg = ap.Package(
        draft_id=d["id"], draft_version=d["version"], video_sha256=d["video_sha256"],
        audio_sha256=d["audio_sha256"], youtube_title=m["youtube_title"],
        youtube_description=m["youtube_description"],
        instagram_caption=m["instagram_caption"],
        hashtags=tuple(json.loads(m["hashtags"])), targets=TARGETS,
        publish_from=None, publish_to=None)
    approval_id = ap.approve(conn, pkg, subject="owner", session_id=owner_session)
    intent_ids = ap.ensure_intents(conn, approval_id, pkg)
    return {"draft_id": d["id"], "approval_id": approval_id, "intents": intent_ids,
            "pkg": pkg}


# ---------------- dry run ----------------
def test_dry_run_passes_every_gate_and_uploads_nothing(conn, cfg, queued):
    report = publish.run_queue(conn, cfg)
    assert report.dry_run is True
    assert {o.result for o in report.outcomes} == {"dry_run"}
    assert len(report.outcomes) == 2
    # nothing was published
    assert conn.execute("SELECT COUNT(*) c FROM publications").fetchone()["c"] == 0
    # but the remote handle was recorded before the boundary
    handles = [r["remote_handle"] for r in conn.execute(
        "SELECT remote_handle FROM publish_attempts")]
    assert len(handles) == 2 and all(h.startswith("dryrun://") for h in handles)
    states = {r["state"] for r in conn.execute("SELECT state FROM publish_intents")}
    assert states == {"PENDING"}


def test_dry_run_is_idempotent(conn, cfg, queued):
    publish.run_queue(conn, cfg)
    publish.run_queue(conn, cfg)
    publish.run_queue(conn, cfg)
    assert conn.execute("SELECT COUNT(*) c FROM publications").fetchone()["c"] == 0
    assert conn.execute("SELECT COUNT(*) c FROM publish_intents").fetchone()["c"] == 2


# ---------------- the gates ----------------
def test_edited_text_after_approval_stops_the_queue(conn, cfg, queued):
    conn.execute("UPDATE draft_metadata SET youtube_title=? WHERE draft_id=?",
                 ("Mobile Legends Miya Penta Kill", queued["draft_id"]))
    report = publish.run_queue(conn, cfg)
    assert {o.result for o in report.outcomes} == {"refused"}
    assert all("changed after approval" in o.detail for o in report.outcomes)


def test_rerendered_video_stops_the_queue(conn, cfg, queued):
    conn.execute("UPDATE drafts SET video_sha256=? WHERE id=?",
                 ("f" * 64, queued["draft_id"]))
    report = publish.run_queue(conn, cfg)
    assert all(o.result == "refused" for o in report.outcomes)


def test_revoked_approval_stops_the_queue(conn, cfg, queued):
    ap.revoke(conn, queued["approval_id"], "owner changed their mind")
    report = publish.run_queue(conn, cfg)
    assert report.outcomes == []          # not even claimable any more


def test_scope_downgrade_stops_the_queue(conn, cfg, queued):
    conn.execute("UPDATE assets SET publish_scope='LOCAL_ONLY', "
                 "publish_scope_reason='licence scope withdrawn'")
    report = publish.run_queue(conn, cfg)
    assert all(o.result == "refused" and "LOCAL_ONLY" in o.detail
               for o in report.outcomes)


def test_stop_switch_stops_the_queue(conn, cfg, queued):
    db.set_stopped(conn, True, "owner pressed stop")
    report = publish.run_queue(conn, cfg)
    assert report.outcomes == [] and "stop switch" in report.stopped_reason


def test_window_not_yet_open(conn, cfg, queued):
    later = utc_iso(now_utc() + timedelta(hours=5))
    conn.execute("UPDATE publish_intents SET not_before=?", (later,))
    report = publish.run_queue(conn, cfg)
    assert all("window opens at" in o.detail for o in report.outcomes)


def test_editing_the_approval_row_itself_breaks_the_hash(conn, cfg, queued):
    """Even a direct database edit of the approved window invalidates the approval."""
    conn.execute("UPDATE approvals SET publish_to=? WHERE id=?",
                 (utc_iso(now_utc() + timedelta(days=1)), queued["approval_id"]))
    report = publish.run_queue(conn, cfg)
    assert all(o.result == "refused" and "changed after approval" in o.detail
               for o in report.outcomes)


def test_a_missed_window_is_not_published_late(conn, cfg, queued, owner_session):
    """After a restart, work whose window has already closed waits for a new decision.

    The window is part of what was approved, so it is set when the approval is
    made rather than edited afterwards - editing it afterwards breaks the hash,
    which the previous test covers.
    """
    from dataclasses import replace as _replace
    past_start = utc_iso(now_utc() - timedelta(hours=4))
    past_end = utc_iso(now_utc() - timedelta(hours=2))
    pkg = _replace(queued["pkg"], publish_from=past_start, publish_to=past_end)
    approval_id = ap.approve(conn, pkg, subject="owner", session_id=owner_session)
    ap.revoke(conn, queued["approval_id"], "superseded by the windowed approval")
    ap.ensure_intents(conn, approval_id, pkg, not_before=past_start)

    report = publish.run_queue(conn, cfg)
    assert report.outcomes, "the windowed intents should have been claimed"
    assert all(o.result == "refused" and "not published late" in o.detail
               for o in report.outcomes)
    assert conn.execute("SELECT COUNT(*) c FROM publications").fetchone()["c"] == 0


def test_window_boundaries(conn):
    future = utc_iso(now_utc() + timedelta(hours=1))
    past = utc_iso(now_utc() - timedelta(hours=1))
    assert publish.window_open(None, None)[0]
    assert publish.window_open(past, future)[0]
    assert not publish.window_open(future, None)[0]
    assert not publish.window_open(None, past)[0]


# ---------------- per platform independence ----------------
def test_one_platform_published_the_other_retried(conn, cfg, queued):
    rows = {r["platform"]: r["id"] for r in conn.execute(
        "SELECT id,platform FROM publish_intents")}
    conn.execute("UPDATE publish_intents SET state='PUBLISHED' WHERE id=?",
                 (rows["youtube"],))
    conn.execute(
        "INSERT INTO publications(intent_id,platform,remote_media_id,published_at) "
        "VALUES(?,?,?,?)", (rows["youtube"], "youtube", "yt-1", utc_iso()))
    report = publish.run_queue(conn, cfg)
    assert [o.platform for o in report.outcomes] == ["instagram"]
    assert conn.execute(
        "SELECT COUNT(*) c FROM publications WHERE platform='youtube'"
    ).fetchone()["c"] == 1


def test_published_intent_is_never_touched_again(conn, cfg, queued):
    rows = {r["platform"]: r["id"] for r in conn.execute(
        "SELECT id,platform FROM publish_intents")}
    for pid, plat in ((rows["youtube"], "youtube"), (rows["instagram"], "instagram")):
        conn.execute(
            "INSERT INTO publications(intent_id,platform,remote_media_id,published_at) "
            "VALUES(?,?,?,?)", (pid, plat, f"{plat}-1", utc_iso()))
    report = publish.run_queue(conn, cfg)
    assert report.outcomes == []


# ---------------- unknown results ----------------
def test_publish_unknown_is_reconciled_not_reuploaded(conn, cfg, queued):
    ids = queued["intents"]
    conn.execute("UPDATE publish_intents SET state='PUBLISH_UNKNOWN' WHERE id=?",
                 (ids[0],))
    conn.execute(
        "INSERT INTO publish_attempts(intent_id,attempt_no,phase,remote_handle,"
        "request_sent_at) VALUES(?,?,?,?,?)",
        (ids[0], 1, "upload_session", "remote://session/abc", utc_iso()))
    report = publish.run_queue(conn, cfg)
    unknown = [o for o in report.outcomes if o.intent_id == ids[0]]
    assert unknown and unknown[0].result == "unknown"
    assert "not re-uploaded automatically" in unknown[0].detail
    assert conn.execute("SELECT COUNT(*) c FROM publications").fetchone()["c"] == 0


def test_publish_unknown_without_a_handle_is_left_for_a_human(conn, cfg, queued):
    ids = queued["intents"]
    conn.execute("UPDATE publish_intents SET state='PUBLISH_UNKNOWN' WHERE id=?",
                 (ids[0],))
    report = publish.run_queue(conn, cfg)
    o = [x for x in report.outcomes if x.intent_id == ids[0]][0]
    assert o.result == "unknown" and "left for a human" in o.detail


# ---------------- no real client exists ----------------
@pytest.mark.parametrize("adapter_cls", [publish.YouTubeAdapter, publish.InstagramAdapter])
def test_real_adapters_refuse_when_no_account_is_connected(adapter_cls):
    """The adapters are implemented now. What they are not is *connected*.

    Constructing one with no token on disk must fail with a message that says
    the account is missing - never with a crash, and never by silently
    behaving as if a channel were attached.
    """
    from dataclasses import replace
    from gce.config import Config
    from gce.platforms.oauth import OAuthNotConfigured

    import tempfile
    cfg = replace(Config(), dry_run=False,
                  youtube_token_path=Path("/nonexistent/yt.json"),
                  ig_token_path=Path("/nonexistent/ig.txt"))
    try:
        a = adapter_cls(cfg)
    except (publish.NotImplementedAdapter, OAuthNotConfigured) as e:
        assert "connect" in str(e).lower()
        return
    # YouTube builds lazily, so the refusal lands on the first real call. Give it
    # a file that exists, so it fails on the missing account and not on the file.
    with tempfile.NamedTemporaryFile(suffix=".mp4") as fh:
        fh.write(b"0" * 32); fh.flush()
        with pytest.raises((publish.NotImplementedAdapter, OAuthNotConfigured)) as e:
            a.begin(Path(fh.name), {"title": "t"}, "acct")
    assert "connect" in str(e.value).lower()


def test_with_dry_run_off_the_queue_still_publishes_nothing(conn, cfg, queued):
    """DRY_RUN off does not mean connected: the adapters refuse, loudly."""
    from dataclasses import replace
    live = replace(cfg, dry_run=False)
    report = publish.run_queue(conn, live)
    assert {o.result for o in report.outcomes} == {"skipped"}
    # The reason is now "no account is connected", not "no code exists".
    assert all(("connect" in o.detail.lower() or "token" in o.detail.lower()
                or "IG_USER_ID" in o.detail) for o in report.outcomes), \
        [o.detail for o in report.outcomes]
    assert conn.execute("SELECT COUNT(*) c FROM publications").fetchone()["c"] == 0


def test_a_network_blip_while_starting_an_upload_does_not_kill_the_queue(conn, cfg,
                                                                         queued):
    """begin() has published nothing yet, so a failure there costs one intent a
    turn. The other approved packages in the queue must still be processed."""
    from dataclasses import replace

    class Exploding(publish.PublishAdapter):
        platform, produced_by = "youtube", "test"

        def begin(self, *a, **k):
            raise ConnectionResetError("connection reset by peer")

        def finish(self, *a, **k):
            raise AssertionError("must never be reached")

        def lookup(self, *a, **k):
            return None

    live = replace(cfg, dry_run=False)
    monkey = publish.adapter_for
    publish.adapter_for = lambda platform, c: Exploding()
    try:
        report = publish.run_queue(conn, live)
    finally:
        publish.adapter_for = monkey

    assert report.outcomes, "the queue must still have run"
    assert {o.result for o in report.outcomes} == {"skipped"}
    assert all("try again" in o.detail for o in report.outcomes)
    assert conn.execute("SELECT COUNT(*) c FROM publications").fetchone()["c"] == 0
