import re
import shutil
import sys
from pathlib import Path

import pytest

from shorts import editorial, found
from shorts.config import load_channel
from shorts.sources import Candidate
from shorts.state import History

sys.path.insert(0, str(Path(__file__).parent))
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg yok")

REVIEW_OK = {
    "scores": {"hook": {"points": 24, "t": "0-2s", "reason": "Mortis ilk karede rakibin üstüne atlıyor"},
               "interest": {"points": 22, "t": "2-8s", "reason": "yakın dövüş sürüyor"},
               "pace": {"points": 18, "t": "0-10s", "reason": "bekleme yok"},
               "payoff": {"points": 14, "t": "8-10s", "reason": "rakip eleniyor"},
               "av_quality": {"points": 9, "t": "tümü", "reason": "HUD görünür, net"},
               "title_fit": {"points": 5, "t": "tümü", "reason": "başlıklar görüntüye uyuyor"}},
    "first_2s": "Mortis atlıyor", "strongest_moment": {"t": 6, "what": "eliminates an enemy"},
    "unneeded": [], "outcome": "eliminates an enemy",
    "titles": {"seo": "Brawl Stars Mortis yakın dövüş", "curiosity": "Bu kaçış nasıl oldu? 😳",
               "community": "Mortis gerçekten kaçtı mı?"},
    "description_tr": "Brawl Stars'ta Mortis son anda rakibini eliyor.",
}


def fake_vision(analysis_overrides=None, review=None, calls=None):
    def ask(prompt, images):
        if calls is not None:
            calls.append(prompt[:40])
        m = re.search(r"cover ([\d.]+)s to ([\d.]+)s", prompt)
        if m:
            a, b = float(m.group(1)), float(m.group(2))
            h = max(a + 2, 6.0)
            d = {"is_in_game_footage": True, "real_people_visible": False, "confidence": 0.9,
                 "visible_summary": "Mortis fights in Showdown", "characters_seen": ["Mortis"],
                 "events": [{"t": h + 4, "type": "kill", "what": "eliminates an enemy", "confidence": 0.8}],
                 "hook": {"t": h, "kind": "hard_fight", "what": "jumps into a close fight"},
                 "setup_start": h - 1, "climax_t": h + 4, "payoff_end": min(b, h + 10),
                 "outcome_visible": True, "outcome": "eliminates an enemy", "dead_spans": [],
                 "ends_on_tension": False, "continues_previous": True}
            d.update(analysis_overrides(a, b, prompt) if callable(analysis_overrides) else (analysis_overrides or {}))
            return d
        return review or REVIEW_OK
    return ask


def test_candidate_windows_around_peaks():
    scores = [0.0] * 200
    for i in range(60, 70):
        scores[i] = 1.0
    for i in range(150, 155):
        scores[i] = 0.8
    w = editorial.candidate_windows(scores, n=3)
    assert w[0][0] <= 60 and w[0][1] >= 70 and w[0][1] - w[0][0] <= 60
    assert any(a <= 152 <= b for a, b in w)


def test_plan_opens_on_hook_and_cuts_dead_time():
    data = {"_window": [100, 160], "hook": {"t": 104, "kind": "hard_fight"}, "setup_start": 100,
            "climax_t": 140, "payoff_end": 146, "dead_spans": [[110, 125]]}
    plan = editorial.build_plan(data, [0.5] * 300, 300)
    assert plan.segments[0][0] == pytest.approx(103.7)
    assert not plan.teaser
    assert any(c["from"] >= 110 for c in plan.cuts)
    assert 7 <= plan.total <= 60 and plan.total < 146 - 103.7  # boş an kesildi
    assert editorial.to_edit_time(104, plan) == pytest.approx(0.3)


