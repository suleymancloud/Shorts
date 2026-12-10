"""Clip selection, rendering and the whole asset -> draft flow.

Every clip here is synthetic. These tests prove the pipeline runs and that the
output meets the format targets. They prove nothing about whether the chosen
window is the best moment in real gameplay - that is unmeasured.
"""
import json

import pytest

from gce import analyze, edit, ingest, media, pipeline


# ---------------------- layout choice ----------------------
def test_horizontal_source_is_never_blind_centre_cropped(clip_factory):
    src = clip_factory(width=1920, height=1080, seconds=25)
    probe = media.probe(src)
    layout, notes = edit.choose_layout(probe)
    assert layout == "fit_blur"
    assert any("rather than cropped" in n for n in notes)


def test_crop_request_on_horizontal_is_overridden(clip_factory):
    src = clip_factory(width=1920, height=1080, seconds=25)
    layout, notes = edit.choose_layout(media.probe(src), requested="crop_safe")
    assert layout == "fit_blur"
    assert any("push part of the playfield out of frame" in n for n in notes)


def test_vertical_source_may_be_cropped(clip_factory):
    src = clip_factory(width=1080, height=1350, seconds=25)
    layout, _ = edit.choose_layout(media.probe(src))
    assert layout == "crop_safe"


def test_unknown_layout_is_rejected(clip_factory):
    src = clip_factory(seconds=22)
    with pytest.raises(ValueError):
        edit.choose_layout(media.probe(src), requested="fancy")


def test_upscaling_is_declared_not_claimed_as_detail(clip_factory):
    src = clip_factory(width=640, height=360, seconds=25)
    plan = edit.plan(src, "0" * 64, 0.0, 22.0)
    assert any("adds pixels, not detail" in n for n in plan.notes)


def test_silent_source_is_noted_and_no_voiceover_is_added(clip_factory):
    src = clip_factory(seconds=25, audio=False)
    plan = edit.plan(src, "0" * 64, 0.0, 22.0)
    assert plan.keep_original_audio is False
    assert plan.voiceover is False and plan.subtitles is False
    assert any("no voiceover is added" in n for n in plan.notes)


# ---------------------- render ----------------------
@pytest.mark.parametrize("w,h", [(1920, 1080), (1280, 720), (1080, 1350)])
def test_render_hits_the_format_targets(clip_factory, tmp_path, w, h):
    src = clip_factory(width=w, height=h, seconds=30)
    probe = media.probe(src)
    plan = edit.plan(src, "0" * 64, 2.0, 24.0, probe=probe)
    out = edit.render(plan, tmp_path / "out.mp4")
    qa = edit.qa_report(plan, out, probe)
    assert qa["all_passed"], qa["failed"]
    p = media.probe(out)
    assert (p.width, p.height) == (1080, 1920)
    assert p.video_codec == "h264" and p.audio_codec == "aac"
    assert 20.0 <= p.duration_s <= 45.0


def test_sidecars_are_written(clip_factory, tmp_path):
    src = clip_factory(seconds=30)
    probe = media.probe(src)
    plan = edit.plan(src, "0" * 64, 0.0, 22.0, probe=probe)
    out = edit.render(plan, tmp_path / "o" / "final.mp4")
    qa = edit.qa_report(plan, out, probe)
    written = edit.write_sidecars(tmp_path / "o", plan, qa, '{"a":1}')
    assert set(written) == {"edit_plan", "qa_report", "metadata"}
    plan_json = json.loads((tmp_path / "o" / "edit_plan.json").read_text())
    assert plan_json["voiceover"] is False and plan_json["subtitles"] is False
    assert plan_json["duration_s"] == 22.0


def test_preview_frame_is_produced(clip_factory, tmp_path):
    src = clip_factory(seconds=30)
    plan = edit.plan(src, "0" * 64, 0.0, 22.0)
    out = edit.render(plan, tmp_path / "final.mp4")
    img = edit.make_preview_frame(out, tmp_path / "preview.jpg")
    assert img.is_file() and img.stat().st_size > 2000


# ---------------------- candidates ----------------------
def test_candidates_are_measured_and_carry_no_event_claim(clip_factory):
    src = clip_factory(seconds=80)
    cands = analyze.find_candidates(src, clip_s=25.0, limit=3)
    assert cands and all(20.0 <= c.duration <= 45.0 for c in cands)
    for c in cands:
        assert "motion_mean" in c.signals and "audio_mean_dbfs" in c.signals
        assert c.signals["event_detection"].startswith("none")
        assert "penta" not in json.dumps(c.signals).lower()


def test_candidates_do_not_all_overlap(clip_factory):
    cands = analyze.find_candidates(clip_factory(seconds=120), clip_s=25.0, limit=3)
    assert len(cands) >= 2
    a, b = sorted(cands, key=lambda c: c.start_s)[:2]
    assert b.start_s - a.start_s >= 12.0


def test_short_source_yields_one_window_with_a_note(clip_factory):
    cands = analyze.find_candidates(clip_factory(seconds=8), clip_s=30.0)
    assert len(cands) == 1 and "shorter than" in cands[0].signals["note"]


