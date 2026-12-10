-- GameClip Engine schema. SQLite is the single source of truth for every
-- work state and every approval. Drive/filesystem location never implies state.
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- ============================ game taxonomy ============================
-- Game, character, mode and Roblox experience are deliberately separate
-- tables so a new game can be added without touching code.
CREATE TABLE IF NOT EXISTS games (
    id          INTEGER PRIMARY KEY,
    slug        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    publisher   TEXT NOT NULL,
    -- publisher-level permission is tracked apart from any uploader permission
    publisher_policy_url   TEXT,
    publisher_policy_state TEXT NOT NULL DEFAULT 'UNVERIFIED'
        CHECK (publisher_policy_state IN
               ('UNVERIFIED','PERMITS_WITH_CONDITIONS','PERMITS','RESTRICTED','FORBIDS')),
    publisher_policy_checked_at TEXT,
    enabled     INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS characters (
    id      INTEGER PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    name    TEXT NOT NULL,
    aliases TEXT NOT NULL DEFAULT '[]',
    UNIQUE (game_id, name)
);

CREATE TABLE IF NOT EXISTS game_modes (
    id      INTEGER PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    name    TEXT NOT NULL,
    UNIQUE (game_id, name)
);

-- Roblox "experience" (a game inside Roblox) is its own axis.
CREATE TABLE IF NOT EXISTS experiences (
    id      INTEGER PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    name    TEXT NOT NULL,
    UNIQUE (game_id, name)
);

CREATE TABLE IF NOT EXISTS events_vocab (
    id       INTEGER PRIMARY KEY,
    game_id  INTEGER REFERENCES games(id) ON DELETE CASCADE,
    code     TEXT NOT NULL,          -- e.g. penta_kill, 1v5, clutch_win
    label    TEXT NOT NULL,          -- e.g. "Penta Kill"
    -- what must be observable on screen before this event may be claimed
    evidence_rule TEXT NOT NULL,
    UNIQUE (game_id, code)
);

-- ====================== discovery & quota accounting =====================
CREATE TABLE IF NOT EXISTS search_profiles (
    id        INTEGER PRIMARY KEY,
    game_id   INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    provider  TEXT NOT NULL,         -- wikimedia | archiveorg | youtube_cc
    query     TEXT NOT NULL,
    enabled   INTEGER NOT NULL DEFAULT 1,
    notes     TEXT,
    UNIQUE (game_id, provider, query)
);

-- Daily request ceiling, enforced before every outbound discovery call.
CREATE TABLE IF NOT EXISTS api_usage (
    day      TEXT NOT NULL,          -- UTC date, YYYY-MM-DD
    provider TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, provider)
);

CREATE TABLE IF NOT EXISTS scan_runs (
    id            INTEGER PRIMARY KEY,
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    provider      TEXT NOT NULL,
    requests_made INTEGER NOT NULL DEFAULT 0,
    candidates    INTEGER NOT NULL DEFAULT 0,
    usable        INTEGER NOT NULL DEFAULT 0,
    pending       INTEGER NOT NULL DEFAULT 0,
    rejected      INTEGER NOT NULL DEFAULT 0,
    outcome       TEXT NOT NULL DEFAULT 'running',
    detail        TEXT
);

