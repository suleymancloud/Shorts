"""Scan orchestration: ceilings, stop switch, persistence and an honest report."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, field

from . import db
from .config import Config
from .discovery import (archiveorg, dailymotion, peertube, rutube, wikimedia,
                        youtube_cc)
from .discovery.base import Candidate, ProviderResult
from .games import SEED
from .rights import SourceFacts, evaluate
from .timeutil import utc_iso

DEFAULT_QUERIES = {
    "wikimedia": ["{game} gameplay", "{game} video game"],
    "archiveorg": ["{game} gameplay"],
    "peertube": ["{game} gameplay", "{game}"],
    "youtube_cc": ["{game} gameplay"],
    "dailymotion": ["{game} gameplay", "{game} montage"],
    "rutube": ["{game} gameplay", "{game}"],
}

# One place that knows every provider. Adding a source means adding a module and
# one line here, not editing a chain of branches inside the scan loop.
#
# A provider is a callable (query, cfg) -> ProviderResult. It reports what the
# source says about itself; gce.rights decides whether that is usable, and the
# acquisition route is a separate question again. A provider that cannot be
# reached sets .error, and that blocks THAT provider only - never the scan.
PROVIDERS: dict[str, dict] = {
    "wikimedia": {
        "search": lambda q, cfg: wikimedia.search(q),
        "enabled": lambda cfg: cfg.enable_wikimedia_discovery,
        "note": "Commons: machine-readable licence, file served directly",
    },
    "archiveorg": {
        "search": lambda q, cfg: archiveorg.search(q),
        "enabled": lambda cfg: cfg.enable_archiveorg_discovery,
        "note": "Internet Archive: licence per item, file served directly",
    },
    "peertube": {
        "search": lambda q, cfg: peertube.search(q),
        "enabled": lambda cfg: cfg.enable_peertube_discovery,
        "note": "SepiaSearch over PeerTube: CC licence enum, file served directly",
    },
    "youtube_cc": {
        "search": lambda q, cfg: youtube_cc.search(q, cfg.youtube_api_key),
        "enabled": lambda cfg: cfg.enable_youtube_cc_discovery,
        "note": "YouTube CC filter: DISCOVERY ONLY, no download route from here",
    },
    "dailymotion": {
        "search": lambda q, cfg: dailymotion.search(q),
        "enabled": lambda cfg: cfg.enable_dailymotion_discovery,
        "note": "Dailymotion keyless search: DISCOVERY ONLY, no download route",
    },
    "rutube": {
        "search": lambda q, cfg: rutube.search(q),
        "enabled": lambda cfg: cfg.enable_rutube_discovery,
        "note": "RUTUBE keyless search: DISCOVERY ONLY, no download route",
    },
}


@dataclass
class ProviderReport:
    provider: str
    requests_made: int = 0
    candidates: int = 0
    usable: int = 0
    pending: int = 0
    rejected: int = 0
    blocked_reason: str | None = None
    pending_reasons: dict[str, int] = field(default_factory=dict)
    acquisition_methods: dict[str, int] = field(default_factory=dict)


@dataclass
class ScanReport:
    started_at: str
    finished_at: str | None = None
    providers: list[ProviderReport] = field(default_factory=list)
    stopped_reason: str | None = None

    @property
    def totals(self) -> dict[str, int]:
        t = {"requests": 0, "candidates": 0, "usable": 0, "pending": 0, "rejected": 0}
        for p in self.providers:
            t["requests"] += p.requests_made
            t["candidates"] += p.candidates
            t["usable"] += p.usable
            t["pending"] += p.pending
            t["rejected"] += p.rejected
        return t

    def to_json(self) -> str:
        return json.dumps(
            {"started_at": self.started_at, "finished_at": self.finished_at,
             "stopped_reason": self.stopped_reason, "totals": self.totals,
             "providers": [asdict(p) for p in self.providers]},
            ensure_ascii=False, indent=2)


def _publisher_state(conn: sqlite3.Connection, game_slug: str) -> str:
    row = conn.execute(
        "SELECT publisher_policy_state FROM games WHERE slug=?", (game_slug,)).fetchone()
    return row["publisher_policy_state"] if row else "UNVERIFIED"


def _persist(conn: sqlite3.Connection, cand: Candidate, game_slug: str,
             rep: ProviderReport) -> None:
    verdict = evaluate(SourceFacts(
        license_code=cand.license_code,
        license_url=cand.license_url,
        page_text=cand.page_text,
        creator=cand.creator,
        acquisition_method=cand.acquisition_method,
        music_status="UNKNOWN",
        publisher_policy_state=_publisher_state(conn, game_slug),
    ))
    gid = conn.execute("SELECT id FROM games WHERE slug=?", (game_slug,)).fetchone()["id"]
    conn.execute(
        "INSERT INTO sources(discovered_at,provider,page_url,file_url,title_hint,creator,"
        "game_id,license_code,license_url,acquisition_method,status,status_reason,checked_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(page_url) DO NOTHING",
        (utc_iso(), cand.provider, cand.page_url, cand.file_url, cand.title_hint,
         cand.creator, gid, cand.license_code, cand.license_url, cand.acquisition_method,
         verdict.status, " | ".join(verdict.reasons), utc_iso()),
    )
    row = conn.execute("SELECT id FROM sources WHERE page_url=?", (cand.page_url,)).fetchone()
    if row and cand.license_code:
        conn.execute(
            "INSERT INTO rights_evidence(source_id,kind,url,snippet,captured_at) "
            "VALUES(?,?,?,?,?)",
            (row["id"], "license_tag", cand.license_url,
             f"licence reported by {cand.provider}: {cand.license_code}", utc_iso()),
        )

    rep.candidates += 1
    if verdict.status == "USABLE":
        rep.usable += 1
    elif verdict.status == "REJECTED":
        rep.rejected += 1
    else:
        rep.pending += 1
        for r in verdict.reasons:
            key = r.split(";")[0][:90]
            rep.pending_reasons[key] = rep.pending_reasons.get(key, 0) + 1
    rep.acquisition_methods[cand.acquisition_method] = \
        rep.acquisition_methods.get(cand.acquisition_method, 0) + 1


def run(conn: sqlite3.Connection, cfg: Config, *, games: list[str] | None = None,
        providers: list[str] | None = None) -> ScanReport:
    report = ScanReport(started_at=utc_iso())
    stopped, why = db.is_stopped(conn)
    if stopped:
        report.stopped_reason = f"stop switch is on: {why}"
        report.finished_at = utc_iso()
        return report

    slugs = games or [g["slug"] for g in SEED]
    names = {g["slug"]: g["name"] for g in SEED}
    wanted = providers or list(PROVIDERS)
    unknown = [p for p in wanted if p not in PROVIDERS]
    if unknown:
        raise ValueError(f"no such provider: {', '.join(unknown)}")

    for provider in wanted:
        rep = ProviderReport(provider=provider)
        report.providers.append(rep)
        spec = PROVIDERS[provider]
        if not spec["enabled"](cfg):
            rep.blocked_reason = "disabled in configuration"
            continue

        run_id = conn.execute(
            "INSERT INTO scan_runs(started_at,provider) VALUES(?,?)",
            (utc_iso(), provider)).lastrowid

        for slug in slugs:
            for template in DEFAULT_QUERIES.get(provider, []):
                if db.budget_left(conn, provider, cfg.max_search_requests_per_day) <= 0:
                    rep.blocked_reason = (
                        f"daily ceiling of {cfg.max_search_requests_per_day} requests reached "
                        f"for {provider}; waiting until tomorrow")
                    break
                stopped, why = db.is_stopped(conn)
                if stopped:
                    rep.blocked_reason = f"stop switch turned on mid-scan: {why}"
                    break

                query = template.format(game=names[slug])
                try:
                    res: ProviderResult = spec["search"](query, cfg)
                except Exception as e:              # noqa: BLE001
                    # A provider that throws is a broken provider, not a broken
                    # scan. Record it and carry on with the others.
                    res = ProviderResult(provider=provider)
                    res.error = f"{type(e).__name__}: {e}"

                db.count_request(conn, provider, max(1, res.requests_made))
                rep.requests_made += res.requests_made
                if res.blocked:
                    rep.blocked_reason = res.error
                    break
                for cand in res.candidates:
                    _persist(conn, cand, slug, rep)
            if rep.blocked_reason:
                break

        conn.execute(
            "UPDATE scan_runs SET finished_at=?,requests_made=?,candidates=?,usable=?,"
            "pending=?,rejected=?,outcome=?,detail=? WHERE id=?",
            (utc_iso(), rep.requests_made, rep.candidates, rep.usable, rep.pending,
             rep.rejected, "blocked" if rep.blocked_reason else "ok",
             rep.blocked_reason, run_id),
        )

    report.finished_at = utc_iso()
    return report
