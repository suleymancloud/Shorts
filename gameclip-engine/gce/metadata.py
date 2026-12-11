"""Title / description / hashtag generation from verified fields only.

Pattern:  GAME + CHARACTER + EVENT-OBSERVED-ON-SCREEN

Downgrade ladder, applied automatically:
    game + character + verified event   -> "Mobile Legends Miya Penta Kill"
    game + character, event unverified  -> "Mobile Legends Miya Gameplay"
    game only                           -> "Mobile Legends Gameplay"

No template here produces an SEO paragraph, a keyword pile, an unrelated game or
character name, or a claim ("world record", "rank 1") that footage cannot show.
Nothing generated here is ever burned into the video.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

# Platform limits. Verify against the platforms' own current docs before a real
# publish; see docs/SOURCES.md for the check log.
YT_TITLE_MAX = 100
YT_DESCRIPTION_MAX = 5000
IG_CAPTION_MAX = 2200
IG_HASHTAG_MAX = 30

# Events that are only true inside ONE continuous uncut take. A montage that
# stitches separate moments can never be labelled with these.
CONTINUITY_REQUIRED = {"penta_kill", "1v5", "clutch_win", "team_wipe",
                       "epic_escape", "close_call"}

# The owner writes the evidence note in the panel, and the panel is Turkish.
# Accepting only English phrases here would quietly downgrade a correctly
# evidenced clip, so both languages are recognised. Matching a phrase is not
# proof - it only means the note is ABOUT being alone against five, which is
# the distinction this check exists to draw.
ONE_V_FIVE_MARKERS = (
    "alone", "1v5", "1 v 5", "five living", "five alive",
    "tek başına", "tek basina", "tek kişi", "tek kisi",
    "beşine karşı", "besine karsi", "beş kişiye karşı", "bes kisiye karsi",
    "5 kişiye karşı", "5 kisiye karsi", "5'e karşı", "5e karsi",
)

# Claims refused outright: footage cannot establish them.
UNSUPPORTABLE_CLAIM = re.compile(
    r"\b(world\s*record|rank\s*1|#1\s*player|best\s+player\s+(in|of)\s+the\s+world|"
    r"global\s+rank\s*1|unbeatable|pro\s+player)\b",
    re.IGNORECASE,
)

GAME_HASHTAGS = {
    "Roblox": ["#Roblox", "#RobloxEdit"],
    "Brawl Stars": ["#BrawlStars", "#Supercell"],
    "Mobile Legends": ["#MobileLegends", "#MLBB"],
}
EVENT_HASHTAGS = {
    "penta_kill": "#PentaKill",
    "1v5": "#1v5",
    "clutch_win": "#ClutchWin",
}


class MetadataRefused(ValueError):
    """Raised when a caller tries to assert something the evidence does not support."""


@dataclass
class ClipFacts:
    game: str                                  # required; display name
    character: str | None = None
    event_code: str | None = None              # from events_vocab
    event_label: str | None = None
    event_evidence: str | None = None          # what was actually observed
    event_verified: bool = False               # a human or a proven detector said yes
    continuous_take: bool = True               # False for stitched montages
    mode: str | None = None
    experience: str | None = None
    kill_count: int | None = None              # observed kills, kept apart from 1v5
    attribution: str | None = None
    extra_license_note: str | None = None


@dataclass
class Metadata:
    game: str
    character: str | None
    event: str | None
    event_evidence: str | None
    verification_status: str                   # UNVERIFIED | NEEDS_OWNER_CHECK | VERIFIED
    youtube_title: str
    youtube_description: str
    instagram_caption: str
    hashtags: list[str] = field(default_factory=list)
    downgrades: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(self.__dict__, ensure_ascii=False, indent=2)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def build(facts: ClipFacts) -> Metadata:
    if not facts.game:
        raise MetadataRefused("game is required; nothing is published without it")

    downgrades: list[str] = []
    event_label = facts.event_label
    event_code = facts.event_code
    verified = facts.event_verified

    for value in (facts.event_label, facts.event_evidence):
        if value and UNSUPPORTABLE_CLAIM.search(value):
            raise MetadataRefused(
                f"claim {value!r} cannot be established from footage and is refused"
            )

    # 1v5 and "five kills" are different facts.
    if event_code == "1v5" and verified:
        ev = (facts.event_evidence or "").lower()
        if not any(m in ev for m in ONE_V_FIVE_MARKERS):
            verified = False
            downgrades.append(
                "1v5 not confirmed: a kill count is not evidence of being alone against five"
            )

    # A stitched montage cannot carry a single-take event.
    if event_code in CONTINUITY_REQUIRED and not facts.continuous_take:
        verified = False
        downgrades.append(
            f"{event_code} requires one continuous take; this edit is stitched from "
            "separate moments, so the event claim is dropped"
        )

    if event_code and not verified:
        downgrades.append(f"event {event_code!r} unverified -> falling back to 'Gameplay'")
        event_label, event_code = None, None

    # Character must be known before it can appear in a title.
    character = _clean(facts.character or "") or None
    if character is None and facts.character:
        downgrades.append("character blank after cleaning -> dropped")

    # ---- title ladder -------------------------------------------------
    parts = [facts.game]
    if character:
        parts.append(character)
    parts.append(event_label or "Gameplay")
    title = _clean(" ".join(parts))
    if len(title) > YT_TITLE_MAX:
        title = title[:YT_TITLE_MAX].rstrip()
        downgrades.append(f"title trimmed to {YT_TITLE_MAX} characters")

    if event_label:
        verification_status = "VERIFIED"
    elif facts.event_code:
        verification_status = "NEEDS_OWNER_CHECK"
    else:
        verification_status = "UNVERIFIED"

    # ---- hashtags: event tag only when the event survived -------------
    tags = list(GAME_HASHTAGS.get(facts.game, []))
    if character:
        tags.append("#" + re.sub(r"[^A-Za-z0-9]", "", character))
    if event_code and event_code in EVENT_HASHTAGS:
        tags.append(EVENT_HASHTAGS[event_code])
    seen: set[str] = set()
    tags = [t for t in tags if not (t.lower() in seen or seen.add(t.lower()))]
    if len(tags) > IG_HASHTAG_MAX:
        tags = tags[:IG_HASHTAG_MAX]
        downgrades.append(f"hashtags trimmed to {IG_HASHTAG_MAX}")

    # ---- bodies: short, then attribution ------------------------------
    body = title
    if facts.mode:
        body += f"\nMode: {facts.mode}"
    if facts.experience:
        body += f"\nExperience: {facts.experience}"

    tail_bits = [b for b in (facts.attribution, facts.extra_license_note) if b]
    tail = ("\n\n" + "\n".join(tail_bits)) if tail_bits else ""

    yt_description = (body + tail)[:YT_DESCRIPTION_MAX]
    ig_caption = (body + "\n\n" + " ".join(tags) + tail)[:IG_CAPTION_MAX]

    return Metadata(
        game=facts.game,
        character=character,
        event=event_label,
        event_evidence=facts.event_evidence,
        verification_status=verification_status,
        youtube_title=title,
        youtube_description=yt_description,
        instagram_caption=ig_caption,
        hashtags=tags,
        downgrades=downgrades,
    )
