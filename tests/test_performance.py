from datetime import datetime, timedelta

from shorts import performance


def test_due_checkpoints():
    t0 = datetime(2026, 12, 13, 10)
    assert performance.due_checkpoints(t0, t0 + timedelta(hours=23), set()) == []
    assert performance.due_checkpoints(t0, t0 + timedelta(hours=80), {"24h"}) == ["72h"]
    assert performance.due_checkpoints(t0, t0 + timedelta(days=8), set()) == ["24h", "72h", "7d"]


def test_snapshot_never_invents_missing_metrics():
    s = performance.snapshot({"views": 120})
    assert s["views"]["value"] == 120
    assert s["average_view_percentage"]["value"] is None and "analytics" in s["average_view_percentage"]["reason"]
    assert s["rewatches"]["value"] is None and s["rewatches"]["reason"] == "API vermiyor"


def test_experiment_vars():
    rep = {"game": "brawl", "metadata": {"title": "Brawl Stars: Bu kaçış nasıl oldu? #shorts"},
           "editorial": {"titles": {"curiosity": "Bu kaçış nasıl oldu?"}, "plan": {"bucket": "7-15 sn"},
                         "analysis": {"hook": {"kind": "hard_fight"}}, "score": {"total": 88}}}
    v = performance.experiment_vars(rep)
    assert v == {"game": "brawl", "hook_kind": "hard_fight", "length_bucket": "7-15 sn", "title_type": "curiosity",
                 "series": False, "editorial_score": 88}


def test_measure_without_stats_keeps_checkpoint_due():
    from datetime import datetime, timezone
    from shorts.performance import measure
    pub = [{"youtube_id": "abc", "published_at": "2026-12-13T16:07:00Z", "title": "t", "vars": {}}]
    now = datetime(2026, 12, 14, 17, 0, tzinfo=timezone.utc)
    store: dict = {}
    assert measure(pub, store, now, {}) == []
    assert store["abc"]["checkpoints"] == {}
    # an earlier empty checkpoint is retried once stats exist
    store["abc"]["checkpoints"]["24h"] = {"metrics": {"views": {"value": None, "reason": "video bulunamadı ya da istatistik kapalı"}}}
    new = measure(pub, store, now, {"abc": {"views": 12, "likes": 1, "comments": 0}})
    assert new == [{"id": "abc", "checkpoint": "24h"}]
    assert store["abc"]["checkpoints"]["24h"]["metrics"]["views"]["value"] == 12