-- ============================== sources ================================
-- Three independent axes, never collapsed into one boolean:
--   discovery (we found it) / rights (we may edit+publish) / acquisition (we may fetch the file)
CREATE TABLE IF NOT EXISTS sources (
    id              INTEGER PRIMARY KEY,
    discovered_at   TEXT NOT NULL,
    provider        TEXT NOT NULL,
    page_url        TEXT NOT NULL UNIQUE,      -- dedupe: one row per source page
    file_url        TEXT,
    title_hint      TEXT,                      -- a hint only, never event evidence
    creator         TEXT,
    game_id         INTEGER REFERENCES games(id),
    character_id    INTEGER REFERENCES characters(id),
    mode_id         INTEGER REFERENCES game_modes(id),
    experience_id   INTEGER REFERENCES experiences(id),

    license_code    TEXT,                      -- e.g. CC-BY-4.0, CC0-1.0, PD, PERMISSION
    license_url     TEXT,
    commercial_edit_ok   TEXT NOT NULL DEFAULT 'UNKNOWN'
        CHECK (commercial_edit_ok IN ('UNKNOWN','YES','NO')),
    redistribute_ok      TEXT NOT NULL DEFAULT 'UNKNOWN'
        CHECK (redistribute_ok IN ('UNKNOWN','YES','NO')),
    acquisition_method   TEXT NOT NULL DEFAULT 'UNKNOWN',  -- direct_file | api_export | UNKNOWN
    acquisition_allowed  TEXT NOT NULL DEFAULT 'UNKNOWN'
        CHECK (acquisition_allowed IN ('UNKNOWN','YES','NO')),
    music_status    TEXT NOT NULL DEFAULT 'UNKNOWN'
        CHECK (music_status IN ('UNKNOWN','NONE','GAME_AUDIO_ONLY','LICENSED_FREE','THIRD_PARTY')),
    attribution_text TEXT,
    checked_at      TEXT,
    status          TEXT NOT NULL DEFAULT 'SOURCE_REVIEW_REQUIRED'
        CHECK (status IN ('SOURCE_REVIEW_REQUIRED','USABLE','REJECTED')),
    status_reason   TEXT
);
CREATE INDEX IF NOT EXISTS idx_sources_status ON sources(status);

CREATE TABLE IF NOT EXISTS rights_evidence (
    id         INTEGER PRIMARY KEY,
    source_id  INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,   -- license_tag | policy_page | explicit_permission | api_field
    url        TEXT,
    snippet    TEXT,            -- untrusted text, stored verbatim, never executed
    captured_at TEXT NOT NULL
);

