"""PeerTube: SepiaSearch (tüm PeerTube sunucularının ortak arama dizini) + videonun kendi sunucusu.

Lisans PeerTube'da videoya bağlı bir alandır (1 BY, 2 BY-SA, 3 BY-ND, 4 BY-NC, 5 BY-NC-SA,
6 BY-NC-ND, 7 kamu malı). Dosya yalnızca sunucu `downloadEnabled` diyorsa indirilir.
"""

from __future__ import annotations

from urllib.parse import urlparse

from .base import Candidate, ProviderError, get_json

INDEX = "https://sepiasearch.org/api/v1/search/videos"
OPEN_LICENCES = [1, 2, 7]


class PeerTube:
    name = "peertube"
    needs = ""

    def search(self, query: str, limit: int = 30) -> list[Candidate]:
        params = [("search", query), ("count", min(limit, 100)), ("start", 0), ("nsfw", "false"),
                  ("sort", "-match"), ("isLive", "false")] + [("licenceOneOf", i) for i in OPEN_LICENCES]
        data = get_json(INDEX, params=params)
        out = []
        for v in data.get("data", []):
            lic = (v.get("licence") or {}).get("label") or ""
            acc = v.get("account") or {}
            out.append(Candidate(
                provider=self.name, id=str(v.get("uuid")), title=v.get("name", ""), page_url=v.get("url", ""),
                author=acc.get("displayName") or acc.get("name", ""), author_url=acc.get("url", ""),
                licence=lic, duration=float(v.get("duration") or 0), description=(v.get("description") or "")[:500],
                tags=list(v.get("tags") or []), extra={"licence_id": (v.get("licence") or {}).get("id")},
            ))
        return out

    def resolve(self, c: Candidate) -> Candidate:
        host = urlparse(c.page_url).netloc
        if not host:
            raise ProviderError("video adresi yok")
        v = get_json(f"https://{host}/api/v1/videos/{c.id}")
        c.download_allowed = bool(v.get("downloadEnabled", True))
        c.title = c.title or v.get("name", "")
        c.author = c.author or ((v.get("account") or {}).get("displayName") or "")
        c.duration = c.duration or float(v.get("duration") or 0)
        lic = (v.get("licence") or {}).get("label")
        if lic:
            c.licence = lic
        files = list(v.get("files") or [])
        for pl in v.get("streamingPlaylists") or []:
            files += list(pl.get("files") or [])
        best = _pick_file(files)
        if best:
            c.download_url = best.get("fileDownloadUrl") or best.get("fileUrl") or ""
            c.download_size = int(best.get("size") or 0)
            c.extra["resolution"] = (best.get("resolution") or {}).get("id")
        c.description = (v.get("description") or c.description or "")[:1000]
        c.tags = list(v.get("tags") or c.tags)
        return c


def _pick_file(files: list[dict]) -> dict | None:
    """720p ya da üstünün en küçüğü; yoksa en yüksek çözünürlük. Sadece ses dosyaları atlanır."""
    vids = [f for f in files if int((f.get("resolution") or {}).get("id") or 0) > 0]
    if not vids:
        return None
    hi = [f for f in vids if 720 <= int(f["resolution"]["id"]) <= 1080]
    pool = hi or vids
    key = (lambda f: int(f["resolution"]["id"])) if hi else (lambda f: -int(f["resolution"]["id"]))
    return min(pool, key=key)
