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


# ---------------------- media fixtures ----------------------
import shutil  # noqa: E402
import subprocess  # noqa: E402


def _ffmpeg_or_skip():
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg required")


def make_clip(path, *, width=1280, height=720, seconds=40, audio=True, fps=30):
    """A synthetic clip. A fixture for pipeline tests, never real footage."""
    _ffmpeg_or_skip()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "lavfi",
           "-i", f"testsrc2=size={width}x{height}:rate={fps}:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=400:duration={seconds}",
                "-c:a", "aac", "-shortest"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, check=True, capture_output=True)
    return path


@pytest.fixture()
def clip_factory(tmp_path):
    counter = {"n": 0}

    def make(**kw):
        counter["n"] += 1
        return make_clip(tmp_path / f"clip{counter['n']}.mp4", **kw)

    return make


@pytest.fixture()
def cfg(tmp_path):
    from dataclasses import replace
    from gce.config import Config
    return replace(Config(), data_dir=tmp_path / "var", db_path=tmp_path / "var" / "t.db")


# ---------------------- the production database is off limits ----------------
# Every fixture above builds its own SQLite file under tmp_path, so a test
# should never touch var/gameclip.db. "Should" is not good enough for a file
# that holds real approvals, so this watches it and fails the test that writes
# to it, naming the test rather than leaving a silent corruption to find later.
PROD_DB = Path(__file__).resolve().parents[1] / "var" / "gameclip.db"


def _fingerprint():
    if not PROD_DB.exists():
        return None
    st = PROD_DB.stat()
    return (st.st_size, st.st_mtime_ns)


@pytest.fixture(autouse=True)
def _production_db_is_untouched():
    before = _fingerprint()
    yield
    after = _fingerprint()
    assert after == before, (
        f"this test wrote to the production database at {PROD_DB}. Tests must use "
        f"the tmp_path fixtures; nothing under var/ may be opened by the suite.")


@pytest.fixture()
def test_db_path(tmp_path):
    """An explicit per-test database path, for code that takes one."""
    return tmp_path / "gameclip-test.db"
