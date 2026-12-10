"""SQLite access. The database is the only authority on work and approval state."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from . import migrations
from .timeutil import now_utc, utc_iso

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
SCHEMA_VERSION = "1"


def connect(db_path: str | Path) -> sqlite3.Connection:
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, isolation_level=None, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    migrations.run(conn)
    conn.execute(
        "INSERT INTO meta(key,value) VALUES('schema_version',?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (SCHEMA_VERSION,),
    )


def open_db(db_path: str | Path) -> sqlite3.Connection:
    conn = connect(db_path)
    migrate(conn)
    return conn


def audit(conn: sqlite3.Connection, actor: str, action: str,
          object_: str | None = None, detail: str | None = None) -> None:
    conn.execute(
        "INSERT INTO audit_log(at,actor,action,object,detail) VALUES(?,?,?,?,?)",
        (utc_iso(), actor, action, object_, detail),
    )


# ------------------------- stop switch & quotas -------------------------
def is_stopped(conn: sqlite3.Connection) -> tuple[bool, str | None]:
    row = conn.execute("SELECT stopped, reason FROM kill_switch WHERE id=1").fetchone()
    return (bool(row["stopped"]), row["reason"]) if row else (False, None)


def set_stopped(conn: sqlite3.Connection, stopped: bool, reason: str | None = None) -> None:
    conn.execute(
        "UPDATE kill_switch SET stopped=?, reason=?, changed_at=? WHERE id=1",
        (1 if stopped else 0, reason, utc_iso()),
    )


def requests_today(conn: sqlite3.Connection, provider: str) -> int:
    day = now_utc().strftime("%Y-%m-%d")
    row = conn.execute(
        "SELECT requests FROM api_usage WHERE day=? AND provider=?", (day, provider)
    ).fetchone()
    return int(row["requests"]) if row else 0


def budget_left(conn: sqlite3.Connection, provider: str, daily_cap: int) -> int:
    return max(0, daily_cap - requests_today(conn, provider))


def count_request(conn: sqlite3.Connection, provider: str, n: int = 1) -> None:
    day = now_utc().strftime("%Y-%m-%d")
    conn.execute(
        "INSERT INTO api_usage(day,provider,requests) VALUES(?,?,?) "
        "ON CONFLICT(day,provider) DO UPDATE SET requests = requests + excluded.requests",
        (day, provider, n),
    )


def pending_review_count(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM drafts WHERE status IN ('REVIEW_REQUIRED','CHANGES_REQUESTED')"
    ).fetchone()
    return int(row["c"])


def drafts_created_today(conn: sqlite3.Connection) -> int:
    day = now_utc().strftime("%Y-%m-%d")
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM drafts WHERE substr(created_at,1,10)=?", (day,)
    ).fetchone()
    return int(row["c"])
