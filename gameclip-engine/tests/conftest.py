import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gce import db, games  # noqa: E402
from gce.timeutil import now_utc, utc_iso  # noqa: E402


@pytest.fixture()
def conn(tmp_path):
    c = db.open_db(tmp_path / "t.db")
    games.seed(c)
    yield c
    c.close()


@pytest.fixture()
def owner_session(conn):
    sid = "sess-owner-1"
    conn.execute(
        "INSERT INTO panel_sessions(id,subject,created_at,expires_at) VALUES(?,?,?,?)",
        (sid, "owner", utc_iso(), utc_iso(now_utc() + timedelta(hours=8))),
    )
    return sid


@pytest.fixture()
def draft(conn):
    """A minimal source -> asset -> draft chain."""
    conn.execute(
        "INSERT INTO sources(discovered_at,provider,page_url,status) VALUES(?,?,?,?)",
        (utc_iso(), "test", "https://example.org/src/1", "USABLE"),
    )
    sid = conn.execute("SELECT id FROM sources").fetchone()["id"]
    conn.execute(
        "INSERT INTO assets(source_id,path,file_sha256,bytes,duration_s,integrity_ok,fetched_at) "
        "VALUES(?,?,?,?,?,1,?)",
        (sid, "/tmp/a.mp4", "a" * 64, 1234, 60.0, utc_iso()),
    )
    aid = conn.execute("SELECT id FROM assets").fetchone()["id"]
    conn.execute(
        "INSERT INTO drafts(asset_id,edit_profile,version,video_sha256,status,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (aid, "single_moment", 1, "v" * 64, "REVIEW_REQUIRED", utc_iso(), utc_iso()),
    )
    return conn.execute("SELECT id FROM drafts").fetchone()["id"]
