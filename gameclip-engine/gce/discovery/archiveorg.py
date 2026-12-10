"""archive.org: per-item licence metadata, direct file listing.

Only items whose own metadata states a permissive licence are kept as
uploader-side cleared. Everything else goes to review.
"""
from __future__ import annotations

from .base import Candidate, ProviderBlocked, ProviderResult, get_json, preflight

HOST = "archive.org"
SEARCH = f"https://{HOST}/advancedsearch.php"


def _code(licenseurl: str | None) -> str | None:
    if not licenseurl:
        return None
    u = licenseurl.lower()
    if "publicdomain/zero" in u or "/cc0" in u:
        return "CC0-1.0"
    if "publicdomain/mark" in u:
        return "PD"
    for frag, code in (("by-nc-nd", "CC-BY-NC-ND-4.0"), ("by-nc-sa", "CC-BY-NC-SA-4.0"),
                       ("by-nc", "CC-BY-NC-4.0"), ("by-nd", "CC-BY-ND-4.0"),
                       ("by-sa", "CC-BY-SA-4.0"), ("licenses/by", "CC-BY-4.0")):
        if frag in u:
            return code
    return None


def search(query: str, limit: int = 20) -> ProviderResult:
    res = ProviderResult(provider="archiveorg")
    ok, why = preflight(HOST)
    if not ok:
        res.error = f"{HOST} {why}"
        return res
    try:
        res.requests_made += 1
        data = get_json(SEARCH, {
            "q": f'({query}) AND mediatype:(movies)',
            "fl[]": "identifier", "rows": str(limit), "page": "1", "output": "json",
        })
    except ProviderBlocked as e:
        res.error = str(e)
        return res

    docs = ((data.get("response") or {}).get("docs") or [])
    for doc in docs:
        ident = doc.get("identifier")
        if not ident:
            continue
        try:
            res.requests_made += 1
            meta = get_json(f"https://{HOST}/metadata/{ident}")
        except ProviderBlocked as e:
            res.error = str(e)
            break
        m = meta.get("metadata") or {}
        files = [f for f in (meta.get("files") or [])
                 if str(f.get("name", "")).lower().endswith((".mp4", ".mkv", ".webm", ".mov"))]
        files.sort(key=lambda f: int(f.get("size") or 0), reverse=True)
        res.candidates.append(Candidate(
            provider="archiveorg",
            page_url=f"https://{HOST}/details/{ident}",
            # NOTE: the real byte stream is served from a per-item node host
            # (ia*.us.archive.org). That host must be reachable before download.
            file_url=(f"https://{HOST}/download/{ident}/{files[0]['name']}" if files else None),
            title_hint=m.get("title"),
            creator=m.get("uploader") or m.get("creator"),
            license_code=_code(m.get("licenseurl")),
            license_url=m.get("licenseurl"),
            acquisition_method="direct_file" if files else "UNKNOWN",
            page_text=str(m.get("description") or ""),
            raw={"identifier": ident, "file_count": len(files)},
        ))
    return res
