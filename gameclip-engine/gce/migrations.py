"""Additive, versioned migrations. Existing rows are never dropped or rewritten.

`schema.sql` creates everything with IF NOT EXISTS, so it is safe to re-run on a
populated database. Anything that must change an existing table lives here, is
numbered, and runs once.
"""
from __future__ import annotations

import sqlite3

# Columns of `assets` as of migration 1, in order. Used by the rebuild in 4.
ASSET_COLUMNS = (
    "id", "source_id", "path", "file_sha256", "bytes", "container", "duration_s",
    "width", "height", "fps", "has_audio", "integrity_ok", "integrity_detail",
    "fetched_at", "acquisition_method", "rights_basis", "rights_evidence_url",
    "attribution_text", "publish_scope", "publish_scope_reason", "processing_state",
    "processing_detail", "origin_url", "creator", "label", "permission_id",
)

ASSETS_REBUILD = """
CREATE TABLE assets_new (
    id           INTEGER PRIMARY KEY,
    -- nullable on purpose: a locally imported file or an owner recording has no
    -- discovered source page, and must still be processable
    source_id    INTEGER REFERENCES sources(id) ON DELETE CASCADE,
    path         TEXT NOT NULL,
    file_sha256  TEXT NOT NULL UNIQUE,
    bytes        INTEGER NOT NULL,
    container    TEXT,
    duration_s   REAL,
    width        INTEGER,
    height       INTEGER,
    fps          REAL,
    has_audio    INTEGER NOT NULL DEFAULT 0,
    integrity_ok INTEGER NOT NULL DEFAULT 0,
    integrity_detail TEXT,
    fetched_at   TEXT NOT NULL,
    acquisition_method TEXT NOT NULL DEFAULT 'UNKNOWN',
    rights_basis TEXT NOT NULL DEFAULT 'UNKNOWN',
    rights_evidence_url TEXT,
    attribution_text TEXT,
    publish_scope TEXT NOT NULL DEFAULT 'UNKNOWN',
    publish_scope_reason TEXT,
    processing_state TEXT NOT NULL DEFAULT 'IMPORTED',
    processing_detail TEXT,
    origin_url   TEXT,
    creator      TEXT,
    label        TEXT,
    permission_id INTEGER REFERENCES permission_requests(id)
);
"""


def _rebuild_assets_nullable_source(conn: sqlite3.Connection) -> None:
    """Make assets.source_id nullable without losing a single row.

    SQLite cannot drop a NOT NULL with ALTER TABLE, so the table is rebuilt and
    the rows are copied across. Idempotent: if source_id is already nullable
    this does nothing.
    """
    info = {r[1]: r for r in conn.execute("PRAGMA table_info(assets)")}
    if "source_id" not in info:
        return
    if info["source_id"][3] == 0:       # notnull flag already clear
        return

    before = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
    cols = ", ".join(c for c in ASSET_COLUMNS if c in info)
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        conn.execute("BEGIN")
        # executescript() would commit the open transaction, so a single
        # execute() is used and a half-built table from a failed run is cleared.
        conn.execute("DROP TABLE IF EXISTS assets_new")
        conn.execute(ASSETS_REBUILD)
        conn.execute(f"INSERT INTO assets_new ({cols}) SELECT {cols} FROM assets")
        conn.execute("DROP TABLE assets")
        conn.execute("ALTER TABLE assets_new RENAME TO assets")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_state "
                     "ON assets(processing_state)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_scope "
                     "ON assets(publish_scope)")
        after = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
        if after != before:
            raise RuntimeError(
                f"assets rebuild would lose rows ({before} -> {after}); rolled back")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys=ON")


# version -> callable, for changes plain SQL cannot express
def _separate_simulated_from_real(conn: sqlite3.Connection) -> None:
    """Backfill the real/simulated split onto rows that predate it.

    Two things went wrong before this migration existed and are corrected here,
    without deleting anything:

      * the synthetic test clip sat in `assets` with nothing but a free-text
        label to distinguish it, so every gate had to parse prose;
      * a DRY_RUN exercise wrote a `publications` row carrying the invented id
        `yt-simulated-1`, which is indistinguishable from a real YouTube video
        id to anything that only reads the column.
    """
    cols = _columns(conn, "assets")
    if "is_technical_test" in cols:
        conn.execute(
            "UPDATE assets SET is_technical_test=1 "
            "WHERE is_technical_test=0 AND ("
            "  UPPER(COALESCE(label,'')) LIKE '%TECHNICAL TEST%'"
            "  OR UPPER(COALESCE(label,'')) LIKE '%TECHNICAL_TEST%')")

    cols = _columns(conn, "publications")
    if "is_simulated" in cols:
        conn.execute(
            "UPDATE publications SET is_simulated=1 "
            "WHERE is_simulated=0 AND ("
            "  remote_media_id LIKE 'yt-simulated%'"
            "  OR remote_media_id LIKE 'ig-simulated%'"
            "  OR remote_media_id LIKE 'dryrun://%'"
            "  OR remote_media_id LIKE '%simulated%'"
            "  OR remote_media_id LIKE '%-test-%')")
        # An intent whose only publication is simulated has not really been
        # published. Send it back to PENDING so the truth is in the state too.
        conn.execute(
            "UPDATE publish_intents SET state='PENDING', "
            "last_error='reset by migration 5: its only publication was a DRY_RUN "
            "simulation, so this intent was never really published' "
            "WHERE state='PUBLISHED' AND id IN ("
            "  SELECT intent_id FROM publications WHERE is_simulated=1) "
            "AND id NOT IN (SELECT intent_id FROM publications WHERE is_simulated=0)")


