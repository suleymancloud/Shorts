"""PeerTube, through the SepiaSearch index.

Why this provider is worth having: PeerTube instances publish a per-video
licence as a first-class field, and - unlike YouTube - the platform serves the
original file over plain HTTP and its terms permit fetching it. So a CC-BY hit
here can become an asset without anyone's individual permission, which is
exactly the gap the YouTube provider cannot fill.

SepiaSearch is the federated index over public PeerTube instances. It needs no
key and no account.

Licence ids are PeerTube's own small integer enum, not free text, so the
mapping below is exact rather than a guess.
"""
from __future__ import annotations

from .base import Candidate, ProviderBlocked, ProviderResult, get_json, preflight

HOST = "sepiasearch.org"
API = f"https://{HOST}/api/v1/search/videos"

# PeerTube's licence enum. 4 and 5 carry NC / ND terms, so they are recorded
# faithfully and refused later by gce.rights, not filtered out here.
LICENCES = {
    1: "CC-BY-4.0",
    2: "CC-BY-SA-4.0",
    3: "CC-BY-ND-4.0",
    4: "CC-BY-NC-4.0",
    5: "CC-BY-NC-SA-4.0",
    6: "CC-BY-NC-ND-4.0",
    7: "CC0-1.0",
}


def _file_url(video: dict) -> str | None:
    """The best downloadable rendition SepiaSearch tells us about."""
    files = video.get("files") or []
    for stream in video.get("streamingPlaylists") or []:
        files = files + (stream.get("files") or [])
    best, best_h = None, -1
    for f in files:
        h = int((f.get("resolution") or {}).get("id") or 0)
        url = f.get("fileDownloadUrl") or f.get("fileUrl")
        if url and h > best_h:
            best, best_h = url, h
    return best


def search(query: str, limit: int = 20) -> ProviderResult:
    res = ProviderResult(provider="peertube")
    ok, why = preflight(HOST)
    if not ok:
        res.error = f"{HOST} {why}"
        return res
    try:
        res.requests_made += 1
        data = get_json(API, {
            "search": query,
            "count": str(min(limit, 20)),
            "sort": "-match",
            "isLive": "false",
            # Ask the index for the reusable licences only. The licence on each
            # hit is still recorded and re-checked; this just narrows the page.
            "licenceOneOf": "1,2,7",
            "nsfw": "false",
        })
    except ProviderBlocked as e:
        res.error = str(e)
        return res

    for v in data.get("data") or []:
        host = (v.get("account") or {}).get("host") or (v.get("channel") or {}).get("host")
        uuid = v.get("uuid") or v.get("shortUUID")
        page = v.get("url") or (f"https://{host}/w/{uuid}" if host and uuid else "")
        if not page:
            continue
        lic = v.get("licence")
        code = LICENCES.get(lic.get("id") if isinstance(lic, dict) else lic)
        file_url = _file_url(v)
        res.candidates.append(Candidate(
            provider="peertube",
            page_url=page,
            file_url=file_url,
            title_hint=v.get("name"),
            creator=(v.get("account") or {}).get("displayName"),
            license_code=code,
            license_url=None,
            # PeerTube serves the file itself and its terms permit the fetch.
            # With no rendition listed, there is no route, so say so.
            acquisition_method="direct_file" if file_url else "UNKNOWN",
            duration_s=float(v["duration"]) if v.get("duration") else None,
            page_text=v.get("description") or "",
            raw={"licence_raw": lic, "instance": host},
        ))
    return res
