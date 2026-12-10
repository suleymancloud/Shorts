"""The main flow, as one worker: asset -> candidates -> render -> draft -> review.

Ceilings are honoured before any work starts: pending-review cap, drafts per
day, and a single render slot. Nothing here publishes, and nothing here
approves.

An asset whose `publish_scope` is LOCAL_ONLY still goes all the way to a
private preview in the panel; the draft simply carries
`publish_blocked_reason`, and the panel refuses to accept targets for it.
"""
from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from . import analyze, db, edit, media, metadata
from .config import Config
from .timeutil import utc_iso


class PipelineBusy(RuntimeError):
    pass


class PipelineRefused(RuntimeError):
    pass


@dataclass
class Produced:
    draft_id: int
    video_path: Path
    preview_path: Path
    sidecars: dict[str, str]
    qa: dict
    publish_blocked_reason: str | None
    candidate_id: int
    start_s: float
    end_s: float
    title: str


class RenderSlot:
    """One render at a time, enforced with an O_EXCL lock file."""

    def __init__(self, data_dir: Path, concurrency: int = 1):
        self.path = Path(data_dir) / "render.lock"
        self.concurrency = concurrency
        self.fd: int | None = None

    def __enter__(self):
        if self.concurrency < 1:
            raise PipelineRefused("RENDER_CONCURRENCY is below 1; nothing may render")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(self.fd, str(os.getpid()).encode())
        except FileExistsError:
            holder = self.path.read_text(errors="replace").strip() or "unknown"
            raise PipelineBusy(
                f"another render is in progress (pid {holder}); "
                f"RENDER_CONCURRENCY is {self.concurrency}") from None
        return self

    def __exit__(self, *exc):
        if self.fd is not None:
            os.close(self.fd)
        self.path.unlink(missing_ok=True)
        return False


def check_ceilings(conn: sqlite3.Connection, cfg: Config) -> None:
    stopped, why = db.is_stopped(conn)
    if stopped:
        raise PipelineRefused(f"stop switch is on: {why}")
    pending = db.pending_review_count(conn)
    if pending >= cfg.max_pending_review:
        raise PipelineRefused(
            f"{pending} drafts already wait for review, the cap is "
            f"{cfg.max_pending_review}; the system waits instead of making more")
    today = db.drafts_created_today(conn)
    if today >= cfg.max_drafts_per_day:
        raise PipelineRefused(
            f"{today} drafts were created today, the cap is {cfg.max_drafts_per_day}")


def _asset(conn: sqlite3.Connection, asset_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT a.*, s.page_url, s.title_hint, s.license_code, g.name AS game_name, "
        "g.publisher_policy_state, c.name AS character_name "
        "FROM assets a "
        "LEFT JOIN sources s ON s.id = a.source_id "
        "LEFT JOIN games g ON g.id = s.game_id "
        "LEFT JOIN characters c ON c.id = s.character_id "
        "WHERE a.id = ?", (asset_id,)).fetchone()
    if row is None:
        raise PipelineRefused(f"no asset #{asset_id}")
    if not row["integrity_ok"]:
        raise PipelineRefused(
            f"asset #{asset_id} failed its integrity check: {row['integrity_detail']}")
    return row


def process_asset(conn: sqlite3.Connection, cfg: Config, asset_id: int, *,
                  clip_s: float = analyze.DEFAULT_CLIP_S,
                  layout: str | None = None,
                  edit_profile: str = "single_moment",
                  game: str | None = None,
                  character: str | None = None,
                  candidate_index: int = 0) -> Produced:
    check_ceilings(conn, cfg)
    row = _asset(conn, asset_id)
    src = Path(row["path"])
    if not src.is_file():
        raise PipelineRefused(f"asset #{asset_id} file is missing: {src}")

    probe = media.probe(src)

    # ---- candidates -------------------------------------------------
    candidates = analyze.find_candidates(src, clip_s=clip_s, probe=probe)
    if not candidates:
        raise PipelineRefused("no candidate window could be measured")
    cand_ids = analyze.store(conn, asset_id, candidates)
    pick = candidates[min(candidate_index, len(candidates) - 1)]
    cand_id = cand_ids[min(candidate_index, len(cand_ids) - 1)]

    # ---- render -----------------------------------------------------
    centroid = pick.signals.get("motion_centroid_x_mean")
    plan = edit.plan(src, row["file_sha256"], pick.start_s, pick.end_s,
                     probe=probe, layout=layout, motion_centroid_x=centroid)

    version = 1 + int(conn.execute(
        "SELECT COALESCE(MAX(version),0) v FROM drafts WHERE asset_id=? AND "
        "candidate_id=? AND edit_profile=?",
        (asset_id, cand_id, edit_profile)).fetchone()["v"])

    out_dir = Path(cfg.data_dir) / "renders" / f"asset{asset_id}_cand{cand_id}_v{version}"
    video_path = out_dir / "final.mp4"

    with RenderSlot(cfg.data_dir, cfg.render_concurrency):
        edit.render(plan, video_path)
    qa = edit.qa_report(plan, video_path, probe)
    preview = edit.make_preview_frame(video_path, out_dir / "preview.jpg")

    video_sha = media.sha256_file(video_path)

    # ---- metadata, from verified fields only ------------------------
    facts = metadata.ClipFacts(
        game=game or row["game_name"] or "Gameplay",
        character=character or row["character_name"],
        event_code=None,                 # no automatic event claim, ever
        event_verified=False,
        continuous_take=(edit_profile != "short_montage"),
        attribution=row["attribution_text"],
    )
    meta = metadata.build(facts)
    sidecars = edit.write_sidecars(out_dir, plan, qa, meta.to_json())

    # ---- draft ------------------------------------------------------
    blocked = None
    if row["publish_scope"] != "PUBLISHABLE":
        blocked = (f"asset publish scope is {row['publish_scope']}: "
                   f"{row['publish_scope_reason']}")

    cur = conn.execute(
        "INSERT INTO drafts(asset_id,candidate_id,edit_profile,version,video_path,"
        "video_sha256,preview_path,edit_plan,qa_report,status,layout,"
        "publish_blocked_reason,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (asset_id, cand_id, edit_profile, version, str(video_path), video_sha,
         str(preview), plan.to_json(), json.dumps(qa, ensure_ascii=False),
         "REVIEW_REQUIRED", plan.layout, blocked, utc_iso(), utc_iso()))
    draft_id = int(cur.lastrowid)

    conn.execute(
        "INSERT INTO draft_metadata(draft_id,game,character,event,event_evidence,"
        "verification_status,youtube_title,youtube_description,instagram_caption,"
        "hashtags,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (draft_id, meta.game, meta.character, meta.event, meta.event_evidence,
         meta.verification_status, meta.youtube_title, meta.youtube_description,
         meta.instagram_caption, json.dumps(meta.hashtags), utc_iso()))

    conn.execute(
        "UPDATE assets SET processing_state='RENDERED', processing_detail=? WHERE id=?",
        (f"draft {draft_id} rendered at {utc_iso()}", asset_id))
    db.audit(conn, "system", "render", f"draft:{draft_id}",
             f"asset={asset_id} window={pick.start_s}-{pick.end_s} layout={plan.layout} "
             f"qa_passed={qa['all_passed']}")

    return Produced(draft_id=draft_id, video_path=video_path, preview_path=preview,
                    sidecars=sidecars, qa=qa, publish_blocked_reason=blocked,
                    candidate_id=cand_id, start_s=pick.start_s, end_s=pick.end_s,
                    title=meta.youtube_title)