def test_plan_moves_late_hook_to_opening():
    data = {"_window": [0, 60], "hook": {"t": 40, "kind": "last_second_save"}, "setup_start": 20,
            "climax_t": 41, "payoff_end": 45, "outcome_visible": True}
    plan = editorial.build_plan(data, [0.5] * 100, 100)
    assert plan.teaser and plan.segments[0][0] == pytest.approx(39.7)
    assert plan.segments[-1][1] == pytest.approx(45)
    # Sonuç görünmüyorsa soğuk açılış yok; zaman sırası korunur
    plan2 = editorial.build_plan({**data, "outcome_visible": False, "payoff_end": 50}, [0.5] * 100, 100)
    assert not plan2.teaser and plan2.segments[0][0] == pytest.approx(39.7) and len(plan2.segments) == 1


def test_plan_does_not_stretch_short_event():
    data = {"_window": [0, 60], "hook": {"t": 10, "kind": "reflex"}, "setup_start": 9, "climax_t": 12,
            "payoff_end": 19}
    plan = editorial.build_plan(data, [0.5] * 60, 60)
    assert plan.total < 12 and plan.bucket == "7-15 sn"


def test_plan_rejects_too_short_and_caps_long():
    with pytest.raises(editorial.EditorialError):
        editorial.build_plan({"_window": [0, 60], "hook": {"t": 10, "kind": "reflex"}, "setup_start": 9.5,
                              "climax_t": 11, "payoff_end": 12.5}, [0.5] * 60, 60)
    long = editorial.build_plan({"_window": [0, 120], "hook": {"t": 2, "kind": "hard_fight"}, "setup_start": 0,
                                 "climax_t": 100, "payoff_end": 110}, [0.5] * 130, 130)
    assert long.total <= 60.5


def test_gate_analysis_rejects_weak_or_unsafe():
    base = {"is_in_game_footage": True, "confidence": 0.9, "hook": {"t": 1, "kind": "hard_fight"}}
    editorial.gate_analysis(base)
    for bad in ({"hook": None}, {"hook": {"t": 1, "kind": "walking"}}, {"real_people_visible": True},
                {"is_in_game_footage": False}, {"confidence": 0.3}, {"modded_or_private_server": True}):
        with pytest.raises(editorial.EditorialError):
            editorial.gate_analysis({**base, **bad})


def test_score_needs_reasons_and_respects_measurements():
    sig = {"first2_activity": 0.1, "median_activity": 0.6, "dead_ratio": 0.5}
    sc = editorial.score(REVIEW_OK, sig)
    assert sc["criteria"]["hook"]["points"] == 12 and sc["criteria"]["pace"]["points"] == 10
    assert sc["total"] == 12 + 22 + 10 + 14 + 9 + 5 and sc["band"] == "revize et, sonra onaya sun"
    good = editorial.score(REVIEW_OK, {"first2_activity": 0.7, "median_activity": 0.6, "dead_ratio": 0.0})
    assert good["total"] == 92 and good["band"] == "onaya sun"
    no_reason = {"scores": {"hook": {"points": 25}}}
    assert editorial.score(no_reason, {})["criteria"]["hook"]["points"] == 0
    over = {"scores": {"hook": {"points": 99, "t": "0-2", "reason": "x"}}}
    assert editorial.score(over, {})["criteria"]["hook"]["points"] == 25


def test_titles_reject_unverified_claims():
    data = {"visible_summary": "Miya fights", "characters_seen": ["Miya"], "events": []}
    rev = {"titles": {"seo": "Miya 1v5", "curiosity": "Bu 1v5'ten nasıl kurtuldu? 😳",
                      "community": "Miya gerçekten bunu yaptı mı?!"}}
    tl = editorial.titles(rev, data, "Mobile Legends", "Miya gameplay")
    assert tl["seo"] is None and tl["curiosity"] is None and tl["community"]
    data["events"] = [{"t": 3, "type": "1v5", "what": "Miya fights 1v5 and survives"}]
    tl = editorial.titles(rev, data, "Mobile Legends", "Miya gameplay")
    assert tl["seo"] == "Mobile Legends Miya 1v5" and tl["curiosity"]


