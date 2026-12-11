"""A simulation must never be readable as a real publication.

Three separate guards are tested here, because any one of them failing alone
would be enough to put a made-up id in front of the owner as if it were a
YouTube video:

  1. the column:   publications.is_simulated, backfilled by migration 5
  2. the writer:   record_publication() refuses a simulated id as real
  3. the gate:     a technical-test asset never authorises a live publish
"""
import json
from dataclasses import replace

import pytest

from gce import db, publish
from gce.config import Config
from gce.timeutil import utc_iso


def _asset_draft_approval(conn, *, technical_test: bool, video_path="/tmp/x.mp4"):
    conn.execute(
        "INSERT INTO assets(path,file_sha256,bytes,duration_s,integrity_ok,fetched_at,"
        "publish_scope,is_technical_test,label) VALUES(?,?,?,?,1,?,?,?,?)",
        (video_path, "f" * 64, 100, 30.0, utc_iso(), "PUBLISHABLE",
         1 if technical_test else 0,
         "TECHNICAL TEST VIDEO" if technical_test else None))
    aid = conn.execute("SELECT max(id) i FROM assets").fetchone()["i"]
    conn.execute(
        "INSERT INTO drafts(asset_id,edit_profile,version,video_sha256,audio_sha256,"
        "status,created_at,updated_at,video_path) VALUES(?,?,?,?,?,?,?,?,?)",
        (aid, "single_moment", 1, "v" * 64, "a" * 64, "QUEUED", utc_iso(), utc_iso(),
         video_path))
    did = conn.execute("SELECT max(id) i FROM drafts").fetchone()["i"]
    conn.execute(
        "INSERT INTO draft_metadata(draft_id,game,youtube_title,youtube_description,"
        "instagram_caption,hashtags,verification_status,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (did, "Mobile Legends", "T", "D", "C", "[]", "UNVERIFIED", utc_iso()))
    return aid, did


def _approval_and_intent(conn, draft_id, *, platform="youtube", account="UC1",
                         key="k1"):
    conn.execute(
        "INSERT INTO approvals(draft_id,package_hash,video_sha256,draft_version,targets,"
        "approved_by,approved_at,session_id) VALUES(?,?,?,?,?,?,?,?)",
        (draft_id, "h", "v" * 64, 1,
         json.dumps([{"platform": platform, "account_id": account}]),
         "owner", utc_iso(), "s"))
    apid = conn.execute("SELECT max(id) i FROM approvals").fetchone()["i"]
    # Store the hash the worker will recompute, so the package-hash gate passes
    # and the test can reach the gate it is actually about.
    conn.execute("UPDATE approvals SET package_hash=? WHERE id=?",
                 (publish.package_for(conn, apid).hash(), apid))
    conn.execute(
        "INSERT INTO publish_intents(approval_id,platform,account_id,idempotency_key,"
        "state,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
        (apid, platform, account, key, "PENDING", utc_iso(), utc_iso()))
    iid = conn.execute("SELECT max(id) i FROM publish_intents").fetchone()["i"]
    return apid, iid


# ------------------------------------------------------------------ writer
def test_a_simulated_id_cannot_be_filed_as_a_real_publication(conn):
    _a, did = _asset_draft_approval(conn, technical_test=False)
    _apid, iid = _approval_and_intent(conn, did)
    with pytest.raises(publish.SimulatedResultRejected):
        publish.record_publication(
            conn, intent_id=iid, platform="youtube", remote_media_id="yt-simulated-1",
            permalink=None, privacy=None, produced_by="youtube_api", is_simulated=False)
    assert conn.execute("SELECT count(*) c FROM publications").fetchone()["c"] == 0


@pytest.mark.parametrize("bad", [
    "yt-simulated-1", "dryrun://youtube/c/f.mp4", "ig-simulated-9", "",
    "UC-test-not-connected", "placeholder-id", "FAKE123",
])
def test_every_simulation_marker_is_caught(bad):
    assert publish.looks_simulated(bad)


@pytest.mark.parametrize("good", ["dQw4w9WgXcQ", "17895695668004550", "aB3_x-9ZqLm"])
def test_a_plausible_real_id_is_not_flagged(good):
    assert not publish.looks_simulated(good)


def test_a_simulated_row_may_be_filed_when_it_says_so(conn):
    _a, did = _asset_draft_approval(conn, technical_test=False)
    _apid, iid = _approval_and_intent(conn, did)
    publish.record_publication(
        conn, intent_id=iid, platform="youtube", remote_media_id="yt-simulated-1",
        permalink=None, privacy=None, produced_by="dry_run", is_simulated=True)
    row = conn.execute("SELECT is_simulated,produced_by FROM publications").fetchone()
    assert row["is_simulated"] == 1 and row["produced_by"] == "dry_run"


# ------------------------------------------------------------------- gate
def test_a_technical_test_asset_never_publishes_live(conn, tmp_path):
    video = tmp_path / "t.mp4"
    video.write_bytes(b"0" * 64)
    _aid, did = _asset_draft_approval(conn, technical_test=True, video_path=str(video))
    _apid, iid = _approval_and_intent(conn, did, key="k9")
    intent = conn.execute("SELECT * FROM publish_intents WHERE id=?", (iid,)).fetchone()

    live = replace(Config(), dry_run=False)
    ok, why, _pkg = publish.check_gates(conn, live, intent)
    assert not ok
    assert "technical test" in why.lower()


def test_the_same_technical_test_asset_still_walks_the_chain_under_dry_run(conn, tmp_path):
    """The point of the test asset: exercise everything, publish nothing."""
    video = tmp_path / "t.mp4"
    video.write_bytes(b"0" * 64)
    _aid, did = _asset_draft_approval(conn, technical_test=True, video_path=str(video))
    _apid, iid = _approval_and_intent(conn, did, key="k8")
    intent = conn.execute("SELECT * FROM publish_intents WHERE id=?", (iid,)).fetchone()

    dry = replace(Config(), dry_run=True)
    ok, why, _ = publish.check_gates(conn, dry, intent)
    # It may still fail on the package hash, but never on the test-asset gate.
    assert "technical test" not in why.lower()


# -------------------------------------------------------------- migration
def test_migration_5_flags_an_existing_simulated_row(tmp_path):
    conn = db.open_db(tmp_path / "m.db")
    _a, did = _asset_draft_approval(conn, technical_test=False)
    _apid, iid = _approval_and_intent(conn, did, key="kk")
    conn.execute("UPDATE publish_intents SET state='PUBLISHED' WHERE id=?", (iid,))
    conn.execute("INSERT INTO publications(intent_id,platform,remote_media_id,"
                 "published_at) VALUES(?,'youtube','yt-simulated-1',?)",
                 (iid, utc_iso()))
    conn.execute("UPDATE meta SET value='4' WHERE key='migration_version'")
    conn.commit()

    from gce import migrations
    migrations.run(conn)

    pub = conn.execute("SELECT is_simulated FROM publications").fetchone()
    intent = conn.execute("SELECT state,last_error FROM publish_intents").fetchone()
    assert pub["is_simulated"] == 1
    assert intent["state"] == "PENDING"
    assert "simulation" in intent["last_error"]
