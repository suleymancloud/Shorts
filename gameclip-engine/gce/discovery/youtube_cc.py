"""YouTube Data API v3, Creative Commons filter. DISCOVERY ONLY.

Free quota (10,000 units/day, no card). This module returns candidates and the
licence field YouTube reports. It deliberately exposes NO download path: a
YouTube candidate can only become usable if a separately verified, permitted way
to obtain the file is recorded by hand (creator-provided file, mirror the creator
published elsewhere, etc). acquisition_method is therefore always UNKNOWN here.
"""
from __future__ import annotations

from .base import Candidate, ProviderBlocked, ProviderResult, get_json, preflight

HOST = "youtube.googleapis.com"
API = f"https://{HOST}/youtube/v3/search"


def search(query: str, api_key: str, limit: int = 10) -> ProviderResult:
    res = ProviderResult(provider="youtube_cc")
    if not api_key:
        res.error = ("YOUTUBE_API_KEY is empty; create a free API key "
                     "(no card, 10k units/day) and put it in .env")
        return res
    ok, why = preflight(HOST)
    if not ok:
        res.error = f"{HOST} {why}"
        return res
    try:
        res.requests_made += 1
        data = get_json(API, {
            "part": "snippet", "type": "video", "videoLicense": "creativeCommon",
            "videoDuration": "short", "maxResults": str(min(limit, 50)),
            "q": query, "key": api_key,
        })
    except ProviderBlocked as e:
        res.error = str(e)
        return res

    for item in data.get("items", []):
        vid = (item.get("id") or {}).get("videoId")
        sn = item.get("snippet") or {}
        if not vid:
            continue
        res.candidates.append(Candidate(
            provider="youtube_cc",
            page_url=f"https://www.youtube.com/watch?v={vid}",
            file_url=None,                       # on purpose: no download path here
            title_hint=sn.get("title"),
            creator=sn.get("channelTitle"),
            license_code="CC-BY-3.0",            # what YouTube's CC option means
            license_url="https://creativecommons.org/licenses/by/3.0/",
            acquisition_method="UNKNOWN",        # must be established separately
            page_text=sn.get("description", "") or "",
            raw={"video_id": vid},
        ))
    return res
