"""Game taxonomy seed. Adding a game is data, not code.

Publisher policy state starts UNVERIFIED on purpose: it must be checked against
the publisher's own live policy page and recorded with evidence before any
footage of that game is treated as usable. A seeded URL is a pointer to check,
never a claim that permission exists.
"""
from __future__ import annotations

import json
import sqlite3

SEED: list[dict] = [
    {
        "slug": "roblox",
        "name": "Roblox",
        "publisher": "Roblox Corporation",
        "publisher_policy_url": "https://en.help.roblox.com/hc/en-us/articles/115004647846",
        "experiences": ["Unspecified"],
        "characters": [],
        "modes": [],
    },
    {
        "slug": "brawl-stars",
        "name": "Brawl Stars",
        "publisher": "Supercell",
        "publisher_policy_url": "https://supercell.com/en/fan-content-policy/",
        "experiences": [],
        "characters": ["Shelly", "Colt", "Bull", "Spike", "Leon", "Crow"],
        "modes": ["Gem Grab", "Showdown", "Brawl Ball", "Heist", "Knockout"],
    },
    {
        "slug": "mobile-legends",
        "name": "Mobile Legends",
        "publisher": "Moonton",
        "publisher_policy_url": "https://www.mobilelegends.com/en/termsservice",
        "experiences": [],
        "characters": ["Miya", "Layla", "Lancelot", "Gusion", "Fanny", "Franco"],
        "modes": ["Classic", "Ranked", "Brawl"],
    },
]

# Event vocabulary. `evidence_rule` states what must be observable on screen
# before the event may be written into a title. These are checked by a human in
# the panel until an automatic detector is proven against real footage.
EVENTS: list[dict] = [
    {"game": None, "code": "gameplay", "label": "Gameplay",
     "evidence_rule": "always allowed; the neutral fallback when nothing is verified"},
    {"game": "mobile-legends", "code": "penta_kill", "label": "Penta Kill",
     "evidence_rule": "five enemy kills credited to the tracked player within ONE continuous "
                      "uncut take, plus the on-screen Penta/Savage notification"},
    {"game": "mobile-legends", "code": "1v5", "label": "1v5",
     "evidence_rule": "tracked player alone against five living enemies in one continuous take; "
                      "five kills alone do NOT establish 1v5"},
    {"game": "brawl-stars", "code": "clutch_win", "label": "Clutch Win",
     "evidence_rule": "victory screen visible at the end of the same continuous take"},
    {"game": "brawl-stars", "code": "team_wipe", "label": "Team Wipe",
     "evidence_rule": "every member of the opposing team defeated inside ONE continuous "
                      "uncut take, with each defeat visible on screen; a scoreboard "
                      "shown afterwards is not enough on its own"},
    {"game": "roblox", "code": "epic_escape", "label": "Epic Escape",
     "evidence_rule": "the tracked player is caught or cornered and then gets away "
                      "within one continuous take; both the danger and the getaway "
                      "must be visible, not inferred from the aftermath"},
    {"game": "roblox", "code": "close_call", "label": "Close Call",
     "evidence_rule": "a near-failure the player survives, visible in one take"},
]


def seed(conn: sqlite3.Connection) -> None:
    for g in SEED:
        conn.execute(
            "INSERT INTO games(slug,name,publisher,publisher_policy_url,publisher_policy_state) "
            "VALUES(?,?,?,?, 'UNVERIFIED') ON CONFLICT(slug) DO UPDATE SET "
            "name=excluded.name, publisher=excluded.publisher, "
            "publisher_policy_url=excluded.publisher_policy_url",
            (g["slug"], g["name"], g["publisher"], g["publisher_policy_url"]),
        )
        gid = conn.execute("SELECT id FROM games WHERE slug=?", (g["slug"],)).fetchone()["id"]
        for name in g["characters"]:
            conn.execute(
                "INSERT OR IGNORE INTO characters(game_id,name,aliases) VALUES(?,?,?)",
                (gid, name, json.dumps([])),
            )
        for name in g["modes"]:
            conn.execute("INSERT OR IGNORE INTO game_modes(game_id,name) VALUES(?,?)", (gid, name))
        for name in g["experiences"]:
            conn.execute("INSERT OR IGNORE INTO experiences(game_id,name) VALUES(?,?)", (gid, name))

    for e in EVENTS:
        gid = None
        if e["game"]:
            row = conn.execute("SELECT id FROM games WHERE slug=?", (e["game"],)).fetchone()
            gid = row["id"] if row else None
        conn.execute(
            "INSERT OR IGNORE INTO events_vocab(game_id,code,label,evidence_rule) VALUES(?,?,?,?)",
            (gid, e["code"], e["label"], e["evidence_rule"]),
        )
