"""Creator permission workflow and format research.

Why this module exists: for Roblox, Brawl Stars and Mobile Legends there is
almost no openly licensed footage, and an uploader's licence would not cover the
game publisher's rights anyway. The two routes that actually work are
(a) footage whose recorder explicitly permits this use, recorded with evidence,
and (b) footage the owner recorded themselves. This module handles (a).

Nothing here downloads anything. A permission only counts once a reply has been
recorded with an explicit scope; silence is never consent.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from .timeutil import utc_iso

CONTACT_ROUTES = {"youtube_about", "ig_dm", "email", "other"}

# The message asks for exactly the three scopes the project needs, names the
# channel, and makes refusing easy. It never implies permission already exists.
REQUEST_TEMPLATE = """\
Hi {creator},

I run a short-form {game} channel and I would like to use a few seconds of your
gameplay footage in vertical edits (YouTube Shorts and Instagram Reels).

I am asking for permission to:
  1. edit short excerpts from your footage,
  2. republish those edits on my own channels,
  3. keep them up if those channels are later monetised.

You would be credited in the description of every video, with a link to your
channel. If you would rather I did not, just say no and that is the end of it -
I will not use anything without a clear yes.

If you are happy with it, could you reply confirming those three points, and let
me know how you would prefer to send a file (a direct link, a cloud folder, or
anything that suits you)?

Thanks either way,
{owner}
"""


@dataclass
class Grant:
    """What a creator actually agreed to. Every field defaults to no."""
    commercial_edit: bool = False
    republish: bool = False
    monetise: bool = False
    attribution_required: bool = True

    @property
    def sufficient(self) -> bool:
        """The project needs all three; attribution is a condition, not a blocker."""
        return self.commercial_edit and self.republish and self.monetise


def draft_request(conn: sqlite3.Connection, *, creator: str, game_slug: str,
                  contact_route: str, contact_value: str | None = None,
                  channel_url: str | None = None,
                  discovered_via: str | None = None) -> int:
    if contact_route not in CONTACT_ROUTES:
        raise ValueError(f"contact_route must be one of {sorted(CONTACT_ROUTES)}")
    row = conn.execute("SELECT id FROM games WHERE slug=?", (game_slug,)).fetchone()
    if row is None:
        raise ValueError(f"unknown game slug {game_slug!r}")
    conn.execute(
        "INSERT INTO permission_requests(creator,contact_route,contact_value,game_id,"
        "discovered_via,channel_url,state) VALUES(?,?,?,?,?,?, 'DRAFT') "
        "ON CONFLICT(creator,game_id) DO NOTHING",
        (creator, contact_route, contact_value, row["id"], discovered_via, channel_url),
    )
    got = conn.execute(
        "SELECT id FROM permission_requests WHERE creator=? AND game_id=?",
        (creator, row["id"]),
    ).fetchone()
    return int(got["id"])


def render_message(conn: sqlite3.Connection, request_id: int, owner_name: str) -> str:
    row = conn.execute(
        "SELECT p.creator, g.name AS game FROM permission_requests p "
        "LEFT JOIN games g ON g.id=p.game_id WHERE p.id=?", (request_id,)).fetchone()
    if row is None:
        raise ValueError("no such permission request")
    return REQUEST_TEMPLATE.format(creator=row["creator"], game=row["game"] or "gameplay",
                                   owner=owner_name)


def mark_sent(conn: sqlite3.Connection, request_id: int) -> None:
    conn.execute(
        "UPDATE permission_requests SET state='SENT', requested_at=? "
        "WHERE id=? AND state='DRAFT'", (utc_iso(), request_id))


def record_reply(conn: sqlite3.Connection, request_id: int, *, granted: bool,
                 grant: Grant | None = None, evidence_url: str | None = None,
                 evidence_note: str | None = None, file_delivery: str | None = None,
                 expires_at: str | None = None) -> str:
    """Record what the creator actually said. Returns the resulting state.

    A grant without stored evidence is refused: an unevidenced claim of
    permission is exactly what this project must never rely on.
    """
    if not granted:
        conn.execute(
            "UPDATE permission_requests SET state='REFUSED', reply_at=?, evidence_url=?, "
            "evidence_note=? WHERE id=?",
            (utc_iso(), evidence_url, evidence_note, request_id))
        return "REFUSED"

    if not (evidence_url or evidence_note):
        raise ValueError(
            "a granted permission needs stored evidence (a reply link or the reply text)")
    g = grant or Grant()
    conn.execute(
        "UPDATE permission_requests SET state='GRANTED', reply_at=?, "
        "scope_commercial_edit=?, scope_republish=?, scope_monetise=?, "
        "attribution_required=?, file_delivery=?, evidence_url=?, evidence_note=?, "
        "expires_at=? WHERE id=?",
        (utc_iso(), int(g.commercial_edit), int(g.republish), int(g.monetise),
         int(g.attribution_required), file_delivery, evidence_url, evidence_note,
         expires_at, request_id))
    return "GRANTED"


def usable_permission(conn: sqlite3.Connection, request_id: int) -> tuple[bool, str]:
    """Is this permission enough to treat a source as uploader-side cleared?"""
    r = conn.execute("SELECT * FROM permission_requests WHERE id=?",
                     (request_id,)).fetchone()
    if r is None:
        return False, "no such permission request"
    if r["state"] != "GRANTED":
        return False, f"state is {r['state']}, not GRANTED"
    if not (r["evidence_url"] or r["evidence_note"]):
        return False, "no stored evidence"
    if r["expires_at"] and r["expires_at"] <= utc_iso():
        return False, f"permission expired at {r['expires_at']}"
    missing = [name for name, col in (
        ("commercial edit", "scope_commercial_edit"),
        ("republish", "scope_republish"),
        ("monetise", "scope_monetise")) if not r[col]]
    if missing:
        return False, "permission does not cover: " + ", ".join(missing)
    return True, "granted, evidenced, covers edit + republish + monetise"


def attach(conn: sqlite3.Connection, source_id: int, request_id: int) -> None:
    ok, why = usable_permission(conn, request_id)
    if not ok:
        raise ValueError(f"refusing to attach an insufficient permission: {why}")
    conn.execute(
        "INSERT INTO source_permission(source_id,permission_id) VALUES(?,?) "
        "ON CONFLICT(source_id) DO UPDATE SET permission_id=excluded.permission_id",
        (source_id, request_id))


# ------------------------- format research -------------------------
def record_format_reference(conn: sqlite3.Connection, *, platform: str, page_url: str,
                            game_slug: str | None = None, **measures) -> int:
    """Store what a reference reel's FORMAT looks like. No file, ever.

    There is deliberately no column for a local path: this table cannot be used
    to feed frames or audio from someone else's video into a render.
    """
    gid = None
    if game_slug:
        row = conn.execute("SELECT id FROM games WHERE slug=?", (game_slug,)).fetchone()
        gid = row["id"] if row else None
    allowed = ("duration_s", "shot_count", "hook_s", "cuts_per_10s",
               "title_pattern", "notes")
    bad = set(measures) - set(allowed)
    if bad:
        raise ValueError(f"unknown measure(s): {sorted(bad)}")
    cols = ["platform", "page_url", "game_id", "observed_at"] + list(measures)
    vals = [platform, page_url, gid, utc_iso()] + [measures[k] for k in measures]
    conn.execute(
        f"INSERT INTO format_references({','.join(cols)}) "
        f"VALUES({','.join('?' * len(cols))}) ON CONFLICT(page_url) DO NOTHING", vals)
    return int(conn.execute("SELECT id FROM format_references WHERE page_url=?",
                            (page_url,)).fetchone()["id"])