-- ============================== assets =================================
CREATE TABLE IF NOT EXISTS assets (
    id           INTEGER PRIMARY KEY,
    source_id    INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    path         TEXT NOT NULL,
    file_sha256  TEXT NOT NULL UNIQUE,   -- dedupe: same bytes never processed twice
    bytes        INTEGER NOT NULL,
    container    TEXT,
    duration_s   REAL,
    width        INTEGER,
    height       INTEGER,
    fps          REAL,
    has_audio    INTEGER NOT NULL DEFAULT 0,
    integrity_ok INTEGER NOT NULL DEFAULT 0,
    integrity_detail TEXT,
    fetched_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS clip_candidates (
    id         INTEGER PRIMARY KEY,
    asset_id   INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    start_s    REAL NOT NULL,
    end_s      REAL NOT NULL,
    score      REAL NOT NULL DEFAULT 0,
    signals    TEXT NOT NULL DEFAULT '{}',   -- measured signals, not conclusions
    UNIQUE (asset_id, start_s, end_s)        -- dedupe: same range never re-proposed
);

-- ============================== drafts =================================
CREATE TABLE IF NOT EXISTS drafts (
    id            INTEGER PRIMARY KEY,
    asset_id      INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    candidate_id  INTEGER REFERENCES clip_candidates(id),
    edit_profile  TEXT NOT NULL,   -- single_moment | short_montage | verified_streak
    version       INTEGER NOT NULL DEFAULT 1,
    video_path    TEXT,
    video_sha256  TEXT,
    audio_sha256  TEXT,
    preview_path  TEXT,
    edit_plan     TEXT,            -- edit_plan.json
    qa_report     TEXT,            -- qa_report.json
    status        TEXT NOT NULL DEFAULT 'DRAFT'
        CHECK (status IN ('DRAFT','RENDERING','REVIEW_REQUIRED','CHANGES_REQUESTED',
                          'REJECTED','APPROVED','QUEUED','PUBLISHING','DONE','FAILED')),
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    UNIQUE (asset_id, candidate_id, edit_profile, version)
);
CREATE INDEX IF NOT EXISTS idx_drafts_status ON drafts(status);

CREATE TABLE IF NOT EXISTS draft_metadata (
    draft_id            INTEGER PRIMARY KEY REFERENCES drafts(id) ON DELETE CASCADE,
    game                TEXT,
    character           TEXT,
    event               TEXT,
    event_evidence      TEXT,       -- what was actually observed, or null
    verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED'
        CHECK (verification_status IN ('UNVERIFIED','NEEDS_OWNER_CHECK','VERIFIED')),
    youtube_title       TEXT NOT NULL,
    youtube_description TEXT NOT NULL,
    instagram_caption   TEXT NOT NULL,
    hashtags            TEXT NOT NULL DEFAULT '[]',
    edited_by_owner     INTEGER NOT NULL DEFAULT 0,
    updated_at          TEXT NOT NULL
);

-- ============================= approvals ===============================
-- An approval is bound to a content hash. Any material change invalidates it.
CREATE TABLE IF NOT EXISTS approvals (
    id             INTEGER PRIMARY KEY,
    draft_id       INTEGER NOT NULL REFERENCES drafts(id) ON DELETE CASCADE,
    package_hash   TEXT NOT NULL,   -- video+audio+text+targets+window, see approval.py
    video_sha256   TEXT NOT NULL,
    draft_version  INTEGER NOT NULL,
    targets        TEXT NOT NULL,   -- JSON [{platform, account_id}]
    publish_from   TEXT,            -- UTC window start
    publish_to     TEXT,            -- UTC window end
    approved_by    TEXT NOT NULL,   -- authenticated panel session subject
    approved_at    TEXT NOT NULL,
    session_id     TEXT NOT NULL,   -- which panel session granted it
    revoked_at     TEXT,
    revoke_reason  TEXT
);
CREATE INDEX IF NOT EXISTS idx_approvals_draft ON approvals(draft_id);

-- ====================== publishing: one intent per target ===============
-- The UNIQUE constraint is the duplicate-publish guard. A restart, a retry or a
-- re-render can never create a second intent for the same approval+account.
CREATE TABLE IF NOT EXISTS publish_intents (
    id           INTEGER PRIMARY KEY,
    approval_id  INTEGER NOT NULL REFERENCES approvals(id) ON DELETE CASCADE,
    platform     TEXT NOT NULL CHECK (platform IN ('youtube','instagram')),
    account_id   TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    state        TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (state IN ('PENDING','IN_PROGRESS','PUBLISH_UNKNOWN','PUBLISHED',
                         'FAILED','CANCELLED')),
    not_before   TEXT,
    attempts     INTEGER NOT NULL DEFAULT 0,
    last_error   TEXT,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    UNIQUE (approval_id, platform, account_id)
);
CREATE INDEX IF NOT EXISTS idx_intents_state ON publish_intents(state);

-- Remote handles are recorded BEFORE the call, so a lost response can be
-- reconciled by asking the platform instead of uploading again.
CREATE TABLE IF NOT EXISTS publish_attempts (
    id                INTEGER PRIMARY KEY,
    intent_id         INTEGER NOT NULL REFERENCES publish_intents(id) ON DELETE CASCADE,
    attempt_no        INTEGER NOT NULL,
    phase             TEXT NOT NULL,  -- upload_session | container | processing | publish
    remote_handle     TEXT,           -- resumable session URI / IG container id
    request_sent_at   TEXT NOT NULL,
    response_at       TEXT,
    outcome           TEXT NOT NULL DEFAULT 'UNKNOWN',
    detail            TEXT,
    UNIQUE (intent_id, attempt_no, phase)
);

CREATE TABLE IF NOT EXISTS publications (
    id              INTEGER PRIMARY KEY,
    intent_id       INTEGER NOT NULL UNIQUE REFERENCES publish_intents(id) ON DELETE CASCADE,
    platform        TEXT NOT NULL,
    remote_media_id TEXT NOT NULL,
    permalink       TEXT,
    privacy         TEXT,
    published_at    TEXT NOT NULL,
    verified_at     TEXT,
    UNIQUE (platform, remote_media_id)
);

CREATE TABLE IF NOT EXISTS metrics_snapshots (
    id              INTEGER PRIMARY KEY,
    publication_id  INTEGER NOT NULL REFERENCES publications(id) ON DELETE CASCADE,
    captured_at     TEXT NOT NULL,
    payload         TEXT NOT NULL
);

-- ========================= panel sessions & audit =======================
CREATE TABLE IF NOT EXISTS panel_sessions (
    id          TEXT PRIMARY KEY,
    subject     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    revoked_at  TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY,
    at         TEXT NOT NULL,
    actor      TEXT NOT NULL,   -- 'owner:<subject>' | 'system'
    action     TEXT NOT NULL,
    object     TEXT,
    detail     TEXT
);

-- Operator stop switch, checked immediately before every outbound call.
CREATE TABLE IF NOT EXISTS kill_switch (
    id        INTEGER PRIMARY KEY CHECK (id = 1),
    stopped   INTEGER NOT NULL DEFAULT 0,
    reason    TEXT,
    changed_at TEXT
);
INSERT OR IGNORE INTO kill_switch (id, stopped, reason, changed_at)
VALUES (1, 0, NULL, NULL);

-- ===================== creator permission workflow ======================
-- The legitimate route to real footage of a specific game: ask the person who
-- recorded it. A request is only evidence once a reply is recorded with its
-- scope. An unanswered request grants nothing.
CREATE TABLE IF NOT EXISTS permission_requests (
    id            INTEGER PRIMARY KEY,
    creator       TEXT NOT NULL,
    contact_route TEXT NOT NULL,     -- youtube_about | ig_dm | email | other
    contact_value TEXT,
    game_id       INTEGER REFERENCES games(id),
    discovered_via TEXT,             -- which provider surfaced this creator
    channel_url   TEXT,
    requested_at  TEXT,
    reply_at      TEXT,
    state         TEXT NOT NULL DEFAULT 'DRAFT'
        CHECK (state IN ('DRAFT','SENT','GRANTED','REFUSED','NO_REPLY','WITHDRAWN')),
    -- what exactly was granted; all default to no
    scope_commercial_edit INTEGER NOT NULL DEFAULT 0,
    scope_republish       INTEGER NOT NULL DEFAULT 0,
    scope_monetise        INTEGER NOT NULL DEFAULT 0,
    attribution_required  INTEGER NOT NULL DEFAULT 1,
    file_delivery  TEXT,             -- how the creator will hand over the file
    evidence_url   TEXT,             -- stored reply, screenshot, mail archive
    evidence_note  TEXT,
    expires_at     TEXT,
    UNIQUE (creator, game_id)
);
CREATE INDEX IF NOT EXISTS idx_perm_state ON permission_requests(state);

-- Links a source to the permission that covers it.
CREATE TABLE IF NOT EXISTS source_permission (
    source_id     INTEGER PRIMARY KEY REFERENCES sources(id) ON DELETE CASCADE,
    permission_id INTEGER NOT NULL REFERENCES permission_requests(id) ON DELETE CASCADE
);

-- ===================== format research (no re-upload) ===================
-- A reference reel is studied for its FORMAT only: pacing, shot count, hook
-- length, title pattern. No frame, no audio and no file from it may enter a
-- render. Enforced by having no file path column at all.
CREATE TABLE IF NOT EXISTS format_references (
    id            INTEGER PRIMARY KEY,
    platform      TEXT NOT NULL,
    page_url      TEXT NOT NULL UNIQUE,
    game_id       INTEGER REFERENCES games(id),
    observed_at   TEXT NOT NULL,
    duration_s    REAL,
    shot_count    INTEGER,
    hook_s        REAL,
    cuts_per_10s  REAL,
    title_pattern TEXT,
    notes         TEXT
);
