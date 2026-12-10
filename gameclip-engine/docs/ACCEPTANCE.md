# Acceptance criteria - current status

Verified = a test or a command was run and its output seen.

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Scans real internet sources | **code done, not demonstrated** | `gce/scan.py` runs end to end and reports the block; 0 candidates because `commons.wikimedia.org` and `archive.org` are refused (403) in this container |
| 2 | Picks its own time range and prepares an edit | **not done** | stage 3 not started |
| 3 | No voiceover and no subtitles produced | **done** | no TTS/ASR/subtitle code exists; `gce.config` raises if any of the three flags is true |
| 4 | Short title/caption that matches the content | **done** | `gce/metadata.py`, 14 tests |
| 5 | Unverified events are not written as fact | **done** | `test_five_kills_is_not_evidence_of_1v5`, `test_stitched_montage_cannot_claim_a_single_take_event`, `test_unverified_event_falls_back_to_gameplay`, `test_unsupportable_claims_are_refused` |
| 6 | Approve / Request changes / Reject screen works | **done** | 10 e2e tests over real HTTP against a live server |
| 7 | No platform action without human approval | **structurally enforced, not demonstrated end to end** | `ensure_intents` refuses without a covering approval; no publishing adapter exists yet, so nothing can be called at all |
| 8 | Content changed after approval is not published on the old approval | **done** | `test_material_change_breaks_the_approval` (8 fields), `test_changed_package_cannot_create_intents`, `test_request_changes_revokes_and_returns_to_review` |
| 9 | Timeout / restart produces no duplicate post | **done at the data layer** | `test_one_intent_per_platform_and_account` (5 repeats), `test_db_refuses_a_second_intent_for_the_same_target`, `test_publish_unknown_is_reconcilable_not_republished`, `test_published_intent_is_never_claimable_again` |
| 10 | One platform's failure does not republish the other | **done at the data layer** | `test_platform_failure_does_not_republish_the_successful_platform` |
| 11 | No paid service or automatic payment dependency | **done** | no paid SDK or key in the tree; `Config.require_free()` raises; `doctor` reports paid key variable names; none set in this session |
| 12 | Controlled wait on quota / disk / resource shortage | **partly** | daily request ceilings, pending-review cap, drafts-per-day cap and the stop switch are enforced and tested; disk ceiling is configured but no cleaner runs yet |
| 13 | Real publish test only with an owner-approved package | **not done** | nothing has ever contacted YouTube or Instagram |

## First-delivery checklist

| Asked for | Delivered |
|---|---|
| Architecture and working code | yes - `gce/`, 1 CLI, 1 panel, 68 tests |
| Run commands | yes - `README.md`, `docs/SETUP.md` |
| Git commit / repo info | yes - `suleymancloud/Shorts`, branch `ccr-2341c15f-ertvfu`, directory `gameclip-engine/` |
| Real source scan report | ran, honest result: **0 candidates, network-blocked** - `docs/SOURCES.md` |
| Three real previews | **no** - needs a reachable source and stage 3 |
| Working approval screen | yes - 10 e2e tests |
| Real test results | yes - `python3 -m pytest -q` → 68 passed |
| Missing access and unverified items | yes - below |

## Missing access, in one list

1. **Network access from the dev container** to `commons.wikimedia.org`,
   `archive.org` (plus its `ia*.us.archive.org` file nodes) - without these the
   discovery code cannot be demonstrated. Declined in this session.
2. **A free YouTube Data API v3 key** (no card, 10k units/day) if YouTube CC
   search is wanted - `.env` → `YOUTUBE_API_KEY`, then
   `ENABLE_YOUTUBE_CC_DISCOVERY=true`.
3. **Publisher policy readings** for Roblox, Supercell and Moonton, recorded
   with their conditions. Until then no source can be `USABLE`.
4. **YouTube OAuth client** (desktop app type, free) + the target channel id,
   for stage 6.
5. **An Instagram professional account** and its user id, for stage 6.
6. **A decision on where this runs** - this container is ephemeral and is wiped
   between sessions. The panel, the renderer and the scheduler belong on a
   machine that stays on. Nothing has been installed on your computer.

No password or token should be pasted into chat. Put them in `.env` on the
machine that runs the system.
