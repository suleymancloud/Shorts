# GameClip Engine

Finds lawfully usable gameplay footage, cuts a short vertical edit from it,
writes a short title/caption from **verified** fields only, shows the whole
package to the owner for approval, and publishes **only** what the owner
approved.

Zero added budget. No paid API, no paid subscription, no new server, no paid
render or publishing service. If a free quota runs out, the system waits.

## Current state (2026-12-10)

| Stage | State |
|---|---|
| 1. Environment, git, structure, docs | **done** |
| 2. Real internet source discovery | **code done, scan blocked** - the dev container's network policy refuses `commons.wikimedia.org` and `archive.org`; see `docs/SOURCES.md` |
| 3. File acquisition, analysis, edit | **not started** |
| 4. Title/caption generation + approval panel | **done and tested** (68 tests) |
| 5. Drive link and archive layout | **not started** |
| 6. YouTube / Instagram publishing | **not started** - no adapter is written, nothing is wired |
| 7. Scheduling, error handling, metrics | **partly** - intents, idempotency, stop switch and ceilings exist; no worker yet |

Nothing in this repo has ever contacted YouTube or Instagram.

## Run it

```bash
python3 -m pip install -r requirements.txt     # scenedetect + opencv, for stage 3
cp .env.example .env
python3 -m gce.cli doctor                     # environment and ceiling check
python3 -m gce.cli panel-set-password          # writes two lines for your .env
python3 -m gce.cli panel                      # http://127.0.0.1:8765
python3 -m gce.cli scan --out var/scan.json   # real discovery, honest report
python3 -m gce.cli sources                    # what was recorded and why
python3 -m gce.cli stop "reason"              # halt all outbound work
python3 -m pytest -q                          # 68 tests
```

## The rules this code enforces

- **Human approval is structural, not a setting.** An approval is a SHA-256
  signature over the exact video bytes, audio, both platforms' texts, the
  hashtags, the target accounts and the publish window. Change any of them and
  the approval stops covering the package (`gce/approval.py`).
- **Only an authenticated owner panel session can approve.** Not a score, not a
  scheduler, not a file name, not a folder.
- **One publish intent per (approval, platform, account)**, enforced by a
  database constraint. Restarts, retries and re-renders cannot produce a second
  post.
- **A title never claims what the footage does not show.** Unverified event →
  `Gameplay`. A stitched montage cannot be a Penta Kill. Five kills are not a
  1v5. "World record" is refused outright (`gce/metadata.py`).
- **Discovery, rights and acquisition are three separate questions.** Finding a
  file is not permission to use it; permission to use it is not permission to
  download it; and the uploader's licence never covers the game publisher's own
  rights (`gce/rights.py`).
- **"No copyright" is not a licence.** Neither is a missing watermark or a credit
  line. Such phrases are recorded as non-evidence.

## Documents

`docs/PLAN.md` · `docs/SETUP.md` · `docs/RUNBOOK.md` · `docs/SOURCES.md` ·
`docs/ACCEPTANCE.md` · `TASKS.md` · `CLAUDE.md`
