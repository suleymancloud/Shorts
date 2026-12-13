"""Procedural / Satisfying motoru: gerçek simülasyon, seed ile tekrar, sayaç doğruluğu, benzerlik engeli."""

import json
import random
import subprocess

import pytest

pytest.importorskip("pymunk")

from shorts.procedural import produce  # noqa: E402
from shorts.procedural.sims import FORMATS  # noqa: E402

SMALL = {
    "multiply": {"format": "multiply", "arena": "hexagon", "rule": "wall_split", "gravity": 0, "target": 40,
                 "limit": 12, "cooldown": 1.0},
    "race": {"format": "race", "layout": "ramps", "balls": 4, "levels": 3},
    "fit": {"format": "fit", "container": "box", "dropper": "center", "count": 12, "interval": 0.2,
            "pieces": ["square", "circle"]},
    "escape": {"format": "escape", "rule": "gaps", "shape": "circle", "rings": 2, "balls": 3, "limit": 12,
               "gravity": 500},
}


@pytest.mark.parametrize("fmt", list(SMALL))
def test_same_seed_same_simulation_and_counter_is_real(fmt):
    sim1, h1, track1, _ = produce.simulate(SMALL[fmt], 4242)
    sim2, h2, track2, _ = produce.simulate(SMALL[fmt], 4242)
    assert h1 == h2
    assert sim1.result == sim2.result
    # ekrandaki sayaç her karede durumdan yeniden sayılan değerle aynı
    assert all(t["shown"] == t["recount"] for t in track1)
    sim3, h3, _, _ = produce.simulate(SMALL[fmt], 4243)
    assert h3 != h1


def test_every_format_is_registered_and_variants_sample_valid_specs():
    rng = random.Random(1)
    assert set(FORMATS) == set(produce.VARIANTS)
    keys = set()
    for fmt in FORMATS:
        for _ in range(20):
            sp = produce.sample_spec(fmt, rng)
            FORMATS[fmt](sp, 1)  # kurulabiliyor
            keys.add(produce.variant_key(sp))
    assert len(keys) >= 40  # onlarca anlamlı çeşit


def test_result_is_shown_then_follow_for_more_until_last_frame():
    sim, _, track, _ = produce.simulate(SMALL["multiply"], 7)
    assert sim.result is not None and sim.invalid is None
    done = next(i for i, t in enumerate(track) if t["done"])
    followed = next(i for i, t in enumerate(track) if t["followed"])
    assert done < followed < len(track)
    assert track[-1]["followed"]


def test_make_writes_video_report_and_blocks_near_duplicate(tmp_path):
    spec = SMALL["multiply"]
    r1 = produce.make(spec, 11, tmp_path / "a", scale=0.25, registry=[])
    mp4 = tmp_path / "a" / "multiply-11" / "video.mp4"
    assert mp4.exists() and r1["sha256"]
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height", "-of", "json",
                            str(mp4)], capture_output=True, text=True, check=True)
    streams = json.loads(probe.stdout)["streams"]
    assert {s["codec_type"] for s in streams} == {"video", "audio"}
    assert r1["qc"]["deterministic"]["pass"] and r1["qc"]["counter"]["pass"]
    assert r1["qc"]["duration"]["pass"] is False  # 12 sn'lik test videosu 15 sn altında kalır, onaya gitmez
    assert r1["qc_pass"] is False
    reg = [{"id": r1["id"], "variant": r1["variant"], "signature": r1["signature"]}]
    r2 = produce.make(spec, 11, tmp_path / "b", scale=0.25, registry=reg)
    assert r2["sim_hash"] == r1["sim_hash"]
    assert r2["qc"]["not_similar"]["pass"] is False


def test_stuck_or_unanswered_simulation_never_passes_qc():
    sim, h, track, _ = produce.simulate(SMALL["race"], 3)
    sim.invalid = "toplar takıldı"
    checks = produce.qc(sim, track, h, h, [], [], SMALL["race"])
    assert checks["answered"]["pass"] is False
