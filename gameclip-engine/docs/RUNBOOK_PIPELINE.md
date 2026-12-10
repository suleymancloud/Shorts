# The main flow, command by command

```
source  ->  asset  ->  candidates  ->  render  ->  draft  ->  YOUR approval  ->  queue
 scan      ingest      analyze        edit       panel        panel            publish
```

Each arrow is a separate command, so a blockage at one source never stops the rest.

## 1. Get a file in

Three ways in, all real:

```bash
# a direct media URL the provider permits fetching
python3 -m gce.cli fetch-url "https://example.org/clip.mp4" \
    --basis open_licence --licence-commercial \
    --publisher-state PERMITS_WITH_CONDITIONS \
    --creator "Name" --attribution "Footage: Name | CC-BY-4.0" \
    --evidence-url "https://example.org/licence" --source-id 12

# a file already on disk: your own recording, or one a creator sent you
python3 -m gce.cli import-file ~/clips/raw.mp4 \
    --basis own_recording --publisher-state PERMITS

# a creator-permitted file, tied to the recorded permission
python3 -m gce.cli import-file ~/clips/from-creator.mp4 \
    --basis creator_permission --permission 7 --publisher-state PERMITS
```

Every import is checked before it is accepted: size floor and ceiling, container
suffix, a real video stream, a duration over half a second, and an actual decode
of the first seconds. The file is hashed, and identical bytes are never imported
twice.

If a URL answers 401 or 403 it is **parked**, not worked around:

```
blocked at source: ... it is access controlled. Parked - no attempt is made to get around it.
source #12 parked; the scan moves on to other candidates
```

## 2. Publish scope is decided at import, and it is not a rejection

| rights basis | publisher policy | result |
|---|---|---|
| `open_licence` + commercial | PERMITS / PERMITS_WITH_CONDITIONS | **PUBLISHABLE** |
| `open_licence` + commercial | UNVERIFIED | LOCAL_ONLY |
| `creator_permission` with a full, evidenced grant | PERMITS | **PUBLISHABLE** |
| `creator_permission`, draft or partial grant | any | LOCAL_ONLY |
| `own_recording` | PERMITS | **PUBLISHABLE** |
| anything, with `THIRD_PARTY` music | any | LOCAL_ONLY |
| `UNKNOWN` | any | LOCAL_ONLY |

**LOCAL_ONLY still goes all the way to a private preview.** You can watch it in
the panel and correct the text. Only approving it for a platform is refused.

## 3. Candidates and render

```bash
python3 -m gce.cli pipeline 1 --clip-seconds 30 --game "Mobile Legends" --character "Miya"
python3 -m gce.cli candidates 1     # the measured signals behind the choice
python3 -m gce.cli drafts
```

Windows are ranked by measured signals only: motion mean and peak, where the
motion sits, cut density, and audio loudness. **There is no Penta Kill or 1v5
detector.** Nothing in the scoring knows the game state, so no event is ever
claimed automatically and the title falls back to `Gameplay`.

Layout is chosen from the source shape:

* horizontal source → `fit_blur`. The whole frame sits at full 1080 width with a
  blurred copy of itself above and below. Nothing is cropped, so no character,
  enemy, objective, HUD or score can leave the frame. Asking for `crop_safe` on
  a horizontal source is overridden and the reason is written into the plan.
* already vertical or near-square → `crop_safe`, placed on the measured motion
  centroid and clamped inside the frame.

Each render writes `final.mp4`, `preview.jpg`, `edit_plan.json`,
`metadata.json` and `qa_report.json`. The QA report checks resolution, aspect,
codecs, duration, that no blind crop happened, and that voiceover, subtitles and
on-video text are all off. Upscaling is declared as "adds pixels, not detail".

One render at a time, enforced with a lock file. The pending-review cap, the
drafts-per-day cap and the stop switch are all checked before work starts.

## 4. Review and approve

```bash
python3 -m gce.cli panel      # http://127.0.0.1:8765
```

The draft page carries the video, both platforms' texts, the verification state,
the source with its rights state and publish scope, the targets and the window.
Approve and queue / Request changes / Reject.

## 5. The publish queue

```bash
python3 -m gce.cli queue           # honours DRY_RUN
python3 -m gce.cli intents
```

With `DRY_RUN=true` the worker walks the whole gate chain for real and then
stops at the network boundary:

1. stop switch off
2. the approval is still live
3. the approval covers **this exact package** - video hash, audio hash, both
   texts, hashtags, targets, window
4. the asset's publish scope is PUBLISHABLE
5. the publish window is open
6. this intent has no publication row yet
7. the remote handle is written down **before** any call

Then it records a `dry_run` attempt, leaves the intent `PENDING`, and writes no
publication row, because nothing was published.

**Turning DRY_RUN off does not connect anything.** There is no YouTube client
and no Instagram client in this repo; the real adapters raise
`NotImplementedAdapter` with that message.

## 6. When a result is lost

An intent parked in `PUBLISH_UNKNOWN` is reconciled, never re-uploaded: the
worker asks the platform about the stored handle. With no handle on record it is
left for a human. A missed window is not published late; it waits for a new
decision.
