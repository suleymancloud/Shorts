"""Tek kaynak → çok olay → çok render → toplu onay (Süleyman, 13.12.2026 18:31 UTC)."""

import json
import shutil
import sys
from pathlib import Path

import pytest

from shorts import editorial, engine, found
from shorts.config import load_channel
from shorts.pool import Pool
from shorts.sources import Candidate
from shorts.state import History

sys.path.insert(0, str(Path(__file__).parent))
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg yok")


def _cand(key="1", title="Brawl Stars gameplay"):
    return Candidate("p", key, title, "https://x", licence="Attribution", game="brawl",
                     download_url=f"https://x/{key}.mp4", download_allowed=True, verdict="uygun")


def test_event_windows_cover_whole_video_and_skip_used_and_tried():
    scores = [0.0] * 600
    for p in (50, 150, 250, 350, 450, 550):
        for i in range(p, p + 5):
            scores[i] = 1.0
    w = engine.event_windows(scores, 600)
    centers = sorted(a + 35 for a, _ in w)
    assert len(w) >= 6 and centers[0] < 100 and centers[-1] > 500  # videonun tamamı
    w2 = engine.event_windows(scores, 600, used=[(140, 160)], tried=[(w[0][0], w[0][1])])
    assert not any(a < 160 and b > 140 for a, b in w2)
    assert w[0] not in w2


def test_pool_downloads_once_and_keeps_hash(tmp_path):
    calls = []

    def dl(c, dest):
        calls.append(c.key)
        dest.write_bytes(b"video-bytes")
        return dest
    pool = Pool(tmp_path / "pool")
    p1, i1 = pool.fetch(_cand(), dl)
    p2, i2 = Pool(tmp_path / "pool").fetch(_cand(), dl)  # yeni süreç, aynı havuz
    assert calls == ["p:1"] and p1 == p2
    assert not i1["reused"] and i2["reused"] and len(i1["sha256"]) == 64
    # aynı dosya başka kimlikle gelirse ikinci kopya tutulmaz
    pool = Pool(tmp_path / "pool")
    p3, i3 = pool.fetch(_cand("2"), dl)
    assert p3 == p1 and i3["duplicate_of"] == "p:1" and pool.sources["p:2"]["exhausted"]


@needs_ffmpeg
def test_one_source_many_distinct_events_then_pool_reuse(monkeypatch, tmp_path):
    from test_clips import _fake_gameplay
    from test_editorial import fake_vision
    ch = load_channel("channels/bulunan.yaml")
    src = tmp_path / "src.mp4"
    _fake_gameplay(src, secs=(5, 300, 5))
    downloads = []

    def dl(c, dest):
        downloads.append(c.key)
        shutil.copy(src, dest)
        return dest
    monkeypatch.setattr(found, "download", dl)
    # beş ayrı hareket tepesi
    def act(s, w):
        sc = [0.1] * int(s.duration)
        for p in (20, 80, 140, 200, 260):
            for i in range(p, min(p + 6, len(sc))):
                sc[i] = 1.0
        return sc
    monkeypatch.setattr(found.clips, "activity", act)
    calls = []
    monkeypatch.setattr(editorial, "ask_vision", fake_vision(calls=calls))
    pool = Pool(tmp_path / "pool")
    engine.seed_from_discovery(pool, {"eligible": [_cand().to_dict()]})
    pool.mark_external("p:1", (80, 95), "yayınlandı")  # yayınlanan olay tekrar çıkmasın
    eng = engine.Engine(ch, History(tmp_path / "h.json"), pool, tmp_path / "out", target=10)
    rep = eng.run(scan=False)
    spans = [tuple(r["event_range"]) for r in rep["ready"]]
    assert len(spans) >= 3, rep["sources"]
    for i, (a, b) in enumerate(spans):
        assert not (a < 95 and b > 80)
        for c, d in spans[i + 1:]:
            assert b <= c or d <= a  # aynı olay iki kez yok
    assert all(len(r["sha256"]) == 64 and r["source_sha256"] for r in rep["ready"])
    assert set(rep["timings"]) >= {"tarama", "indirme", "analiz", "render", "toplam"}
    md = engine.approval_list_md(rep)
    assert "Onaya sunulanlar" in md and "A:" in md
    # ikinci çalışma: dosya yeniden indirilmez, kullanılan anlar tekrar üretilmez
    n_calls = len(calls)
    rep2 = engine.Engine(ch, History(tmp_path / "h.json"), Pool(tmp_path / "pool"), tmp_path / "out2",
                         target=10).run(scan=False)
    assert downloads == ["p:1"]
    assert not rep2["ready"] and len(calls) == n_calls  # havuz tükendi, ek görsel çağrı yok
    idx = json.loads((tmp_path / "pool" / "index.json").read_text())
    assert idx["sources"]["p:1"]["exhausted"]


