"""Rights evaluation.

Three independent questions, never collapsed:
  1. discovery   - did we find it?                  (not represented here)
  2. rights      - may we edit it and publish it?
  3. acquisition - may we fetch the file, this way?

A source becomes USABLE only when rights AND acquisition both say yes, and the
game publisher's own policy has been verified. Anything else is
SOURCE_REVIEW_REQUIRED. Nothing here ever guesses in favour of usability.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Licences whose published terms already allow commercial editing and
# redistribution of the licensed work. No per-file permission request is needed
# for these; that is the point of an open licence.
# code -> (attribution required?, share-alike required?)
OPEN_COMMERCIAL_LICENCES: dict[str, tuple[bool, bool]] = {
    "CC0-1.0":       (False, False),
    "PD":            (False, False),
    "PD-US":         (False, False),
    "CC-BY-4.0":     (True,  False),
    "CC-BY-3.0":     (True,  False),
    "CC-BY-2.0":     (True,  False),
    "CC-BY-SA-4.0":  (True,  True),
    "CC-BY-SA-3.0":  (True,  True),
}
# Present on many platforms, explicitly NOT usable here.
NON_COMMERCIAL_OR_ND = {
    "CC-BY-NC-4.0", "CC-BY-NC-3.0", "CC-BY-NC-SA-4.0", "CC-BY-NC-ND-4.0",
    "CC-BY-ND-4.0", "CC-BY-ND-3.0",
}
ATTRIBUTION_REQUIRED = {k for k, (attr, _) in OPEN_COMMERCIAL_LICENCES.items() if attr}
SHARE_ALIKE = {k for k, (_, sa) in OPEN_COMMERCIAL_LICENCES.items() if sa}

# Claims that look like permission but are not. Checked against the source page
# text so a scan cannot be talked into treating them as a licence.
FAKE_PERMISSION_MARKERS = (
    "no copyright",
    "copyright free",
    "free to use",
    "non copyrighted",
    "credit to owner",
    "credits to the owner",
    "dm for credit",
    "dm for removal",
    "all rights belong to",
    "no copyright intended",
)

ACQUISITION_METHODS_OK = {"direct_file", "api_export", "creator_provided"}


@dataclass
class RightsVerdict:
    status: str                      # USABLE | SOURCE_REVIEW_REQUIRED | REJECTED
    reasons: list[str] = field(default_factory=list)
    attribution_required: bool = False
    share_alike: bool = False
    needs_music_check: bool = False

    @property
    def usable(self) -> bool:
        return self.status == "USABLE"


@dataclass
class SourceFacts:
    """Only recorded facts. Absence is never read as permission."""
    license_code: str | None = None
    license_url: str | None = None
    page_text: str = ""
    creator: str | None = None
    acquisition_method: str = "UNKNOWN"
    music_status: str = "UNKNOWN"
    publisher_policy_state: str = "UNVERIFIED"
    explicit_creator_permission: bool = False
    permission_evidence_url: str | None = None


def detect_fake_permission(page_text: str) -> list[str]:
    """Markers found in the page text. A marker that is only a fragment of a
    longer marker already found is not reported separately."""
    low = (page_text or "").lower()
    hits = [m for m in FAKE_PERMISSION_MARKERS if m in low]
    return [m for m in hits if not any(m != o and m in o for o in hits)]


def evaluate(facts: SourceFacts) -> RightsVerdict:
    reasons: list[str] = []
    code = (facts.license_code or "").strip().upper() or None

    # --- axis 2a: uploader-side rights ------------------------------------
    licence_ok = False
    if code in NON_COMMERCIAL_OR_ND:
        return RightsVerdict(
            status="REJECTED",
            reasons=[f"licence {code} forbids commercial use and/or derivatives"],
        )
    if code in OPEN_COMMERCIAL_LICENCES:
        licence_ok = True
        reasons.append(f"open licence {code} permits commercial editing and redistribution")
    elif facts.explicit_creator_permission and facts.permission_evidence_url:
        licence_ok = True
        reasons.append(f"explicit creator permission recorded at {facts.permission_evidence_url}")
    else:
        reasons.append("no open licence and no recorded creator permission")

    fakes = detect_fake_permission(facts.page_text)
    if fakes:
        reasons.append(
            "page claims that do NOT grant rights, ignored as evidence: " + ", ".join(fakes)
        )
        if not licence_ok:
            reasons.append("a 'no copyright' style claim is not a licence")

    # --- axis 2b: game publisher rights, independent of the uploader -------
    if facts.publisher_policy_state in {"FORBIDS", "RESTRICTED"}:
        return RightsVerdict(
            status="REJECTED",
            reasons=reasons + [
                f"game publisher policy state is {facts.publisher_policy_state}"
            ],
        )
    publisher_ok = facts.publisher_policy_state in {"PERMITS", "PERMITS_WITH_CONDITIONS"}
    if not publisher_ok:
        reasons.append(
            "game publisher policy is UNVERIFIED; the uploader's licence does not cover "
            "the publisher's rights in the game itself"
        )

    # --- axis 3: acquisition ----------------------------------------------
    acq_ok = facts.acquisition_method in ACQUISITION_METHODS_OK
    if not acq_ok:
        reasons.append(
            f"acquisition method {facts.acquisition_method!r} is not an approved way to get the file"
        )

    needs_music_check = facts.music_status in {"UNKNOWN", "THIRD_PARTY"}
    if facts.music_status == "THIRD_PARTY":
        reasons.append("third-party music present; rights to it are separate and not established")
    elif facts.music_status == "UNKNOWN":
        reasons.append("music status unknown")

    status = "USABLE" if (licence_ok and publisher_ok and acq_ok
                          and facts.music_status != "THIRD_PARTY") else "SOURCE_REVIEW_REQUIRED"

    return RightsVerdict(
        status=status,
        reasons=reasons,
        attribution_required=code in ATTRIBUTION_REQUIRED,
        share_alike=code in SHARE_ALIKE,
        needs_music_check=needs_music_check,
    )


def attribution_line(creator: str | None, license_code: str | None,
                     page_url: str | None) -> str:
    """Short attribution appended after the human-facing caption text."""
    bits = []
    if creator:
        bits.append(f"Footage: {creator}")
    if page_url:
        bits.append(page_url)
    if license_code:
        bits.append(f"Licence: {license_code}")
    return " | ".join(bits)
