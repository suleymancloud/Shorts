from datetime import datetime, timezone

from shorts import performance

PUB = [{"youtube_id": "v1", "published_at": "2026-12-13T16:07:19Z", "title": "T"}]


def test_measure_records_due_checkpoints_once():
    store = {}
    now = datetime(2026, 12, 14, 17, 0, tzinfo=timezone.utc)
    new = performance.measure(PUB, store, now, {"v1": {"views": 120, "likes": 4, "comments": 1}})
    assert new == [{"id": "v1", "checkpoint": "24h"}]
    m = store["v1"]["checkpoints"]["24h"]["metrics"]
    assert m["views"]["value"] == 120 and m["average_view_duration"]["value"] is None
    assert performance.measure(PUB, store, now, {}) == []
    assert "izlenme 120" in performance.report_md(store)


def test_measure_never_invents_missing_stats():
    store = {}
    now = datetime(2026, 12, 21, 0, 0, tzinfo=timezone.utc)
    new = performance.measure(PUB, store, now, {})
    assert {n["checkpoint"] for n in new} == {"24h", "72h", "7d"}
    assert all(v["value"] is None for v in store["v1"]["checkpoints"]["7d"]["metrics"].values())