@needs_ffmpeg
def test_mid_score_event_revised_once_only(monkeypatch, tmp_path):
    from test_clips import _fake_gameplay
    from test_editorial import REVIEW_OK, fake_vision
    ch = load_channel("channels/bulunan.yaml")
    src = tmp_path / "src.mp4"
    _fake_gameplay(src, secs=(5, 60, 5))
    monkeypatch.setattr(found, "download", lambda c, dest: shutil.copy(src, dest) and dest)
    monkeypatch.setattr(found.clips, "activity", lambda s, w: [0.1] * 20 + [1.0] * 6 + [0.1] * int(s.duration - 26))
    mid = json.loads(json.dumps(REVIEW_OK))
    mid["scores"]["interest"]["points"] = 12
    mid["scores"]["payoff"]["points"] = 8
    calls = []
    monkeypatch.setattr(editorial, "ask_vision", fake_vision(review=mid, calls=calls))
    pool = Pool(tmp_path / "pool")
    engine.seed_from_discovery(pool, {"eligible": [_cand().to_dict()]})
    rep = engine.Engine(ch, History(tmp_path / "h.json"), pool, tmp_path / "out", target=5).run(scan=False)
    wins = rep["sources"][0]["windows"]
    assert 1 <= len(rep["ready"]) <= wins  # her olaydan en fazla bir Shorts
    assert len(calls) <= 4 * wins  # olay başına en fazla bir revizyon (analiz+inceleme, iki kez)
    for r in rep["ready"]:
        assert editorial.REVISE <= r["editorial"]["score"]["total"] < editorial.STRONG
        assert r["status"] == "revize edildi, onay bekliyor"
    spans = sorted(tuple(r["event_range"]) for r in rep["ready"])
    assert all(b <= c for (_, b), (c, _) in zip(spans, spans[1:]))


def test_pool_path_is_absolute_and_temporary_errors_do_not_close_source(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    pool = Pool(Path("pool"))
    assert pool.root.is_absolute()
    pool.add(_cand())
    pool.note_error("p:1", "indirilemedi: HTTP 429", temporary=True)
    assert "p:1" in pool.open_sources()
    pool.note_error("p:1", "video işlenemedi")
    assert "p:1" in pool.open_sources()  # bir kez daha denenir
    pool.note_error("p:1", "video işlenemedi")
    assert "p:1" not in pool.open_sources()


def test_run_only_selected_games(monkeypatch, tmp_path):
    ch = load_channel("channels/bulunan.yaml")
    pool = Pool(tmp_path / "pool")
    rb = Candidate("p", "2", "Roblox obby", "https://x", licence="CC0", game="roblox",
                   download_url="https://x/2.mp4", download_allowed=True, verdict="uygun")
    engine.seed_from_discovery(pool, {"eligible": [_cand().to_dict(), rb.to_dict()]})
    seen = []
    eng = engine.Engine(ch, History(tmp_path / "h.json"), pool, tmp_path / "out", target=10)
    monkeypatch.setattr(eng, "process", lambda key: seen.append(key))
    eng.run(scan=False, games={"roblox"})
    assert seen == ["p:2"]


def test_unsafe_titles_never_processed():
    for t in ["F*cking My Sister In Roblox", "Ronnie Mcnutt ( Roblox Animation)", "roblox nsfw"]:
        assert found.UNSAFE_RE.search(t), t
    for t in ["Roblox obby gameplay", "Brawl Stars funny moments", "Roblox Doors", "Fall Guys"]:
        assert not found.UNSAFE_RE.search(t), t


def test_vision_down_does_not_burn_windows(tmp_path):
    pool = Pool(tmp_path / "pool")
    engine.seed_from_discovery(pool, {"eligible": [_cand().to_dict()]})
    pool.record_tried("p:1", (10, 20), "beklet: görsel inceleme yapılamadı")
    pool.record_tried("p:1", (30, 40), "ret: oyun içi görüntü değil")
    pool.set_exhausted("p:1", "kullanılmamış aday an kalmadı")
    pool.save()
    p2 = Pool(tmp_path / "pool")
    e = p2.sources["p:1"]
    assert e["tried"] == [[30.0, 40.0]] and not e["exhausted"]


def test_engine_stops_when_vision_down(monkeypatch, tmp_path):
    ch = load_channel("channels/bulunan.yaml")
    eng = engine.Engine(ch, History(tmp_path / "h.json"), Pool(tmp_path / "pool"), tmp_path / "out")
    def boom(*a, **k):
        raise editorial.VisionUnavailable("beklet: görsel inceleme yapılamadı")
    monkeypatch.setattr(eng, "_analyze_cut", boom)
    rec = {"failed": 0, "skipped_same": 0}
    engine.seed_from_discovery(eng.pool, {"eligible": [_cand().to_dict()]})
    assert eng._event(_cand(), None, None, (0, 10), tmp_path, "o0", True, "", "Brawl", {}, rec) is None
    assert eng.done() and rec["failed"] == 0 and eng.pool.tried("p:1") == []
    assert "görsel inceleme durdu" in eng.report()["status"]
