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


def test_verify_without_key(monkeypatch, tmp_path):
    from shorts import verify
    for k in ("GEMINI_API_KEY", "NVIDIA_API_KEY", "LLM_BASE_URL", "LLM_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    r = verify.check_gameplay(tmp_path / "x.mp4", 0, 10, "Roblox", "t", tmp_path)
    assert r.ok is None


def test_title_cleans_underscores():
    ch = load_channel("channels/bulunan.yaml")
    c = Candidate("peertube", "1", "Brawl_Stars_Simulator", "https://x", licence="Attribution", game="brawl")
    assert found.build_metadata(c, ch, 0, 30).title.startswith("Brawl Stars Simulator")


def test_with_part():
    from shorts import hooks
    assert hooks.with_part("Brawl Stars: Son iki takım! Part 3", 1) == "Brawl Stars: Son iki takım! | Part 1"


def test_discover_finds_eligible(monkeypatch, tmp_path):
    ch = load_channel("channels/bulunan.yaml")
    ch.games = {"brawl": ch.games["brawl"]}
    monkeypatch.setattr(found, "all_providers", lambda names=None: [FakeProv()])
    rep = found.discover(ch, History(tmp_path / "h.json"))
    assert rep["counts"][OK] >= 1 and all(c["game"] == "brawl" for c in rep["eligible"])


def test_vimeo_short_licence_codes():
    from shorts.sources.rights import classify_licence
    assert classify_licence("by") == (OK, "CC BY")
    assert classify_licence("by-sa")[1] == "CC BY-SA"
    assert classify_licence("by-nc")[1] == "ticari kullanım yasak (NC)"
    assert classify_licence("by-nd")[1] == "değiştirme yasak (ND)"
    assert classify_licence("cc0")[1] == "CC0 / kamu malı"


def test_reupload_is_held():
    from shorts.sources.rights import provenance_hold
    assert provenance_hold("Topian Fortnite 1v1s Reupload")
    assert provenance_hold("Fortnite clip", "the channel got taken down due to multiple third-party copyright claims")
    assert provenance_hold("Halo MCC part 8", "Originally uploaded to YouTube: 2020-11-27 Includes original video sources!") is None
