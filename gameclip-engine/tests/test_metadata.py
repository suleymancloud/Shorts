"""Title style rules. Nothing may be claimed that the footage does not show."""
import pytest

from gce.metadata import (IG_HASHTAG_MAX, YT_TITLE_MAX, ClipFacts, MetadataRefused,
                          build)

VERIFIED_PENTA = dict(
    game="Mobile Legends", character="Miya", event_code="penta_kill",
    event_label="Penta Kill", event_verified=True, continuous_take=True,
    event_evidence="Savage notification on screen at 00:12 within one uncut take",
)


def test_full_pattern():
    m = build(ClipFacts(**VERIFIED_PENTA))
    assert m.youtube_title == "Mobile Legends Miya Penta Kill"
    assert m.verification_status == "VERIFIED"
    assert "#PentaKill" in m.hashtags


def test_unverified_event_falls_back_to_gameplay():
    m = build(ClipFacts(game="Mobile Legends", character="Miya",
                        event_code="penta_kill", event_label="Penta Kill",
                        event_verified=False))
    assert m.youtube_title == "Mobile Legends Miya Gameplay"
    assert m.verification_status == "NEEDS_OWNER_CHECK"
    assert "#PentaKill" not in m.hashtags


def test_unknown_character_falls_back_to_game_only():
    m = build(ClipFacts(game="Mobile Legends"))
    assert m.youtube_title == "Mobile Legends Gameplay"
    assert m.verification_status == "UNVERIFIED"


def test_five_kills_is_not_evidence_of_1v5():
    m = build(ClipFacts(game="Mobile Legends", character="Miya", event_code="1v5",
                        event_label="1v5", event_verified=True,
                        event_evidence="5 kills counted on the scoreboard"))
    assert m.youtube_title == "Mobile Legends Miya Gameplay"
    assert any("1v5 not confirmed" in d for d in m.downgrades)


def test_1v5_accepted_when_evidence_states_alone_against_five():
    m = build(ClipFacts(game="Mobile Legends", character="Miya", event_code="1v5",
                        event_label="1v5", event_verified=True,
                        event_evidence="player alone against five living enemies, one take"))
    assert m.youtube_title == "Mobile Legends Miya 1v5"


def test_stitched_montage_cannot_claim_a_single_take_event():
    m = build(ClipFacts(**{**VERIFIED_PENTA, "continuous_take": False,
                           "event_evidence": "five kills from three separate moments"}))
    assert m.youtube_title == "Mobile Legends Miya Gameplay"
    assert any("continuous take" in d for d in m.downgrades)
    assert "#PentaKill" not in m.hashtags


@pytest.mark.parametrize("claim", ["World Record Penta", "Rank 1 Miya", "pro player clutch"])
def test_unsupportable_claims_are_refused(claim):
    with pytest.raises(MetadataRefused):
        build(ClipFacts(game="Mobile Legends", character="Miya",
                        event_code="penta_kill", event_label=claim, event_verified=True))


def test_game_is_required():
    with pytest.raises(MetadataRefused):
        build(ClipFacts(game=""))


def test_no_unrelated_game_or_keyword_pile():
    m = build(ClipFacts(**VERIFIED_PENTA))
    for foreign in ("Roblox", "Brawl Stars", "Free Fire", "PUBG"):
        assert foreign not in m.youtube_title
        assert foreign not in m.instagram_caption
    assert len(m.hashtags) <= IG_HASHTAG_MAX
    # short body, not an SEO paragraph
    assert len(m.youtube_description.splitlines()) <= 6


def test_attribution_is_kept_after_the_short_body():
    m = build(ClipFacts(**VERIFIED_PENTA, attribution="Footage: Creator | CC-BY-4.0"))
    assert m.youtube_description.startswith("Mobile Legends Miya Penta Kill")
    assert m.youtube_description.rstrip().endswith("CC-BY-4.0")


def test_title_length_capped():
    m = build(ClipFacts(game="Mobile Legends", character="M" * 200))
    assert len(m.youtube_title) <= YT_TITLE_MAX


def test_mode_and_experience_are_separate_fields():
    m = build(ClipFacts(game="Roblox", experience="Natural Disaster Survival",
                        mode="Classic"))
    assert m.youtube_title == "Roblox Gameplay"
    assert "Natural Disaster Survival" in m.youtube_description


# ---------------- the owner's own example titles, end to end ----------------
# These four are the titles the owner asked for by name. Each must be
# producible when the evidence supports it, and each must fall back to
# "Gameplay" when it does not.

def _title(**kw):
    from gce.metadata import ClipFacts, build
    base = dict(event_verified=True, continuous_take=True)
    return build(ClipFacts(**{**base, **kw})).youtube_title


def test_the_four_example_titles_are_producible():
    assert _title(game="Mobile Legends", character="Miya", event_code="1v5",
                  event_label="1v5",
                  event_evidence="Miya tek basina bes kisiye karsi kaldi") \
        == "Mobile Legends Miya 1v5"
    assert _title(game="Mobile Legends", character="Miya", event_code="penta_kill",
                  event_label="Penta Kill") == "Mobile Legends Miya Penta Kill"
    assert _title(game="Brawl Stars", character="Mortis", event_code="team_wipe",
                  event_label="Team Wipe") == "Brawl Stars Mortis Team Wipe"
    assert _title(game="Roblox", event_code="epic_escape",
                  event_label="Epic Escape") == "Roblox Epic Escape"


def test_turkish_evidence_counts_for_1v5_just_as_english_does():
    for ev in ("tek basina bes kisiye karsi", "tek başına 5 kişiye karşı",
               "alone against five living enemies"):
        assert _title(game="Mobile Legends", character="Miya", event_code="1v5",
                      event_label="1v5", event_evidence=ev).endswith("1v5"), ev


def test_a_kill_count_is_still_not_evidence_of_being_alone():
    assert _title(game="Mobile Legends", character="Miya", event_code="1v5",
                  event_label="1v5", event_evidence="bes kill aldi") \
        == "Mobile Legends Miya Gameplay"


def test_the_new_events_also_need_one_continuous_take():
    for code, label in (("team_wipe", "Team Wipe"), ("epic_escape", "Epic Escape")):
        out = _title(game="Brawl Stars", event_code=code, event_label=label,
                     continuous_take=False)
        assert out == "Brawl Stars Gameplay", code


def test_the_new_events_are_in_the_seeded_vocabulary(conn):
    codes = {r["code"] for r in conn.execute("SELECT code FROM events_vocab")}
    assert {"team_wipe", "epic_escape", "close_call"} <= codes
    rule = conn.execute(
        "SELECT evidence_rule FROM events_vocab WHERE code='team_wipe'").fetchone()
    assert "continuous" in rule["evidence_rule"]
