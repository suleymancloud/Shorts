from datetime import timedelta

from gce.panel import auth
from gce.timeutil import now_utc, utc_iso


def test_password_round_trip():
    h = auth.hash_password("correct horse battery")
    assert auth.verify_password("correct horse battery", h)
    assert not auth.verify_password("wrong", h)


def test_hash_is_salted():
    assert auth.hash_password("same") != auth.hash_password("same")


def test_garbage_stored_hash_is_rejected_not_crashing():
    assert not auth.verify_password("x", "nonsense")
    assert not auth.verify_password("x", "md5$aa$bb")


def test_session_lifecycle(conn):
    sid = auth.new_session(conn, "owner")
    assert auth.live_session(conn, sid)["subject"] == "owner"
    auth.revoke_session(conn, sid)
    assert auth.live_session(conn, sid) is None
    assert auth.live_session(conn, None) is None
    assert auth.live_session(conn, "made-up") is None


def test_expired_session_is_not_live(conn):
    conn.execute(
        "INSERT INTO panel_sessions(id,subject,created_at,expires_at) VALUES(?,?,?,?)",
        ("old", "owner", utc_iso(), utc_iso(now_utc() - timedelta(minutes=1))))
    assert auth.live_session(conn, "old") is None


def test_csrf_token_is_bound_to_the_session():
    assert auth.csrf_ok("secret", "sid-1", auth.csrf_token("secret", "sid-1"))
    assert not auth.csrf_ok("secret", "sid-1", auth.csrf_token("secret", "sid-2"))
    assert not auth.csrf_ok("secret", "sid-1", None)
