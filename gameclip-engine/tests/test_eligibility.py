"""Rights and monetisation stay separate, and UNKNOWN stays UNKNOWN.

The point of these tests is to stop a later change from collapsing four
questions into one cheerful verdict, and to stop the report from ever
claiming money is coming.
"""
from __future__ import annotations

import pytest

from gce import db, eligibility as el


# ---------------------------------------------------------------- reuse axis
@pytest.mark.parametrize("code,expect", [
    ("CC0-1.0", "YES"),
    ("CC-BY-4.0", "YES"),
    ("CC-BY-SA-4.0", "YES"),
    ("PERMISSION", "YES"),
    ("CC-BY-NC-4.0", "NO"),
    ("CC-BY-ND-4.0", "NO"),
])
def test_a_recognised_licence_decides_the_reuse_axis(code, expect):
    got, notes = el.reuse_standing(code, "YES", "YES")
    assert got == expect, notes


@pytest.mark.parametrize("code", ["", None, "SOME-NEW-LICENCE"])
def test_an_unrecognised_licence_alone_is_never_a_yes(code):
    """With nothing verified, an unknown licence must stay unknown."""
    got, notes = el.reuse_standing(code, "UNKNOWN", "UNKNOWN")
    assert got == "UNKNOWN", notes


@pytest.mark.parametrize("code", ["", None, "SOME-NEW-LICENCE"])
def test_a_human_can_override_an_unrecognised_licence(code):
    """Both fields set to YES by hand is a deliberate decision, and the note
    says exactly that, so nobody later mistakes it for a licence check."""
    got, notes = el.reuse_standing(code, "YES", "YES")
    assert got == "YES"
    assert "elle" in " ".join(notes)


def test_a_permissive_licence_still_needs_the_record_to_agree():
    """A CC-BY tag alone is a claim; the stored fields are the verification."""
    got, notes = el.reuse_standing("CC-BY-4.0", "UNKNOWN", "UNKNOWN")
    assert got == "UNKNOWN"
    assert "dogrulanmadi" in " ".join(notes)


def test_a_stored_no_beats_a_permissive_licence():
    got, _ = el.reuse_standing("CC0-1.0", "NO", "YES")
    assert got == "NO"


# ---------------------------------------------------- acquisition axis
def test_discovery_only_sources_are_not_downloadable():
    """Dailymotion, RUTUBE and YouTube arrive exactly like this."""
    got, notes = el.acquisition_standing("UNKNOWN", "UNKNOWN", None)
    assert got == "UNKNOWN"
    assert "yalniz kesif" in " ".join(notes)


def test_a_route_without_a_file_address_is_not_a_route():
    got, _ = el.acquisition_standing("direct_file", "YES", None)
    assert got == "UNKNOWN"


def test_a_verified_direct_file_is_a_yes():
    got, _ = el.acquisition_standing("direct_file", "YES",
                                     "https://example.org/a.webm")
    assert got == "YES"


# ------------------------------------------------------------- audio axis
@pytest.mark.parametrize("status,expect", [
    ("NONE", "YES"), ("GAME_AUDIO_ONLY", "YES"), ("LICENSED_FREE", "YES"),
    ("THIRD_PARTY", "NO"), ("UNKNOWN", "UNKNOWN"),
])
def test_audio_axis(status, expect):
    assert el.audio_standing(status)[0] == expect


# ------------------------------------------------------------ the axes stay apart
def _source(conn, **over):
    row = dict(discovered_at="2026-01-01T00:00:00Z", provider="dailymotion",
               page_url="https://www.dailymotion.com/video/x1",
               file_url=None, license_code=None,
               commercial_edit_ok="UNKNOWN", redistribute_ok="UNKNOWN",
               acquisition_method="UNKNOWN", acquisition_allowed="UNKNOWN",
               music_status="UNKNOWN", status="SOURCE_REVIEW_REQUIRED")
    row.update(over)
    cols = ",".join(row)
    conn.execute(f"INSERT INTO sources({cols}) VALUES({','.join('?' * len(row))})",
                 tuple(row.values()))
    conn.commit()


def test_one_yes_does_not_imply_another(tmp_path):
    """A source we are allowed to download may still not be reusable."""
    conn = db.open_db(str(tmp_path / "t.db"))
    _source(conn, page_url="https://x/1", acquisition_method="direct_file",
            acquisition_allowed="YES", file_url="https://x/1.webm",
            license_code="CC-BY-NC-4.0", music_status="GAME_AUDIO_ONLY")
    st = el.survey(conn)[0]
    assert st.acquisition == "YES"
    assert st.reuse == "NO", "non-commercial licence, whatever the download says"
    assert st.audio == "YES"
    assert st.blocked and not st.clear_for_monetised_edit
    conn.close()


def test_a_discovery_only_source_is_uncertain_not_blocked(tmp_path):
    conn = db.open_db(str(tmp_path / "t.db"))
    _source(conn, page_url="https://x/2")
    st = el.survey(conn)[0]
    assert (st.acquisition, st.reuse, st.audio) == ("UNKNOWN",) * 3
    assert st.uncertain and not st.blocked
    assert st.discovery == "YES", "being found is its own, separate fact"
    conn.close()


def test_everything_green_is_still_not_a_promise(tmp_path):
    conn = db.open_db(str(tmp_path / "t.db"))
    _source(conn, page_url="https://x/3", acquisition_method="direct_file",
            acquisition_allowed="YES", file_url="https://x/3.webm",
            license_code="CC0-1.0", commercial_edit_ok="YES",
            redistribute_ok="YES", music_status="NONE")
    st = el.survey(conn)[0]
    assert st.clear_for_monetised_edit
    text = el.to_text([st])
    assert "garanti etmez" in text
    assert "para kazanmanin acilacagini soylemez" in text
    conn.close()


# ------------------------------------------------------------- the report itself
def test_the_report_never_promises_money_or_quotes_a_threshold(tmp_path):
    conn = db.open_db(str(tmp_path / "t.db"))
    text = el.to_text(el.survey(conn))
    low = text.lower()
    for forbidden in ("kesin", "garanti edil", "mutlaka acilir",
                      "1000 abone", "4000 saat", "10000 takipci"):
        assert forbidden not in low, f"rapor soz vermemeli: {forbidden}"
    assert "HESAP DURUMU" in text, "channel standing must be its own section"
    conn.close()


def test_channel_standing_is_asked_not_answered():
    qs = el.channel_standing_questions()
    assert len(qs) >= 5
    assert all(q.rstrip().endswith(("?", ".")) for q in qs)
    # no question may be phrased as a settled number
    joined = " ".join(qs)
    assert "1000" not in joined and "4000" not in joined


def test_an_empty_table_says_so_rather_than_implying_candidates(tmp_path):
    conn = db.open_db(str(tmp_path / "t.db"))
    text = el.to_text(el.survey(conn))
    assert "Tabloda hic kaynak yok" in text
    assert "Toplam kaynak: 0" in text
    conn.close()
