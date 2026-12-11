"""Dailymotion and RUTUBE: discovery only, and never fatal to a scan.

These two providers exist to widen the net. They answer one question - "does a
video about this exist?" - and deliberately answer neither "may I download it?"
nor "may I reuse it commercially?". The tests below pin that separation, so a
later change cannot quietly turn a lead into a file.
"""
from __future__ import annotations


import pytest

from gce import db, scan
from gce.config import Config
from gce.discovery import dailymotion, rutube
from gce.discovery.base import ProviderResult


# --------------------------------------------------------------------------
# Dailymotion
# --------------------------------------------------------------------------
DM_PAGE = {
    "list": [
        {"id": "x8abc1", "title": "Mobile Legends Miya penta kill",
         "description": "ranked game", "owner.screenname": "someplayer",
         "duration": 134, "url": "https://www.dailymotion.com/video/x8abc1",
         "private": False},
        {"id": "x8priv", "title": "private one", "private": True,
         "url": "https://www.dailymotion.com/video/x8priv"},
        {"title": "no id and no url", "private": False},
    ]
}


def test_dailymotion_reads_the_documented_fields(monkeypatch):
    seen = {}

    def fake(url, params):
        seen["url"], seen["params"] = url, params
        return DM_PAGE

    monkeypatch.setattr(dailymotion, "preflight", lambda h: (True, "ok"))
    monkeypatch.setattr(dailymotion, "get_json", fake)
    res = dailymotion.search("Mobile Legends gameplay")

    assert seen["url"] == "https://api.dailymotion.com/videos"
    assert seen["params"]["search"] == "Mobile Legends gameplay"
    assert "owner.screenname" in seen["params"]["fields"]
    assert res.requests_made == 1
    # the private video and the one with no address are both dropped
    assert len(res.candidates) == 1
    c = res.candidates[0]
    assert c.provider == "dailymotion"
    assert c.page_url == "https://www.dailymotion.com/video/x8abc1"
    assert c.title_hint == "Mobile Legends Miya penta kill"
    assert c.creator == "someplayer"
    assert c.duration_s == 134.0


def test_dailymotion_offers_no_file_and_no_licence():
    """Discovery is not permission, and it is not a download route either."""
    import gce.discovery.dailymotion as m
    src = (m.__file__ and open(m.__file__, encoding="utf-8").read()) or ""
    assert "DISCOVERY ONLY" in src


@pytest.mark.parametrize("provider", [dailymotion, rutube])
def test_a_candidate_never_carries_a_download_route(provider, monkeypatch):
    page = DM_PAGE if provider is dailymotion else RU_PAGE
    monkeypatch.setattr(provider, "preflight", lambda h: (True, "ok"))
    monkeypatch.setattr(provider, "get_json", lambda u, p: page)
    for c in provider.search("x").candidates:
        assert c.file_url is None, "no permitted download route exists from here"
        assert c.acquisition_method == "UNKNOWN"
        assert c.license_code is None, "neither site reports a licence we can trust"


@pytest.mark.parametrize("provider", [dailymotion, rutube])
def test_a_blocked_host_is_reported_without_a_single_request(provider, monkeypatch):
    monkeypatch.setattr(provider, "preflight", lambda h: (False, "403 at the proxy"))
    called = []
    monkeypatch.setattr(provider, "get_json",
                        lambda u, p: called.append(u) or {})
    res = provider.search("x")
    assert called == [], "a blocked host must not be dialled"
    assert res.requests_made == 0
    assert "403 at the proxy" in (res.error or "")
    assert res.candidates == []


# --------------------------------------------------------------------------
# RUTUBE
# --------------------------------------------------------------------------
RU_PAGE = {
    "results": [
        {"id": "aaa111", "title": "Roblox obby run",
         "video_url": "https://rutube.ru/video/aaa111/",
         "author": {"name": "kanal"}, "duration": 88,
         "description": "fun run"},
        {"title": "no address at all"},
    ]
}


def test_rutube_reads_its_search_endpoint(monkeypatch):
    seen = {}
    monkeypatch.setattr(rutube, "preflight", lambda h: (True, "ok"))
    monkeypatch.setattr(rutube, "get_json",
                        lambda u, p: (seen.update(url=u, params=p), RU_PAGE)[1])
    res = rutube.search("Roblox gameplay")
    assert seen["url"] == "https://rutube.ru/api/search/video/"
    assert seen["params"]["query"] == "Roblox gameplay"
    assert len(res.candidates) == 1
    c = res.candidates[0]
    assert c.page_url == "https://rutube.ru/video/aaa111/"
    assert c.creator == "kanal"
    assert c.duration_s == 88.0


# --------------------------------------------------------------------------
# The scan as a whole
# --------------------------------------------------------------------------
def test_both_providers_are_in_the_registry_with_queries():
    for name in ("dailymotion", "rutube"):
        assert name in scan.PROVIDERS, f"{name} must be scannable"
        assert scan.DEFAULT_QUERIES.get(name), f"{name} needs at least one query"
        assert "DISCOVERY ONLY" in scan.PROVIDERS[name]["note"]


def _conn(tmp_path):
    return db.open_db(str(tmp_path / "t.db"))


def test_one_provider_failing_does_not_stop_the_others(tmp_path, monkeypatch):
    """The user's rule: a 403 from one source must not end the scan."""
    def boom(q, cfg):
        raise RuntimeError("403 at the proxy")

    def fine(q, cfg):
        return ProviderResult(provider="rutube")

    monkeypatch.setitem(scan.PROVIDERS, "dailymotion",
                        {**scan.PROVIDERS["dailymotion"], "search": boom})
    monkeypatch.setitem(scan.PROVIDERS, "rutube",
                        {**scan.PROVIDERS["rutube"], "search": fine})

    conn = _conn(tmp_path)
    cfg = Config()
    rep = scan.run(conn, cfg, games=["roblox"],
                   providers=["dailymotion", "rutube"])
    names = [p.provider for p in rep.providers]
    assert names == ["dailymotion", "rutube"], "both were attempted"
    assert rep.stopped_reason is None, "the scan itself did not stop"
    conn.close()


def test_a_disabled_provider_says_so_rather_than_pretending(tmp_path):
    conn = _conn(tmp_path)
    cfg = Config(enable_rutube_discovery=False)
    rep = scan.run(conn, cfg, games=["roblox"], providers=["rutube"])
    assert rep.providers[0].blocked_reason == "disabled in configuration"
    assert rep.totals["candidates"] == 0
    conn.close()
