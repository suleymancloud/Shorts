import json

import pytest

from shorts import publish, upload


def _man(tmp_path, video, **over):
    import hashlib
    m = {"video_on_samples": "x.mp4", "sha256": hashlib.sha256(video.read_bytes()).hexdigest(), "privacy": "public",
         "metadata": {"title": "T #shorts", "description": "d", "tags": [], "category_id": "20", "language": "tr"},
         "approval": {"by": "Süleyman", "at": "2026-12-13T16:05:30Z", "words": "A başlığıyla yayınla"}}
    m.update(over)
    p = tmp_path / "m.json"
    p.write_text(json.dumps(m), encoding="utf-8")
    return p


def test_publish_only_exact_approved_video(tmp_path, monkeypatch):
    v = tmp_path / "v.mp4"
    v.write_bytes(b"onayli")
    seen = {}
    monkeypatch.setattr(upload, "upload", lambda video, meta: seen.update(t=meta.title) or "abc")
    out = publish.run(_man(tmp_path, v), v)
    assert out["youtube_id"] == "abc" and seen["t"] == "T #shorts" and out["privacy"] == "public"
    other = tmp_path / "o.mp4"
    other.write_bytes(b"baska")
    with pytest.raises(publish.NotApproved):
        publish.run(_man(tmp_path, v), other)


def test_publish_needs_approval(tmp_path, monkeypatch):
    v = tmp_path / "v.mp4"
    v.write_bytes(b"x")
    monkeypatch.setattr(upload, "upload", lambda *a: pytest.fail("yüklememeli"))
    with pytest.raises(publish.NotApproved):
        publish.run(_man(tmp_path, v, approval={}), v)
