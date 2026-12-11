"""RUTUBE. DISCOVERY ONLY.

RUTUBE exposes a keyless search endpoint, so it widens the net at no cost.
As with Dailymotion and YouTube, it gives no licence signal this project can
rely on and no permitted download route, so candidates arrive with
`acquisition_method=UNKNOWN` and no `file_url`. They are leads to be checked,
not files to be taken.
"""
from __future__ import annotations

from .base import Candidate, ProviderBlocked, ProviderResult, get_json, preflight

HOST = "rutube.ru"
API = f"https://{HOST}/api/search/video/"


def search(query: str, limit: int = 20) -> ProviderResult:
    res = ProviderResult(provider="rutube")
    ok, why = preflight(HOST)
    if not ok:
        res.error = f"{HOST} {why}"
        return res
    try:
        res.requests_made += 1
        data = get_json(API, {"query": query, "limit": str(min(limit, 20)),
                              "format": "json"})
    except ProviderBlocked as e:
        res.error = str(e)
        return res

    for v in data.get("results") or []:
        page = v.get("video_url") or v.get("url")
        if not page:
            continue
        author = v.get("author") or {}
        res.candidates.append(Candidate(
            provider="rutube",
            page_url=page,
            file_url=None,            # on purpose: no permitted download route
            title_hint=v.get("title"),
            creator=author.get("name") if isinstance(author, dict) else None,
            license_code=None,
            license_url=None,
            acquisition_method="UNKNOWN",
            duration_s=float(v["duration"]) if v.get("duration") else None,
            page_text=v.get("description") or "",
            raw={"video_id": v.get("id")},
        ))
    return res