# Run BEFORE the migration's statements.
CALLABLE_MIGRATIONS = {4: _rebuild_assets_nullable_source}

# Run AFTER them, for backfills that need the new columns to exist.
POST_MIGRATIONS = {5: _separate_simulated_from_real}


MIGRATIONS: list[tuple[int, str, list[str]]] = [
    (
        1,
        "assets: carry the acquisition method, the rights basis and the publish scope",
        [
            # how the file was obtained, recorded on the file itself
            "ALTER TABLE assets ADD COLUMN acquisition_method TEXT NOT NULL DEFAULT 'UNKNOWN'",
            # what permits the use: open_licence | creator_permission | own_recording |
            # provider_terms | UNKNOWN
            "ALTER TABLE assets ADD COLUMN rights_basis TEXT NOT NULL DEFAULT 'UNKNOWN'",
            "ALTER TABLE assets ADD COLUMN rights_evidence_url TEXT",
            "ALTER TABLE assets ADD COLUMN attribution_text TEXT",
            # UNKNOWN | LOCAL_ONLY | PUBLISHABLE
            # LOCAL_ONLY means: editing and a private preview are allowed, publishing is not.
            "ALTER TABLE assets ADD COLUMN publish_scope TEXT NOT NULL DEFAULT 'UNKNOWN'",
            "ALTER TABLE assets ADD COLUMN publish_scope_reason TEXT",
            # IMPORTED | ANALYZED | RENDERED | FAILED
            "ALTER TABLE assets ADD COLUMN processing_state TEXT NOT NULL DEFAULT 'IMPORTED'",
            "ALTER TABLE assets ADD COLUMN processing_detail TEXT",
            # where it came from, even when there is no sources row (local import)
            "ALTER TABLE assets ADD COLUMN origin_url TEXT",
            "ALTER TABLE assets ADD COLUMN creator TEXT",
            # a free-text marker, e.g. TECHNICAL_TEST, so synthetic media can never be
            # mistaken for real footage anywhere in the system
            "ALTER TABLE assets ADD COLUMN label TEXT",
            "ALTER TABLE assets ADD COLUMN permission_id INTEGER REFERENCES "
            "permission_requests(id)",
            "CREATE INDEX IF NOT EXISTS idx_assets_state ON assets(processing_state)",
            "CREATE INDEX IF NOT EXISTS idx_assets_scope ON assets(publish_scope)",
        ],
    ),
    (
        2,
        "sources: allow a candidate to be parked for want of an acquisition route",
        [
            "ALTER TABLE sources ADD COLUMN parked_at TEXT",
            "ALTER TABLE sources ADD COLUMN parked_reason TEXT",
        ],
    ),
    (
        3,
        "drafts: record the layout used and whether publishing is open for them",
        [
            "ALTER TABLE drafts ADD COLUMN layout TEXT",
            "ALTER TABLE drafts ADD COLUMN publish_blocked_reason TEXT",
        ],
    ),
    (
        4,
        "assets.source_id becomes nullable so local imports and own recordings work",
        [],   # done by CALLABLE_MIGRATIONS[4]
    ),
    (
        5,
        "keep a simulation from ever reading as a real publication",
        [
            # A synthetic clip is marked in a column, not in prose. Gates read this.
            "ALTER TABLE assets ADD COLUMN is_technical_test INTEGER NOT NULL DEFAULT 0",
            # 1 = written by DRY_RUN or a test. Such a row is never evidence that
            # anything reached a platform.
            "ALTER TABLE publications ADD COLUMN is_simulated INTEGER NOT NULL DEFAULT 0",
            # which code path produced it: dry_run | test | youtube_api | instagram_graph
            "ALTER TABLE publications ADD COLUMN produced_by TEXT NOT NULL DEFAULT 'unknown'",
            "CREATE INDEX IF NOT EXISTS idx_pub_simulated ON publications(is_simulated)",
            "CREATE INDEX IF NOT EXISTS idx_assets_testflag ON assets(is_technical_test)",
        ],
    ),
]


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def applied(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM meta WHERE key='migration_version'").fetchone()
    return int(row["value"]) if row else 0


def run(conn: sqlite3.Connection) -> list[int]:
    """Apply pending migrations. Returns the versions actually applied."""
    done: list[int] = []
    current = applied(conn)
    for version, _title, statements in MIGRATIONS:
        if version <= current:
            continue
        fn = CALLABLE_MIGRATIONS.get(version)
        if fn is not None:
            fn(conn)
        for sql in statements:
            try:
                conn.execute(sql)
            except sqlite3.OperationalError as e:
                # Re-running an ALTER on a column that already exists is not an error:
                # the database simply already has what this migration wanted.
                if "duplicate column name" in str(e).lower():
                    continue
                raise
        post = POST_MIGRATIONS.get(version)
        if post is not None:
            post(conn)
        conn.execute(
            "INSERT INTO meta(key,value) VALUES('migration_version',?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(version),),
        )
        done.append(version)
    return done