def test_series_needs_all_five_conditions():
    p1 = {"analysis": {"ends_on_tension": True, "outcome_visible": False}, "score": {"total": 86}}
    p2 = {"analysis": {"continues_previous": True, "outcome_visible": True}, "score": {"total": 80}, "video": "v"}
    assert editorial.series_ok(p1, p2) == (True, [])
    assert not editorial.series_ok(p1, None)[0]
    assert not editorial.series_ok({**p1, "score": {"total": 60}}, p2)[0]
    assert not editorial.series_ok(p1, {**p2, "analysis": {"continues_previous": False, "outcome_visible": True}})[0]
    assert not editorial.series_ok(p1, {**p2, "analysis": {"continues_previous": True, "outcome_visible": False}})[0]
    assert not editorial.series_ok({**p1, "analysis": {"ends_on_tension": False}}, p2)[0]


@needs_ffmpeg
def test_render_plan_variable_length(tmp_path):
    from test_clips import _fake_gameplay

    from shorts import clips, ffmpeg
    src_path = tmp_path / "s.mp4"
    _fake_gameplay(src_path, secs=(5, 20, 5))
    src = clips.probe_source(clips.Source(src_path, "brawl", "s"))
    plan = editorial.Plan([(8.0, 10.0), (6.0, 14.0), (17.0, 20.0)], True, 8.0, 12.0, 20.0, 13.0, "7-15 sn")
    ch = load_channel("channels/bulunan.yaml")
    out = tmp_path / "o" / "video.mp4"
    editorial.render_plan(src, plan, ch, out)
    assert abs(ffmpeg.duration(out) - 13.0) < 0.4
    sig = editorial.edit_signals(out, tmp_path)
    assert (sig["width"], sig["height"]) == (1080, 1920) and sig["mean_volume_db"] > -45


@needs_ffmpeg
def test_edit_first_strong_video(monkeypatch, tmp_path):
    from test_clips import _fake_gameplay
    ch = load_channel("channels/bulunan.yaml")
    src = tmp_path / "src.mp4"
    _fake_gameplay(src, secs=(5, 20, 5))
    monkeypatch.setattr(found, "download", lambda c, dest: shutil.copy(src, dest) and dest)
    monkeypatch.setattr(editorial, "ask_vision", fake_vision())
    elig = [Candidate("p", "1", "Brawl Stars Mortis gameplay", "https://x", licence="Attribution", game="brawl",
                      download_url="https://x/f.mp4", download_allowed=True, verdict="uygun").to_dict()]
    rep = found.edit_first(ch, History(tmp_path / "h.json"), {"eligible": elig}, tmp_path / "out")
    assert rep["status"] == "onay bekliyor", rep
    e = rep["editorial"]
    assert e["score"]["total"] >= 80 and all(g["pass"] for g in e["gates"].values())
    assert 7 <= rep["duration"] <= 15  # 12 sn'lik olay 30 sn'ye uzatılmadı
    assert rep["metadata"]["title"].startswith("Brawl Stars: Bu kaçış nasıl oldu?")
    assert "Part" not in rep["metadata"]["title"] and "series_next" not in rep
    assert "Brawl Stars Mortis yakın dövüş" in found.ready_list_md({"ready": [rep]})


