"""Anlatımlı oyun rehberi kanalı: kuyruk, oyun alanı, kart görseli, açıklama notu."""
import json
import random

import yaml
from PIL import Image

from shorts.config import load_channel
from shorts.metadata import build
from shorts.pipeline import load_script_file
from shorts.state import History
from shorts.visuals import from_card, pick_visuals
from shorts.writer import build_prompts, game_of, generate_with_llm, pick_topic, queue_files
from shorts.config import ROOT


def ch():
    return load_channel("channels/oyun-rehber.yaml")


def test_queue_scripts_have_game_and_keywords():
    c = ch()
    files = queue_files(c)
    assert len(files) >= 9
    for f in files:
        s = load_script_file(f)
        assert s.game in c.games, f.name
        assert all(sc.keyword for sc in s.scenes), f.name
        assert c.games[s.game]["label"].split()[0] in s.title, f.name


def test_game_of_topic():
    c = ch()
    assert game_of(c, "Brawl Stars: çalılar") == "brawl"
    assert game_of(c, "Mobile Legends: 1v5") == "mlbb"
    assert game_of(c, "Roblox: lag") == "roblox"
    assert game_of(c, "Minecraft") is None


def test_topics_rotate_games(tmp_path):
    c = ch()
    h = History(tmp_path / "h.json")
    h.add("rehber", "x", "t", topic="Brawl Stars: çalıları akıllıca kullanmak", game="brawl")
    for seed in range(10):
        assert game_of(c, pick_topic(c, h, random.Random(seed))) != "brawl"


def test_metadata_has_disclaimer_and_game_tags():
    c = ch()
    s = load_script_file(ROOT / "content/rehber/004-brawl-gem-grab.yaml")
    m = build(s, c, [])
    assert "Supercell tarafından onaylanmamıştır" in m.description
    assert "#brawlstars" in m.description and "Brawl Stars" in m.tags
    assert m.category_id == "20"


def test_card_visual(tmp_path):
    c = ch()
    s = load_script_file(ROOT / "content/rehber/002-mlbb-mini-harita.yaml")
    v = from_card(s.scenes[0], c, tmp_path, set(), 0, game="mlbb")
    im = Image.open(v.path)
    assert v.source == "card" and im.size == (2160, 3840)
    vis = pick_visuals(s.scenes, c, tmp_path, random.Random(1), game="mlbb")
    assert [x.source for x in vis] == ["card"] * len(s.scenes)  # anahtar yokken hepsi kart


def test_llm_prompt_asks_for_game_and_fills_missing(tmp_path):
    c = ch()
    system, _ = build_prompts(c, "Roblox: lag", [])
    assert '"game"' in system and "keyword" in system and "bedava Robux" in system

    class Fake:
        name = "fake"

        def chat(self, system, user, **kw):
            return json.dumps({
                "title": "Roblox'ta korku oyunlarında hayatta kal", "hook": "Kork ama kaçma",
                "topic": "Roblox: korku oyunlarında hayatta kalmak",
                "scenes": [{"text": " ".join(["kelime"] * 15), "keyword": "KAÇ"} for _ in range(4)],
            }, ensure_ascii=False)

    s = generate_with_llm(c, History(tmp_path / "h.json"), clients=[Fake()], rng=random.Random(0))
    assert s.game == "roblox"
