# TASKS

## Done
- [x] Environment survey (Ubuntu 24.04, 4 vCPU, 15 GiB RAM, 60 GiB free, ffmpeg 6.1.1, Python 3.13)
- [x] Confirm the dev session is not on a paid LLM key (names checked, no values printed)
- [x] Project skeleton, `.gitignore` that keeps media and secrets out, `.env.example`
- [x] SQLite schema (23 tables) + migration, with the duplicate-publish constraint
- [x] Game taxonomy: game / character / mode / Roblox experience as separate tables
- [x] Event vocabulary carrying an `evidence_rule` per event
- [x] `gce.rights`: three-axis evaluation, fake-permission detection (17 tests)
- [x] `gce.metadata`: title ladder and claim refusal (14 tests)
- [x] `gce.approval`: package hash, revocation, one intent per target (21 tests)
- [x] Panel auth: scrypt, server-side sessions, CSRF (6 tests)
- [x] Approval panel: queue, draft page, approve / request changes / reject (10 e2e tests)
- [x] Discovery providers: Wikimedia Commons, archive.org, YouTube CC (search only)
- [x] Scan orchestrator with daily ceilings, stop switch, honest blocked-vs-empty reporting
- [x] CLI: doctor, scan, sources, stop, resume, panel, panel-set-password

## Blocked
- [ ] **Run a real scan with results.** The dev container's network policy refuses
      `commons.wikimedia.org` and `archive.org` (HTTP 403 at the proxy). The scan
      runs and reports the block; it finds nothing because it cannot connect.
      Unblocks by running `python3 -m gce.cli scan` on a normal network.
- [ ] **Verify publisher policies** for Roblox, Supercell and Moonton against
      their live pages. All three are `UNVERIFIED`, so no source can become
      USABLE yet. This is deliberate.
- [ ] **Three real previews.** Needs a reachable source and stage 3.

## Next
- [ ] Stage 3a: file acquisition with size / type / duration / integrity checks and hash dedupe
- [ ] Stage 3b: candidate segment detection (PySceneDetect + motion + audio energy),
      then *measure* selection quality on real footage instead of assuming it
- [ ] Stage 3c: 9:16 render with a safe-area aware crop, `edit_plan.json`, `qa_report.json`
- [ ] Stage 4b: wire `gce.metadata` into draft creation so the panel shows generated text
- [ ] Stage 5: local storage adapter first, Drive adapter behind the same interface
- [ ] Stage 6: YouTube resumable upload + Instagram container flow, approval-gated, DRY_RUN honoured
- [ ] Stage 7: single render worker, scheduler that respects the approved window and daily caps,
      reconciliation for `PUBLISH_UNKNOWN`, metrics snapshots
