"""Dailymotion. DISCOVERY ONLY.

Dailymotion has a public, keyless search API, which makes it a genuinely
useful way to find gameplay footage. What it does not give is a route to the
file: Dailymotion's terms do not permit downloading, so every candidate from
here leaves `file_url` empty and `acquisition_method` UNKNOWN. Finding a video
and being allowed to take it are two different questions, and this provider
only answers the first.

That is the same position as the YouTube provider, and for the same reason.
PeerTube, Commons and the Archive are where a candidate can become a file.

The field list below is requested explicitly rather than relying on the API's
defaults. Any field the API does not return is simply absent from the dict and
read as None here - nothing is invented to fill a gap.
"""
from __future__ import annotations

from .base import Candidate, ProviderBlocked, ProviderResult, get_json, preflight

HOST = "api.dailymotion.com"
API = f"https://{HOST}/videos"

FIELDS = "id,title,description,owner.screenname,duration,url,created_time,private"


def search(query: str, limit: int = 20) -> ProviderResult:
    res = ProviderResult(provider="dailymotion")
    ok, why = preflight(HOST)
    if not ok:
        res.error = f"{HOST} {why}"
        return res
    try:
        res.requests_made += 1
        data = get_json(API, {
            "search": query,
            "limit": str(min(limit, 50)),
            "fields": FIELDS,
            "sort": "relevance",
            # Shorts come from short source clips; this keeps the page useful.
            "longer_than": "1",
            "shorter_than": "20",
        })
    except ProviderBlocked as e:
        res.error = str(e)
        return res

    for v in data.get("list") or []:
        if v.get("private"):
            continue
        vid = v.get("id")
        page = v.get("url") or (f"https://www.dailymotion.com/video/{vid}" if vid else "")
        if not page:
            continue
        res.candidates.append(Candidate(
            provider="dailymotion",
            page_url=page,
            file_url=None,            # on purpose: no permitted download route
            title_hint=v.get("title"),
            creator=v.get("owner.screenname"),
            license_code=None,        # Dailymotion reports no licence for us to trust
            license_url=None,
            acquisition_method="UNKNOWN",
            duration_s=float(v["duration"]) if v.get("duration") else None,
            page_text=v.get("description") or "",
            raw={"video_id": vid},
        ))
    return res
