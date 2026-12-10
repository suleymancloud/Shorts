# Acceptance criteria - current status

Three different results are kept apart throughout:

* **technical test** - run here against a synthetic clip
* **real game clip** - never produced; no real gameplay footage has been obtained
* **real platform publish** - never attempted; nothing has contacted YouTube or Instagram

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Scans real internet sources | **code done, scan returns 0 - network blocked** | `gce/scan.py` ran on 2026-12-10; `commons.wikimedia.org` and `archive.org` refused 403 by this container's network policy. 0 candidates means "could not connect", and the report says so |
| 2 | Picks its own time range and prepares an edit | **done; validated on a technical test clip only** | `gce/analyze.py` ranked 3 windows and `gce/pipeline.py` rendered the top one with no human choosing seconds. Quality on real gameplay is **unmeasured** |
| 3 | No voiceover and no subtitles produced | **done** | no TTS/ASR/subtitle code exists; `gce.config` raises if any flag is true; the QA report asserts all three are off |
| 4 | Short title/caption matching the content | **done** | `gce/metadata.py`; the live draft is `Mobile Legends Miya Gameplay` because no event was verified |
| 5 | Unverified events not written as fact | **done** | the analyzer emits `event_detection: none`; `metadata` refuses 1v5 on a kill count, refuses a single-take event on a stitched montage, refuses "world record" |
| 6 | Approve / Request changes / Reject screen works | **done, on a real rendered draft** | the live panel served draft #1 over HTTP: video element, both platforms' texts, hashtags, scope, targets, window, all three buttons |
| 7 | No platform action without human approval | **verified in DRY_RUN; no client exists** | queue before approval: 0 claimable. After approval: both intents passed all gates and stopped at the network boundary, 0 publications |
| 8 | Content changed after approval not published on the old approval | **done** | editing the title after approval → both platforms `refused: the package changed after approval`. Editing the approval row itself also breaks the hash |
| 9 | Timeout / restart produces no duplicate post | **done** | the queue was run four times: 2 intents, 0 publications, no second intent possible (DB constraint) |
| 10 | One platform's failure does not republish the other | **done** | YouTube marked published → the queue then claimed only Instagram and left YouTube untouched |
| 11 | No paid service or automatic payment dependency | **done** | no paid SDK or key in the tree; `Config.require_free()` raises; `doctor` reports paid key variable names - none are set |
| 12 | Controlled wait on quota / disk / resource shortage | **mostly** | daily request ceiling, pending-review cap, drafts-per-day cap, single render lock and stop switch all enforced and tested. The temp-file cleaner for `TMP_MAX_BYTES` is **not written** |
| 13 | Real publish test only with an owner-approved package | **not done, by design** | `DRY_RUN=true`, and with it off the real adapters raise `NotImplementedAdapter`. Nothing has ever contacted either platform |

## Main-flow verification, run on the live database

```
file          import-file var/testsrc/technical_test_1080x608.mp4  -> asset #1
              1280x720, 70.00s, h264/aac, sha256 f005ee4b..., scope PUBLISHABLE
clip          3 windows measured; best 40.00s -> 70.00s, score 0.5488
              motion 5.13 / peak 9.84 / cuts per 10s 0.0 / audio -21.1 dBFS
render        var/renders/asset1_cand1_v1/final.mp4
              1080x1920 h264 + aac, 30.000s, 10,857,627 bytes, layout fit_blur
              QA: 10 of 10 checks passed
preview       var/renders/asset1_cand1_v1/preview.jpg (22,798 bytes)
              sidecars: edit_plan.json, metadata.json, qa_report.json
title         "Mobile Legends Miya Gameplay"  (UNVERIFIED - no event claimed)
panel         draft #1 served over HTTP; anonymous request redirected to /login
approval      owner approved -> approval #1, package d1f0bb15..., 2 intents PENDING
queue         DRY_RUN: both platforms passed every gate, 0 uploads, 0 publications
```

The clip in that run is **a synthetic ffmpeg pattern labelled TECHNICAL TEST
VIDEO**. It verifies the render and the panel. It is not game footage and says
nothing about source discovery or about whether the chosen window would be a
good moment in a real match.

## Control checks, run on the live database

| Control | Result |
|---|---|
| queue before any approval | 0 claimable intents |
| queue after approval, DRY_RUN on | both platforms `dry_run`, 0 publications |
| queue run 4 times (restart / double trigger) | still 2 intents, still 0 publications |
| title edited after approval | both platforms `refused: the package changed after approval` |
| approval row edited directly | `refused` - the hash no longer matches |
| approval revoked | intents stop being claimable at all |
| asset scope downgraded to LOCAL_ONLY | `refused` with the scope reason |
| stop switch on | queue returns nothing and says why |
| window not yet open / already closed | `refused`; a missed window is not published late |
| one platform published | only the other is claimed |
| DRY_RUN off | `skipped: the adapter is not implemented`, 0 publications |

## Real source table

As of the last scan (2026-12-10, `var/scan_report2.json`):

| Candidate | Game | Rights basis | Acquisition | Usability |
|---|---|---|---|---|
| *(none)* | - | - | - | - |

0 candidates, because both providers were refused at the network layer. This is
an open item, not a finding about what exists.

Pending work per source gate:

| Gate | State | What unblocks it |
|---|---|---|
| Discovery - Wikimedia Commons | blocked, HTTP 403 at this container's proxy | run `gce.cli scan` from a normal network |
| Discovery - archive.org | blocked, HTTP 403 at this container's proxy | same |
| Discovery - YouTube CC | disabled | a free YouTube Data API key in `.env` |
| Publisher policy - Roblox | UNVERIFIED, never checked | read Roblox's live policy page and record it |
| Publisher policy - Brawl Stars | UNVERIFIED, never checked | read Supercell's live Fan Content Policy and record it |
| Publisher policy - Mobile Legends | UNVERIFIED, never checked | read Moonton's live terms and record it |

Until a publisher policy is recorded, every source of that game stays
`LOCAL_ONLY`: it can be edited and previewed, but not approved for a platform.

## Live-connection tests not yet done

* YouTube: no OAuth client, no channel id, no upload ever attempted
* Instagram: no professional account, no user id, no container ever created
* Google Drive: no credentials, nothing synced; `DriveBackend` raises on use
* Platform limits in `gce/metadata.py` (100 / 5000 / 2200 / 30) are the commonly
  documented ones, used as conservative ceilings, and are **not verified against
  the platforms' live docs**

## Genuinely needed, in one list

1. Network access to `commons.wikimedia.org` and `archive.org` (plus archive.org's
   `ia*.us.archive.org` file nodes) from wherever the scan runs
2. A free YouTube Data API v3 key, if YouTube CC discovery is wanted
3. Publisher policy readings for Roblox, Supercell and Moonton, with conditions
4. A YouTube OAuth client (desktop type, free) and the target channel id
5. An Instagram professional account and its user id
6. A machine that stays on, to host the panel, the renderer and the scheduler

Put secrets in `.env` on that machine. Nothing should be pasted into chat.
