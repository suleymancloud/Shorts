"""Wikimedia Commons: dosyaların hepsi açık lisanslıdır, lisans her dosyanın bilgisindedir."""

from __future__ import annotations

import re

from .base import Candidate, get_json

API = "https://commons.wikimedia.org/w/api.php"


def _plain(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html or "")).strip()


class Commons:
    name = "wikimedia_commons"
    needs = ""

    def search(self, query: str, limit: int = 30) -> list[Candidate]:
        params = {
            "action": "query", "format": "json", "formatversion": 2,
            "generator": "search", "gsrnamespace": 6, "gsrlimit": min(limit, 50),
            "gsrsearch": f"{query} filetype:video",
            "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata|mediatype",
        }
        data = get_json(API, params=params)
        out = []
        for p in (data.get("query") or {}).get("pages", []):
            ii = (p.get("imageinfo") or [{}])[0]
            em = ii.get("extmetadata") or {}
            val = lambda k: _plain((em.get(k) or {}).get("value", ""))  # noqa: E731
            out.append(Candidate(
                provider=self.name, id=str(p.get("pageid")), title=p.get("title", "").removeprefix("File:"),
                page_url=ii.get("descriptionurl", ""), author=val("Artist"),
                licence=val("LicenseShortName") or val("License"), licence_url=val("LicenseUrl"),
                description=val("ImageDescription")[:500], download_url=ii.get("url", ""),
                download_size=int(ii.get("size") or 0), download_allowed=True,
                duration=float(ii.get("duration") or 0),
            ))
        return out

    def resolve(self, c: Candidate) -> Candidate:
        return c
