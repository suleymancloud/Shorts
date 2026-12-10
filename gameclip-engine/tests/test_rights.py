"""Rights rules. Absence of information must never read as permission."""
import pytest

from gce.rights import (NON_COMMERCIAL_OR_ND, SourceFacts, attribution_line,
                        detect_fake_permission, evaluate)

PERMISSIVE = dict(acquisition_method="direct_file", music_status="NONE",
                  publisher_policy_state="PERMITS_WITH_CONDITIONS")


def test_open_licence_plus_verified_publisher_is_usable():
    v = evaluate(SourceFacts(license_code="CC-BY-4.0", **PERMISSIVE))
    assert v.usable and v.attribution_required


def test_cc0_needs_no_attribution():
    v = evaluate(SourceFacts(license_code="CC0-1.0", **PERMISSIVE))
    assert v.usable and not v.attribution_required


@pytest.mark.parametrize("code", sorted(NON_COMMERCIAL_OR_ND))
def test_non_commercial_and_no_derivatives_are_rejected(code):
    assert evaluate(SourceFacts(license_code=code, **PERMISSIVE)).status == "REJECTED"


def test_no_copyright_claim_is_not_a_licence():
    v = evaluate(SourceFacts(page_text="NO COPYRIGHT - free to use, credit to owner",
                             **PERMISSIVE))
    assert v.status == "SOURCE_REVIEW_REQUIRED"
    assert any("not a licence" in r for r in v.reasons)


def test_missing_watermark_and_creator_name_do_not_grant_rights():
    v = evaluate(SourceFacts(creator="SomeChannel", page_text="all rights belong to the owner",
                             **PERMISSIVE))
    assert not v.usable


def test_publisher_policy_is_independent_of_uploader_licence():
    """An open uploader licence does not cover the game publisher's own rights."""
    v = evaluate(SourceFacts(license_code="CC-BY-4.0", acquisition_method="direct_file",
                             music_status="NONE", publisher_policy_state="UNVERIFIED"))
    assert v.status == "SOURCE_REVIEW_REQUIRED"
    assert any("publisher" in r for r in v.reasons)


def test_publisher_forbids_rejects_even_with_open_licence():
    v = evaluate(SourceFacts(license_code="CC0-1.0", acquisition_method="direct_file",
                             music_status="NONE", publisher_policy_state="FORBIDS"))
    assert v.status == "REJECTED"


def test_acquisition_is_a_separate_axis():
    """Rights to edit do not imply a permitted way to get the file."""
    v = evaluate(SourceFacts(license_code="CC-BY-4.0", acquisition_method="UNKNOWN",
                             music_status="NONE",
                             publisher_policy_state="PERMITS_WITH_CONDITIONS"))
    assert not v.usable
    assert any("acquisition" in r for r in v.reasons)


def test_third_party_music_blocks_usability():
    v = evaluate(SourceFacts(license_code="CC-BY-4.0", acquisition_method="direct_file",
                             music_status="THIRD_PARTY",
                             publisher_policy_state="PERMITS"))
    assert not v.usable and v.needs_music_check


def test_explicit_creator_permission_needs_evidence_url():
    no_url = evaluate(SourceFacts(explicit_creator_permission=True, **PERMISSIVE))
    with_url = evaluate(SourceFacts(explicit_creator_permission=True,
                                    permission_evidence_url="https://example.org/mail/1",
                                    **PERMISSIVE))
    assert not no_url.usable and with_url.usable


def test_fake_permission_markers_detected():
    assert detect_fake_permission("No Copyright Intended!") == ["no copyright intended"]
    assert detect_fake_permission("ordinary description") == []


def test_attribution_line_shape():
    line = attribution_line("Creator", "CC-BY-4.0", "https://example.org/p")
    assert "Creator" in line and "CC-BY-4.0" in line
