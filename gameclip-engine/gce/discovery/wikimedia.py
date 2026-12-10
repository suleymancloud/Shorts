"""Wikimedia Commons: every file carries a machine-readable licence.

Commons is a genuinely free source, so its licence field can be trusted as the
uploader-side answer. It says nothing about the game publisher's rights, which
stay a separate check.
"""
from __future__ import annotations

from .base import Candidate, ProviderBlocked, ProviderResult, get_json, preflight

HOST = "commons.wikimedia.org"
API = f"https://{HOST}/w/api.php"

# Commons licence short names -> our codes.
LICENCE_MAP = {
    "cc0": "CC0-1.0", "cc-zero": "CC0-1.0",
    "cc-by-4.0": "CC-BY-4.0", "cc-by-3.0": "CC-BY-3.0", "cc-by-2.0": "CC-BY-2.0",
    "cc-by-sa-4.0": "CC-BY-SA-4.0", "cc-by-sa-3.0": "CC-BY-SA-3.0",
    "cc-by-nc-4.0": "CC-BY-NC-4.0", "cc-by-nd-4.0": "CC-BY-ND-4.0",
    "pd": "PD", "public domain": "PD",
}


def _code(raw: str | None) -> str | None:
    if not raw:
        return None
    key = raw.strip().lower()
    if key in LICENCE_MAP:
        return LICENCE_MAP[key]
    for k, v in LICENCE_MAP.items():
        if k in key:
            return v
    return None


def search(query: str, limit: int = 20) -> ProviderResult:
    res = ProviderResult(provider="wikimedia")
    ok, why = preflight(HOST)
    if not ok:
        res.error = f"{HOST} {why}"
        return res
    try:
        res.requests_made += 1
        data = get_json(API, {
            "action": "query", "format": "json", "formatversion": "2",
            "generator": "search", "gsrsearch": f"{query} filetype:video",
            "gsrnamespace": "6", "gsrlimit": str(limit),
            "prop": "imageinfo",
            "iiprop": "url|user|size|mime|extmetadata|mediatype",
        })
    except ProviderBlocked as e:
        res.error = str(e)
        return res

    for page in (data.get("query", {}) or {}).get("pages", []) or []:
        info = (page.get("imageinfo") or [{}])[0]
        if info.get("mediatype") not in (None, "VIDEO"):
            continue
        meta = info.get("extmetadata") or {}
        lic_raw = (meta.get("LicenseShortName") or {}).get("value") \
            or (meta.get("License") or {}).get("value")
        res.candidates.append(Candidate(
            provider="wikimedia",
            page_url=f"https://{HOST}/wiki/" + page.get("title", "").replace(" ", "_"),
            file_url=info.get("url"),
            title_hint=page.get("title"),
            creator=info.get("user"),
            license_code=_code(lic_raw),
            license_url=(meta.get("LicenseUrl") or {}).get("value"),
            # Commons serves the original file directly and permits it.
            acquisition_method="direct_file",
            page_text=(meta.get("ImageDescription") or {}).get("value", "") or "",
            raw={"license_raw": lic_raw, "mime": info.get("mime")},
        ))
    return res
