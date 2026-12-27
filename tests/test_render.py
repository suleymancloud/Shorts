"""Ağ gerektirmeyen uçtan uca duman testi (sessiz TTS + yerel görseller)."""
import random
import shutil

import pytest
from PIL import Image

from shorts import ffmpeg
from shorts.config import Channel
from shorts.metadata import build
from shorts.pipeline import produce
from shorts.script import from_dict
from shorts.state import History

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg yok")


def test_end_to_end_offline(tmp_path, monkeypatch):
    monkeypatch.setenv("TTS_ENGINES", "silent")
    brand = tmp_path / "brand"
    brand.mkdir()
    Image.new("RGB", (1600, 900), (200, 80, 40)).save(brand / "yatay.jpg")
    Image.new("RGB", (900, 1600), (40, 120, 200)).save(brand / "dikey.jpg")
    ch = Channel(slug="t", name="T", cta_text="Uygulamayı indir", brand_dir=str(brand),
                 visual_sources=["local", "gradient"], queue_dir=str(tmp_path / "q"))
    words = " ".join(["kelime"] * 14)
    script = from_dict({"title": "Duman testi", "hook": "Kanca metni",
                        "scenes": [{"text": words}, {"text": words}, {"text": words}]}, default_id="smoke")
    hist = History(tmp_path / "h.json")
    rep = produce(ch, out_dir=tmp_path / "out", history=hist, script=script, do_upload="no", seed=3)
    info = ffmpeg.probe(tmp_path / "out" / next((tmp_path / "out").iterdir()).name / "video.mp4")
    v = [s for s in info["streams"] if s["codec_type"] == "video"][0]
    assert (v["width"], v["height"]) == (1080, 1920)
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert 15 < rep["duration"] < 25
    assert rep["visual_sources"] == ["local", "local", "local"]  # son sahne ilk görseli tekrar kullanır
    assert hist.items == []  # yüklenmeyen video geçmişe yazılmaz


def test_metadata_shorts_tag():
    ch = Channel(slug="t", name="T", cta_text="İndir", cta_link="https://example.com", hashtags=["a"], tags=["x"])
    words = " ".join(["k"] * 15)
    s = from_dict({"title": "Başlık", "scenes": [{"text": words}] * 3, "tags": ["y"]})
    m = build(s, ch, ["foto — yazar (CC BY 4.0)"])
    assert m.title.endswith("#shorts")
    assert "https://example.com" in m.description and "CC BY 4.0" in m.description
    assert m.tags == ["y", "x"]