def test_storing_candidates_twice_does_not_duplicate(conn, clip_factory):
    src = clip_factory(seconds=70)
    res = ingest.from_local(conn, src, rights_basis="own_recording")
    cands = analyze.find_candidates(src, clip_s=25.0, limit=3)
    first = analyze.store(conn, res.asset_id, cands)
    second = analyze.store(conn, res.asset_id, cands)
    assert first == second
    assert conn.execute("SELECT COUNT(*) c FROM clip_candidates").fetchone()["c"] == len(first)
    assert conn.execute("SELECT processing_state FROM assets WHERE id=?",
                        (res.asset_id,)).fetchone()["processing_state"] == "ANALYZED"


# ---------------------- the whole flow ----------------------
@pytest.fixture()
def ready(conn, cfg, clip_factory):
    from gce import games
    games.seed(conn)
    src = clip_factory(width=1280, height=720, seconds=75)
    res = ingest.from_local(conn, src, rights_basis="own_recording",
                            publisher_policy_state="PERMITS",
                            label="TECHNICAL TEST VIDEO")
    assert res.publish_scope == "PUBLISHABLE"
    return res


def test_asset_to_draft_in_one_run(conn, cfg, ready):
    out = pipeline.process_asset(conn, cfg, ready.asset_id, clip_s=25.0,
                                 game="Mobile Legends", character="Miya")
    assert out.video_path.is_file() and out.preview_path.is_file()
    assert out.qa["all_passed"], out.qa["failed"]
    assert out.qa["layout"] == "fit_blur"

    d = conn.execute("SELECT * FROM drafts WHERE id=?", (out.draft_id,)).fetchone()
    assert d["status"] == "REVIEW_REQUIRED"
    assert d["video_sha256"] and d["layout"] == "fit_blur"
    assert d["publish_blocked_reason"] is None

    m = conn.execute("SELECT * FROM draft_metadata WHERE draft_id=?",
                     (out.draft_id,)).fetchone()
    # no event is ever claimed automatically
    assert m["youtube_title"] == "Mobile Legends Miya Gameplay"
    assert m["verification_status"] == "UNVERIFIED"
    assert m["event"] is None


def test_local_only_asset_still_renders_but_marks_the_block(conn, cfg, clip_factory):
    from gce import games
    games.seed(conn)
    src = clip_factory(width=1280, height=720, seconds=75)
    res = ingest.from_local(conn, src, rights_basis="UNKNOWN")
    assert res.publish_scope == "LOCAL_ONLY"
    out = pipeline.process_asset(conn, cfg, res.asset_id, clip_s=25.0)
    assert out.video_path.is_file()
    assert out.publish_blocked_reason and "LOCAL_ONLY" in out.publish_blocked_reason
    assert conn.execute("SELECT status FROM drafts WHERE id=?",
                        (out.draft_id,)).fetchone()["status"] == "REVIEW_REQUIRED"


def test_pending_review_cap_stops_new_work(conn, cfg, ready):
    from dataclasses import replace
    small = replace(cfg, max_pending_review=1)
    pipeline.process_asset(conn, small, ready.asset_id, clip_s=25.0)
    with pytest.raises(pipeline.PipelineRefused) as e:
        pipeline.process_asset(conn, small, ready.asset_id, clip_s=25.0)
    assert "waits instead of making more" in str(e.value)


def test_drafts_per_day_cap_stops_new_work(conn, cfg, ready):
    from dataclasses import replace
    small = replace(cfg, max_drafts_per_day=1, max_pending_review=50)
    pipeline.process_asset(conn, small, ready.asset_id, clip_s=25.0)
    with pytest.raises(pipeline.PipelineRefused) as e:
        pipeline.process_asset(conn, small, ready.asset_id, clip_s=25.0)
    assert "created today" in str(e.value)


def test_stop_switch_stops_the_pipeline(conn, cfg, ready):
    from gce import db
    db.set_stopped(conn, True, "owner pressed stop")
    with pytest.raises(pipeline.PipelineRefused) as e:
        pipeline.process_asset(conn, cfg, ready.asset_id)
    assert "stop switch" in str(e.value)


def test_only_one_render_slot(cfg):
    with pipeline.RenderSlot(cfg.data_dir, 1):
        with pytest.raises(pipeline.PipelineBusy):
            with pipeline.RenderSlot(cfg.data_dir, 1):
                pass
    # the slot is released afterwards
    with pipeline.RenderSlot(cfg.data_dir, 1):
        pass


def test_failed_integrity_blocks_processing(conn, cfg, ready):
    conn.execute("UPDATE assets SET integrity_ok=0, integrity_detail='decode error' "
                 "WHERE id=?", (ready.asset_id,))
    with pytest.raises(pipeline.PipelineRefused) as e:
        pipeline.process_asset(conn, cfg, ready.asset_id)
    assert "integrity" in str(e.value)


def test_rerun_makes_a_new_version_not_a_duplicate_row(conn, cfg, ready):
    from dataclasses import replace
    big = replace(cfg, max_pending_review=50, max_drafts_per_day=50)
    a = pipeline.process_asset(conn, big, ready.asset_id, clip_s=25.0)
    b = pipeline.process_asset(conn, big, ready.asset_id, clip_s=25.0)
    assert a.draft_id != b.draft_id
    versions = [r["version"] for r in conn.execute(
        "SELECT version FROM drafts ORDER BY version")]
    assert versions == [1, 2]
