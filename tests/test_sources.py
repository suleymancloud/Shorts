import shutil
from pathlib import Path

import pytest

from shorts import found
from shorts.config import load_channel
from shorts.sources import Candidate
from shorts.sources.peertube import _pick_file
from shorts.sources.rights import HOLD, OK, REJECT, classify_licence, decide
from shorts.state import History


@pytest.mark.parametrize("text,verdict", [
    ("Attribution", OK), ("Attribution - Share Alike", OK), ("Public Domain Dedication", OK),
    ("CC BY 4.0", OK), ("CC BY-SA 3.0", OK), ("CC0", OK),
    ("http://creativecommons.org/licenses/by/4.0/", OK),
    ("http://creativecommons.org/licenses/by-nc/4.0/", REJECT),
    ("Attribution - Non Commercial", REJECT), ("Attribution - No Derivatives", REJECT),
    ("CC BY-NC-SA 4.0", REJECT), ("", HOLD), ("Standard YouTube License", HOLD),
])
def test_classify_licence(text, verdict):
    assert classify_licence(text)[0] == verdict


def test_decide_needs_download_permission():
    assert decide("CC BY 4.0", False, False)[0] == HOLD
    assert decide("CC BY 4.0", None, False)[0] == HOLD
    assert decide("CC BY 4.0", True, True)[0] == OK


def test_pick_file_prefers_smallest_hd():
    files = [{"resolution": {"id": r}, "size": r} for r in (0, 360, 720, 1080, 2160)]
    assert _pick_file(files)["resolution"]["id"] == 720
    assert _pick_file([{"resolution": {"id": 480}}, {"resolution": {"id": 240}}])["resolution"]["id"] == 480


def test_match_game_uses_title_not_description():
    ch = load_channel("channels/bulunan.yaml")
    c = Candidate("peertube", "1", "Brawl Stars Mortis gameplay", "https://x")
    assert found.match_game(c, ch.games) == "brawl"
    c2 = Candidate("peertube", "2", "Tatil videom", "https://x", description="minecraft gibi")
    assert found.match_game(c2, ch.games) == ""


class FakeProv:
    name = "fake"

    def __init__(self):
        self.resolved = 0

    def search(self, q, limit):
        return [Candidate(self.name, q + "1", f"{q} 1v5 clip", "https://ex/1", licence="Attribution", duration=60),
                Candidate(self.name, q + "2", f"{q} clip", "https://ex/2", licence="Attribution - Non Commercial"),
                Candidate(self.name, q + "3", "unrelated", "https://ex/3", licence="Attribution")]

    def resolve(self, c):
        c.download_url, c.download_allowed, c.download_size = "https://ex/f.mp4", True, 1000
        return c


def test_discover_and_edit(monkeypatch, tmp_path):
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from test_clips import _fake_gameplay

    ch = load_channel("channels/bulunan.yaml")
    ch.games = {"brawl": ch.games["brawl"]}
    monkeypatch.setattr(found, "all_providers", lambda names=None: [FakeProv()])
    rep = found.discover(ch, History(tmp_path / "h.json"))
    assert rep["counts"][OK] >= 1 and all(c["game"] == "brawl" for c in rep["eligible"])
    src = tmp_path / "src.mp4"
    _fake_gameplay(src, size="1280x720", secs=(5, 20, 5))
    monkeypatch.setattr(found, "download", lambda c, dest: shutil.copy(src, dest) and dest)
    from shorts.verify import Check
    monkeypatch.setattr(found, "check_gameplay", lambda *a, **k: Check(None, "model yok", {}))
    held = found.edit_first(ch, History(tmp_path / "h.json"), rep, tmp_path / "out", clip_seconds=15)
    assert held["status"] != "onay bekliyor" and "beklet" in held["tried"][0]["reason"]
    monkeypatch.setattr(found, "check_gameplay", lambda *a, **k: Check(True, "ok", {"is_in_game_footage": True}))
    out = found.edit_first(ch, History(tmp_path / "h.json"), rep, tmp_path / "out", clip_seconds=15)
    assert out["status"] == "onay bekliyor"
    assert "Kaynak video" in out["metadata"]["description"] and "Lisans: CC BY" in out["metadata"]["description"]
    assert out["metadata"]["title"].startswith("Brawl Stars")
    assert Path(next((tmp_path / "out").glob("*/video.mp4"))).stat().st_size > 10_000


