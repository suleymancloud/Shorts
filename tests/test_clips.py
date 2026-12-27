"""Oyun klibi modu: oyun tespiti, en iyi an seçimi ve dikey montaj."""
import random
import shutil
import subprocess

import pytest

from shorts import ffmpeg
from shorts.clip_pipeline import NoFootage, load_games, plan, produce_clip
from shorts.clips import Game, best_window, clip_length, detect_game, find_sources
from shorts.config import Channel, load_channel
from shorts.metadata import build_clip
from shorts.state import History

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg yok")


def _games():
    return load_games(load_channel("channels/oyun.yaml"))


def test_detect_game_by_folder_and_name(tmp_path):
    g = _games()
    assert detect_game(tmp_path / "mlbb" / "kayit1.mp4", g, tmp_path) == "mlbb"
    assert detect_game(tmp_path / "Screen_Recording_Brawl_Stars_2.mp4", g, tmp_path) == "brawl"
    assert detect_game(tmp_path / "x" / "roblox-obby.mov", g, tmp_path) == "roblox"
    assert detect_game(tmp_path / "html-dersi.mp4", g, tmp_path) is None


def test_best_window_finds_active_part_and_skips_taken():
    scores = [0.0] * 20 + [1.0] * 20 + [0.0] * 20
    assert best_window(scores, 15) in range(20, 26)
    # İlk kullanılan aralığa binmeyen ikinci pencere
    second = best_window(scores, 15, taken=[(20, 35)])
    assert second is not None and (second >= 40 or second + 15 <= 15)
    assert best_window([1.0] * 10, 15) is None


def test_clip_length_limits():
    assert clip_length(600, 30) == 30
    assert clip_length(20, 30) == 19
    assert clip_length(8, 30) == 0
    assert clip_length(600, 90) == 58


def test_build_clip_metadata():
    ch = load_channel("channels/oyun.yaml")
    g = _games()["mlbb"]
    m = build_clip("Mobile Legends günün klibi", g, ch)
    assert m.title.endswith("#shorts")
    assert "#mlbb" in m.description and m.category_id == "20"
    assert "Mobile Legends" in m.tags


def _fake_gameplay(path, size="1280x720", secs=(20, 20, 20)):
    """Sakin / hareketli+gürültülü / sakin bölümlerden oluşan sahte oyun kaydı."""
    a, b, c = secs
    w, h = size.split("x")
    lavfi = (
        f"color=c=0x203040:s={size}:r=30:d={a}[v0];testsrc2=s={size}:r=30:d={b}[v1];"
        f"color=c=0x203040:s={size}:r=30:d={c}[v2];"
        f"sine=f=220:d={a},volume=0.02[a0];sine=f=440:d={b},volume=0.8[a1];sine=f=220:d={c},volume=0.02[a2];"
        f"[v0][a0][v1][a1][v2][a2]concat=n=3:v=1:a=1[v][a]"
    )
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-filter_complex", lavfi,
                    "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    str(path)], check=True)


@needs_ffmpeg
def test_plan_picks_action_and_renders_vertical(tmp_path):
    inbox = tmp_path / "inbox" / "mlbb"
    inbox.mkdir(parents=True)
    _fake_gameplay(inbox / "mac1.mp4")
    ch = load_channel("channels/oyun.yaml")
    ch.inbox_dir = str(tmp_path / "inbox")
    ch.clip_seconds = 15
    hist = History(tmp_path / "h.json")
    work = tmp_path / "w"
    work.mkdir()
    src, game, start, length = plan(ch, hist, work, random.Random(1))
    assert game.key == "mlbb" and length == 15
    assert 19 <= start <= 26, start

    rep = produce_clip(ch, out_dir=tmp_path / "out", history=hist, do_upload="no", record=True, seed=1)
    out = tmp_path / "out" / next((tmp_path / "out").iterdir()).name / "video.mp4"
    info = ffmpeg.probe(out)
    v = [s for s in info["streams"] if s["codec_type"] == "video"][0]
    assert (v["width"], v["height"]) == (1080, 1920)
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert 14 < rep["duration"] < 16 and rep["layout"] == "yatay"
    assert hist.segments("oyun", src.id)  # kaydedildi

    # Aynı kayıttan ikinci klip ilkine binmez
    _, _, start2, _ = plan(ch, hist, work, random.Random(2))
    assert abs(start2 - rep["start"]) >= 15


@needs_ffmpeg
def test_vertical_source_fills_screen(tmp_path):
    inbox = tmp_path / "inbox" / "roblox"
    inbox.mkdir(parents=True)
    _fake_gameplay(inbox / "dikey.mp4", size="720x1280", secs=(5, 15, 5))
    ch = load_channel("channels/oyun.yaml")
    ch.inbox_dir = str(tmp_path / "inbox")
    ch.clip_seconds = 12
    rep = produce_clip(ch, out_dir=tmp_path / "out", history=History(tmp_path / "h.json"), do_upload="no", seed=1)
    assert rep["layout"] == "dikey" and rep["game"] == "roblox"


def test_empty_inbox(tmp_path):
    ch = load_channel("channels/oyun.yaml")
    ch.inbox_dir = str(tmp_path / "yok")
    with pytest.raises(NoFootage):
        plan(ch, History(tmp_path / "h.json"), tmp_path, random.Random())