@needs_ffmpeg
def test_weak_video_is_skipped_not_published(monkeypatch, tmp_path):
    from test_clips import _fake_gameplay
    ch = load_channel("channels/bulunan.yaml")
    src = tmp_path / "src.mp4"
    _fake_gameplay(src, secs=(5, 20, 5))
    monkeypatch.setattr(found, "download", lambda c, dest: shutil.copy(src, dest) and dest)
    weak = {**REVIEW_OK, "scores": {k: {**v, "points": v["points"] // 2} for k, v in REVIEW_OK["scores"].items()}}
    monkeypatch.setattr(editorial, "ask_vision", fake_vision(review=weak))
    elig = [Candidate("p", "1", "Brawl Stars gameplay", "https://x", licence="Attribution", game="brawl",
                      download_url="https://x/f.mp4", download_allowed=True, verdict="uygun").to_dict()]
    rep = found.edit_many(ch, History(tmp_path / "h.json"), {"eligible": elig}, tmp_path / "out", count=3)
    assert rep["ready"] == [] and "reddedildi" in rep["tried"][0]["reason"]
    assert not list((tmp_path / "out").glob("*/video.mp4"))


@needs_ffmpeg
def test_part_series_only_when_continuation_verified(monkeypatch, tmp_path):
    from test_clips import _fake_gameplay
    ch = load_channel("channels/bulunan.yaml")
    src = tmp_path / "src.mp4"
    _fake_gameplay(src, secs=(5, 40, 5))
    monkeypatch.setattr(found, "download", lambda c, dest: shutil.copy(src, dest) and dest)
    monkeypatch.setattr(editorial.clips if hasattr(editorial, "clips") else found.clips, "activity",
                        lambda s, w: [0.6] * int(s.duration))
    tension = lambda a, b, p: ({"ends_on_tension": True, "outcome_visible": False, "outcome": "",  # noqa: E731
                                "payoff_end": 16} if "Context:" not in p else {})
    monkeypatch.setattr(editorial, "ask_vision", fake_vision(tension))
    elig = [Candidate("p", "1", "Brawl Stars gameplay", "https://x", licence="Attribution", game="brawl",
                      download_url="https://x/f.mp4", download_allowed=True, verdict="uygun").to_dict()]
    out = found.edit_many(ch, History(tmp_path / "h.json"), {"eligible": elig}, tmp_path / "out", count=1)
    titles = [r["metadata"]["title"] for r in out["ready"]]
    assert len(titles) == 2 and "Part 1" in titles[0] and "Part 2" in titles[1], out
    assert "Devamı Part 2" in out["ready"][0]["metadata"]["description"]
    # Devam aynı anı göstermiyorsa seri yok
    no_cont = lambda a, b, p: tension(a, b, p) or {"continues_previous": False}  # noqa: E731
    monkeypatch.setattr(editorial, "ask_vision", fake_vision(no_cont))
    out2 = found.edit_many(ch, History(tmp_path / "h2.json"), {"eligible": elig}, tmp_path / "out2", count=1)
    assert len(out2["ready"]) == 1 and "Part" not in out2["ready"][0]["metadata"]["title"]
    assert "Part 2 aynı anın devamı değil" in out2["ready"][0]["series"]["why_not"]


@needs_ffmpeg
def test_reevaluate_old_and_new(monkeypatch, tmp_path):
    from test_clips import _fake_gameplay

    from shorts import reevaluate
    src = tmp_path / "src.mp4"
    _fake_gameplay(src, secs=(5, 30, 5))

    class Prov:
        def resolve(self, c):
            c.title = c.title or "Brawl Stars gameplay"
            c.licence, c.download_url, c.download_allowed = "Attribution", "https://x/f.mp4", True
            return c
    monkeypatch.setitem(reevaluate.PROVIDERS, "fake", Prov)
    monkeypatch.setattr(reevaluate, "download", lambda c, dest: shutil.copy(src, dest) and dest)
    monkeypatch.setattr(editorial, "ask_vision", fake_vision())
    lst = tmp_path / "l.yaml"
    lst.write_text("videos:\n  - {name: v1, provider: fake, id: '1', page_url: 'https://x', game: brawl, old: [0, 30]}\n")
    rep = reevaluate.run(load_channel("channels/bulunan.yaml"), lst, tmp_path / "out")
    r = rep["videos"][0]
    assert "error" not in r, r
    assert r["old"]["score"]["total"] <= r["new"]["editorial"]["score"]["total"]
    assert r["old"]["suggested_length"].endswith("sn)")
    assert (tmp_path / "out" / "yeni-v1" / "video.mp4").exists()
    reevaluate.save(rep, tmp_path / "out")
    md = (tmp_path / "out" / "yeniden-degerlendirme.md").read_text()
    assert "Eski kesim" in md and "Yeni kurgu" in md


@needs_ffmpeg
def test_mid_score_is_revised_then_presented(monkeypatch, tmp_path):
    """65-79: başka pencere denenir, sonra onaya sunulur (Süleyman, 13.12.2026)."""
    from test_clips import _fake_gameplay
    ch = load_channel("channels/bulunan.yaml")
    src = tmp_path / "src.mp4"
    _fake_gameplay(src, secs=(5, 40, 5))
    monkeypatch.setattr(found, "download", lambda c, dest: shutil.copy(src, dest) and dest)
    mid = {**REVIEW_OK, "scores": {**REVIEW_OK["scores"],
                                   "interest": {"points": 14, "t": "2-8s", "reason": "dövüş kısa"},
                                   "payoff": {"points": 8, "t": "8-10s", "reason": "sonuç kısmen görünüyor"}}}
    calls = []
    monkeypatch.setattr(editorial, "ask_vision", fake_vision(review=mid, calls=calls))
    elig = [Candidate("p", "1", "Brawl Stars gameplay", "https://x", licence="Attribution", game="brawl",
                      download_url="https://x/f.mp4", download_allowed=True, verdict="uygun").to_dict()]
    rep = found.edit_first(ch, History(tmp_path / "h.json"), {"eligible": elig}, tmp_path / "out")
    total = rep["editorial"]["score"]["total"]
    assert 65 <= total < 80, rep
    assert rep["status"] in found.APPROVABLE and rep["publish_ready"]


@needs_ffmpeg
def test_part1_only_when_source_has_no_continuation(monkeypatch, tmp_path):
    """Devamı hiç yoksa ve video yarıda kalıyorsa 'Part 1' yazılır, 'Devamı Part 2'de' yazılmaz."""
    from test_clips import _fake_gameplay
    ch = load_channel("channels/bulunan.yaml")
    src = tmp_path / "src.mp4"
    _fake_gameplay(src, secs=(5, 12, 1))
    monkeypatch.setattr(found, "download", lambda c, dest: shutil.copy(src, dest) and dest)
    tension = lambda a, b, p: {"ends_on_tension": True, "outcome_visible": False, "outcome": "",  # noqa: E731
                               "payoff_end": b}
    monkeypatch.setattr(editorial, "ask_vision", fake_vision(tension))
    elig = [Candidate("p", "1", "Brawl Stars gameplay", "https://x", licence="Attribution", game="brawl",
                      download_url="https://x/f.mp4", download_allowed=True, verdict="uygun").to_dict()]
    rep = found.edit_first(ch, History(tmp_path / "h.json"), {"eligible": elig}, tmp_path / "out")
    assert rep.get("series", {}).get("part1_only"), rep
    assert "Part 1" in rep["metadata"]["title"]
    assert "Devamı Part 2" not in rep["metadata"]["description"]


@needs_ffmpeg
def test_many_clips_from_one_long_source_without_overlap(monkeypatch, tmp_path):
    """Uzun bir kaynaktan çakışmayan birden fazla an; daha önce yayınlanan aralık atlanır."""
    from test_clips import _fake_gameplay
    ch = load_channel("channels/bulunan.yaml")
    src = tmp_path / "src.mp4"
    _fake_gameplay(src, secs=(5, 140, 5))
    monkeypatch.setattr(found, "download", lambda c, dest: shutil.copy(src, dest) and dest)
    monkeypatch.setattr(found.clips, "activity", lambda s, w: [0.6] * int(s.duration))
    monkeypatch.setattr(editorial, "ask_vision", fake_vision())
    elig = [Candidate("p", "1", "Brawl Stars gameplay", "https://x", licence="Attribution", game="brawl",
                      download_url="https://x/f.mp4", download_allowed=True, verdict="uygun").to_dict()]
    out = found.edit_many(ch, History(tmp_path / "h.json"), {"eligible": elig}, tmp_path / "out", count=5)
    spans = [(r["start"], r["end"]) for r in out["ready"]]
    assert 2 <= len(spans) <= found.PER_SOURCE, out
    for i, (a, b) in enumerate(spans):
        for c, d in spans[i + 1:]:
            assert b <= c or d <= a