def test_verify_without_key(monkeypatch, tmp_path):
    from shorts import verify
    for k in ("GEMINI_API_KEY", "LLM_BASE_URL", "LLM_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    r = verify.check_gameplay(tmp_path / "x.mp4", 0, 10, "Roblox", "t", tmp_path)
    assert r.ok is None


def test_title_cleans_underscores():
    ch = load_channel("channels/bulunan.yaml")
    c = Candidate("peertube", "1", "Brawl_Stars_Simulator", "https://x", licence="Attribution", game="brawl")
    assert found.build_metadata(c, ch, 0, 30).title.startswith("Brawl Stars Simulator")


def test_edit_many_distinct(monkeypatch, tmp_path):
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from test_clips import _fake_gameplay
    from shorts.verify import Check

    ch = load_channel("channels/bulunan.yaml")
    src = tmp_path / "src.mp4"
    _fake_gameplay(src, size="1280x720", secs=(5, 20, 5))
    monkeypatch.setattr(found, "download", lambda c, dest: shutil.copy(src, dest) and dest)
    monkeypatch.setattr(found, "check_gameplay", lambda *a, **k: Check(True, "ok", {"visible_summary": "x"}))
    elig = [Candidate("p", str(i), t, "https://x", licence="Attribution", game=g, download_url="https://x/f.mp4",
                      download_allowed=True).to_dict()
            for i, (t, g) in enumerate([("Roblox A", "roblox"), ("Roblox A", "roblox"), ("Roblox B", "roblox"),
                                        ("Minecraft C", "minecraft")])]
    rep = found.edit_many(ch, History(tmp_path / "h.json"), {"eligible": elig}, tmp_path / "out", count=5,
                          clip_seconds=15)
    titles = [r["source"]["title"] for r in rep["ready"]]
    assert len(titles) == 3 and len(set(titles)) == 3 and rep["ready"][1]["game"] == "minecraft"
    assert "Paylaşıma hazır" in found.ready_list_md(rep)


def test_series_part2_when_ends_mid_action(monkeypatch, tmp_path):
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from test_clips import _fake_gameplay
    from shorts.verify import Check

    ch = load_channel("channels/bulunan.yaml")
    ch.games = {"brawl": ch.games["brawl"]}
    monkeypatch.setattr(found, "all_providers", lambda names=None: [FakeProv()])
    rep = found.discover(ch, History(tmp_path / "h.json"))
    src = tmp_path / "src.mp4"
    _fake_gameplay(src, size="1280x720", secs=(5, 20, 20))
    monkeypatch.setattr(found, "download", lambda c, dest: shutil.copy(src, dest) and dest)
    data = {"is_in_game_footage": True, "ends_mid_action": True, "hook_title_tr": "Son çatışmada ne olacak?"}
    monkeypatch.setattr(found, "check_gameplay", lambda *a, **k: Check(True, "ok", data))
    out = found.edit_many(ch, History(tmp_path / "h.json"), rep, tmp_path / "out", count=1, clip_seconds=15)
    titles = [r["metadata"]["title"] for r in out["ready"]]
    assert len(titles) == 2
    assert "Part 1" in titles[0] and "Part 2" in titles[1]
    assert out["ready"][1]["start"] == out["ready"][0]["end"]
    assert "Devamı Part 2" in out["ready"][0]["metadata"]["description"]
    assert len(list((tmp_path / "out").glob("*/video.mp4"))) == 2


def test_with_part():
    from shorts import hooks
    assert hooks.with_part("Brawl Stars: Son iki takım! Part 3", 1) == "Brawl Stars: Son iki takım! | Part 1"
