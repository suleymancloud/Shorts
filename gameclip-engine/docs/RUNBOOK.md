# Runbook

## Daily, by hand (until stage 7 adds the scheduler)

```bash
python3 -m gce.cli doctor                      # ceilings, stop switch, pending count
python3 -m gce.cli scan --out var/scan.json    # discovery; stops at the daily ceiling
python3 -m gce.cli sources                     # what landed, and why it is pending
python3 -m gce.cli panel                       # review and decide
```

## Stop everything

```bash
python3 -m gce.cli stop "reason"
python3 -m gce.cli resume
```

The switch is a row in SQLite, checked immediately before every outbound call
and again in the middle of a scan. A stop does **not** delete anything already
published; it stops new work.

## States and what they mean

**Source** - `SOURCE_REVIEW_REQUIRED` (default; read `status_reason`) ·
`USABLE` · `REJECTED`.

**Draft** - `DRAFT` → `RENDERING` → `REVIEW_REQUIRED` → (`CHANGES_REQUESTED` |
`REJECTED` | `APPROVED` → `QUEUED` → `PUBLISHING` → `DONE` | `FAILED`).

**Publish intent** - `PENDING` · `IN_PROGRESS` · `PUBLISH_UNKNOWN` ·
`PUBLISHED` · `FAILED` · `CANCELLED`.

## When a publish result is lost

Do **not** re-upload. The remote handle was written to `publish_attempts`
*before* the call. The procedure is:

1. Leave the intent in `PUBLISH_UNKNOWN`.
2. Ask the platform about the stored handle (resumable session URI for YouTube,
   container id for Instagram).
3. If it exists, write the `publications` row. The intent stops being claimable.
4. Only if the platform says it never existed may the intent go back to
   `PENDING`.

`claimable_intents()` already excludes anything with a `publications` row, so a
reconciled intent cannot be picked up again.

## One platform failed, the other worked

Nothing to do for the one that worked. State is per intent: YouTube
`PUBLISHED` and Instagram `FAILED` coexist, and retrying Instagram cannot touch
YouTube. There is a test for exactly this
(`test_platform_failure_does_not_republish_the_successful_platform`).

## You changed your mind after approving

Open the draft and press **Request changes**. That revokes the approval, cancels
pending intents and sends the draft back to review. Anything already published
stays published - the system never deletes a live post by itself.

## Disk filling up

Temporary and working files obey `TMP_MAX_BYTES` and `TMP_MAX_AGE_HOURS`.
Rights evidence, approvals and publication records are **never** touched by
cleanup. When the ceiling is hit the system waits instead of buying storage.
