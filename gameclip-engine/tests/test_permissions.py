"""Creator permission workflow. Silence is never consent."""
import pytest

from gce import permissions as perm
from gce.permissions import Grant
from gce.timeutil import utc_iso

FULL = Grant(commercial_edit=True, republish=True, monetise=True)


def _req(conn, creator="SomeCreator"):
    return perm.draft_request(conn, creator=creator, game_slug="mobile-legends",
                              contact_route="youtube_about",
                              channel_url="https://example.org/c/1",
                              discovered_via="youtube_cc")


def test_draft_is_idempotent_per_creator_and_game(conn):
    a = _req(conn)
    b = _req(conn)
    assert a == b
    assert conn.execute("SELECT COUNT(*) c FROM permission_requests").fetchone()["c"] == 1


def test_unknown_game_and_route_are_refused(conn):
    with pytest.raises(ValueError):
        perm.draft_request(conn, creator="X", game_slug="not-a-game",
                           contact_route="email")
    with pytest.raises(ValueError):
        perm.draft_request(conn, creator="X", game_slug="mobile-legends",
                           contact_route="carrier-pigeon")


def test_a_draft_grants_nothing(conn):
    rid = _req(conn)
    ok, why = perm.usable_permission(conn, rid)
    assert not ok and "DRAFT" in why


def test_a_sent_request_with_no_reply_grants_nothing(conn):
    rid = _req(conn)
    perm.mark_sent(conn, rid)
    ok, why = perm.usable_permission(conn, rid)
    assert not ok and "SENT" in why


def test_grant_without_evidence_is_refused(conn):
    rid = _req(conn)
    perm.mark_sent(conn, rid)
    with pytest.raises(ValueError):
        perm.record_reply(conn, rid, granted=True, grant=FULL)


def test_full_grant_with_evidence_is_usable(conn):
    rid = _req(conn)
    perm.mark_sent(conn, rid)
    perm.record_reply(conn, rid, granted=True, grant=FULL,
                      evidence_url="https://example.org/reply/1",
                      file_delivery="creator sends a direct link")
    ok, why = perm.usable_permission(conn, rid)
    assert ok and "monetise" in why


@pytest.mark.parametrize("missing", ["commercial_edit", "republish", "monetise"])
def test_partial_grant_is_not_enough(conn, missing):
    rid = _req(conn)
    g = Grant(commercial_edit=True, republish=True, monetise=True)
    setattr(g, missing, False)
    perm.record_reply(conn, rid, granted=True, grant=g,
                      evidence_note="reply pasted here")
    ok, why = perm.usable_permission(conn, rid)
    assert not ok and "does not cover" in why


def test_refusal_is_recorded_and_blocks(conn):
    rid = _req(conn)
    assert perm.record_reply(conn, rid, granted=False,
                             evidence_note="said no") == "REFUSED"
    ok, _ = perm.usable_permission(conn, rid)
    assert not ok


def test_expired_permission_stops_being_usable(conn):
    rid = _req(conn)
    perm.record_reply(conn, rid, granted=True, grant=FULL,
                      evidence_note="yes", expires_at="2020-01-01T00:00:00Z")
    ok, why = perm.usable_permission(conn, rid)
    assert not ok and "expired" in why


def test_attach_refuses_an_insufficient_permission(conn):
    conn.execute(
        "INSERT INTO sources(discovered_at,provider,page_url) VALUES(?,?,?)",
        (utc_iso(), "test", "https://example.org/s/1"))
    sid = conn.execute("SELECT id FROM sources").fetchone()["id"]
    rid = _req(conn)
    with pytest.raises(ValueError):
        perm.attach(conn, sid, rid)
    perm.record_reply(conn, rid, granted=True, grant=FULL, evidence_note="yes")
    perm.attach(conn, sid, rid)
    assert conn.execute("SELECT permission_id FROM source_permission WHERE source_id=?",
                        (sid,)).fetchone()["permission_id"] == rid


def test_request_message_names_the_creator_and_game_and_offers_a_no(conn):
    rid = _req(conn, creator="Ayse")
    msg = perm.render_message(conn, rid, owner_name="Suleyman")
    assert "Ayse" in msg and "Mobile Legends" in msg and "Suleyman" in msg
    assert "just say no" in msg
    for scope in ("edit short excerpts", "republish", "monetised"):
        assert scope in msg


# ---------------- format research carries no media ----------------
def test_format_reference_has_no_file_column(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(format_references)")}
    for forbidden in ("path", "file_path", "local_path", "video_path", "file_url"):
        assert forbidden not in cols


def test_format_reference_records_measures_only(conn):
    fid = perm.record_format_reference(
        conn, platform="instagram", page_url="https://www.instagram.com/reel/XYZ/",
        game_slug="mobile-legends", duration_s=28.0, shot_count=9, hook_s=1.5,
        cuts_per_10s=3.2, title_pattern="GAME + CHARACTER + EVENT")
    row = conn.execute("SELECT * FROM format_references WHERE id=?", (fid,)).fetchone()
    assert row["shot_count"] == 9 and row["platform"] == "instagram"
    # recording the same reference twice does not duplicate it
    again = perm.record_format_reference(
        conn, platform="instagram", page_url="https://www.instagram.com/reel/XYZ/")
    assert again == fid


def test_format_reference_rejects_unknown_measures(conn):
    with pytest.raises(ValueError):
        perm.record_format_reference(conn, platform="youtube",
                                     page_url="https://example.org/v/1",
                                     downloaded_file="/tmp/x.mp4")
