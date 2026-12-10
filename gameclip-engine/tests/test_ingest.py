"""File acquisition: integrity, dedupe and the publish-scope decision."""
import pytest

from gce import ingest, media, permissions
from gce.permissions import Grant


# ---------------- integrity ----------------
def test_real_file_is_probed_and_registered(conn, clip_factory, tmp_path):
    src = clip_factory(seconds=25)
    res = ingest.from_local(conn, src, rights_basis="own_recording",
                            publisher_policy_state="PERMITS")
    assert res.probe.width == 1280 and res.probe.height == 720
    assert res.probe.has_audio and res.probe.duration_s > 24
    row = conn.execute("SELECT * FROM assets WHERE id=?", (res.asset_id,)).fetchone()
    assert row["integrity_ok"] == 1
    assert row["file_sha256"] == res.sha256
    assert row["source_id"] is None          # a local import has no source page


def test_identical_bytes_are_not_imported_twice(conn, clip_factory, tmp_path):
    src = clip_factory(seconds=25)
    copy = tmp_path / "same.mp4"
    copy.write_bytes(src.read_bytes())
    first = ingest.from_local(conn, src, rights_basis="own_recording")
    second = ingest.from_local(conn, copy, rights_basis="own_recording")
    assert second.duplicate_of == first.asset_id
    assert conn.execute("SELECT COUNT(*) c FROM assets").fetchone()["c"] == 1


def test_missing_file_is_refused(conn, tmp_path):
    with pytest.raises(ingest.IngestRefused):
        ingest.from_local(conn, tmp_path / "nope.mp4")


def test_tiny_file_is_refused(conn, tmp_path):
    f = tmp_path / "tiny.mp4"
    f.write_bytes(b"\x00" * 100)
    with pytest.raises(ingest.IngestRefused):
        ingest.from_local(conn, f)


def test_non_video_suffix_is_refused(conn, tmp_path):
    f = tmp_path / "notes.txt"
    f.write_bytes(b"x" * 100_000)
    with pytest.raises(ingest.IngestRefused):
        ingest.from_local(conn, f)


def test_a_file_that_will_not_decode_is_refused(conn, tmp_path):
    f = tmp_path / "broken.mp4"
    f.write_bytes(b"\x00" * 200_000)       # right size and suffix, no real stream
    with pytest.raises((ingest.IngestRefused, media.MediaError)):
        ingest.from_local(conn, f)


# ---------------- publish scope ----------------
def test_unknown_basis_is_local_only_not_rejected(conn):
    scope, why = ingest.decide_publish_scope(conn, rights_basis="UNKNOWN")
    assert scope == "LOCAL_ONLY"
    assert "private preview are allowed" in why


def test_open_licence_still_needs_the_publisher_gate(conn):
    scope, why = ingest.decide_publish_scope(
        conn, rights_basis="open_licence", licence_allows_commercial=True)
    assert scope == "LOCAL_ONLY" and "publisher policy is UNVERIFIED" in why


def test_open_licence_plus_publisher_is_publishable(conn):
    scope, _ = ingest.decide_publish_scope(
        conn, rights_basis="open_licence", licence_allows_commercial=True,
        publisher_policy_state="PERMITS_WITH_CONDITIONS")
    assert scope == "PUBLISHABLE"


def test_open_licence_without_commercial_scope_is_not_publishable(conn):
    scope, why = ingest.decide_publish_scope(
        conn, rights_basis="open_licence", licence_allows_commercial=False,
        publisher_policy_state="PERMITS")
    assert scope == "LOCAL_ONLY" and "does not cover commercial" in why


def test_creator_permission_must_be_attached_and_sufficient(conn):
    rid = permissions.draft_request(conn, creator="C", game_slug="mobile-legends",
                                    contact_route="email")
    scope, _ = ingest.decide_publish_scope(
        conn, rights_basis="creator_permission", permission_id=rid,
        publisher_policy_state="PERMITS")
    assert scope == "LOCAL_ONLY"            # still only a draft request
    permissions.record_reply(conn, rid, granted=True,
                             grant=Grant(True, True, True), evidence_note="yes")
    scope, _ = ingest.decide_publish_scope(
        conn, rights_basis="creator_permission", permission_id=rid,
        publisher_policy_state="PERMITS")
    assert scope == "PUBLISHABLE"


def test_third_party_music_blocks_publishing(conn):
    scope, why = ingest.decide_publish_scope(
        conn, rights_basis="own_recording", publisher_policy_state="PERMITS",
        music_status="THIRD_PARTY")
    assert scope == "LOCAL_ONLY" and "music" in why


def test_bad_basis_and_method_are_rejected(conn, clip_factory):
    with pytest.raises(ValueError):
        ingest.decide_publish_scope(conn, rights_basis="vibes")
    src = clip_factory(seconds=22)
    with pytest.raises(ValueError):
        ingest.from_local(conn, src, acquisition_method="torrent")


# ---------------- parking, not working around ----------------
def test_a_blocked_source_is_parked(conn):
    from gce.timeutil import utc_iso
    conn.execute("INSERT INTO sources(discovered_at,provider,page_url) VALUES(?,?,?)",
                 (utc_iso(), "test", "https://example.org/p/1"))
    sid = conn.execute("SELECT id FROM sources").fetchone()["id"]
    ingest.park_source(conn, sid, "HTTP 403: access controlled")
    row = conn.execute("SELECT parked_at,parked_reason,status FROM sources WHERE id=?",
                       (sid,)).fetchone()
    assert row["parked_at"] and "403" in row["parked_reason"]
    assert row["status"] == "SOURCE_REVIEW_REQUIRED"


def test_scope_decision_is_independent_of_owner_approval(conn):
    """The owner approving a video never changes a third party's permission."""
    before, _ = ingest.decide_publish_scope(conn, rights_basis="UNKNOWN")
    conn.execute("INSERT INTO audit_log(at,actor,action) VALUES('x','owner:me','approve')")
    after, _ = ingest.decide_publish_scope(conn, rights_basis="UNKNOWN")
    assert before == after == "LOCAL_ONLY"
