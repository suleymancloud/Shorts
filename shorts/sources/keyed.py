"""Kimlik (API anahtarı) gerektiren ya da yalnızca keşif yapılabilen sağlayıcılar.

YouTube, Dailymotion ve RUTUBE kullanım koşulları videoyu platform dışına indirmeye izin vermez;
bu adaptörler yalnızca keşif yapar, adaylar `download_allowed=False` ile beklemede kalır.
"""

from __future__ import annotations

from ..config import env
from .base import Candidate, ProviderError, get_json


class YouTube:
    name = "youtube"
    needs = "YOUTUBE_API_KEY"

    def search(self, query: str, limit: int = 30) -> list[Candidate]:
        key = env("YOUTUBE_API_KEY")
        if not key:
            raise ProviderError("YOUTUBE_API_KEY tanımlı değil", "missing_credentials")
        data = get_json("https://www.googleapis.com/youtube/v3/search", params={
            "part": "snippet", "type": "video", "videoLicense": "creativeCommon", "q": query,
            "maxResults": min(limit, 50), "key": key, "videoDuration": "medium"})
        out = []
        for it in data.get("items", []):
            sn = it.get("snippet") or {}
            vid = (it.get("id") or {}).get("videoId", "")
            out.append(Candidate(
                provider=self.name, id=vid, title=sn.get("title", ""), page_url=f"https://www.youtube.com/watch?v={vid}",
                author=sn.get("channelTitle", ""), author_url=f"https://www.youtube.com/channel/{sn.get('channelId', '')}",
                licence="CC BY (YouTube creativeCommon)", description=sn.get("description", ""),
                download_allowed=False, extra={"note": "YouTube koşulları platform dışı indirmeye izin vermez"}))
        return out

    def resolve(self, c: Candidate) -> Candidate:
        return c


class Vimeo:
    name = "vimeo"
    needs = "VIMEO_TOKEN"

    def search(self, query: str, limit: int = 30) -> list[Candidate]:
        tok = env("VIMEO_TOKEN")
        if not tok:
            raise ProviderError("VIMEO_TOKEN tanımlı değil", "missing_credentials")
        out = []
        for flt in ("CC-BY", "CC-BY-SA", "CC0"):
            data = get_json("https://api.vimeo.com/videos", headers={"Authorization": f"bearer {tok}"},
                            params={"query": query, "filter": flt, "per_page": min(limit, 50),
                                    "fields": "uri,name,link,duration,license,user.name,user.link,description,download"})
            for v in data.get("data", []):
                dl = v.get("download") or []
                best = min((d for d in dl if int(d.get("height") or 0) >= 720), key=lambda d: d.get("size", 0), default=None)
                out.append(Candidate(
                    provider=self.name, id=str(v.get("uri", "")).rsplit("/", 1)[-1], title=v.get("name", ""),
                    page_url=v.get("link", ""), author=(v.get("user") or {}).get("name", ""),
                    author_url=(v.get("user") or {}).get("link", ""), licence=v.get("license") or flt,
                    duration=float(v.get("duration") or 0), description=(v.get("description") or "")[:500],
                    download_allowed=bool(dl), download_url=(best or {}).get("link", ""),
                    download_size=int((best or {}).get("size") or 0)))
        return out

    def resolve(self, c: Candidate) -> Candidate:
        return c


class Dailymotion:
    name = "dailymotion"
    needs = ""

    def search(self, query: str, limit: int = 30) -> list[Candidate]:
        data = get_json("https://api.dailymotion.com/videos", params={
            "search": query, "limit": min(limit, 100), "fields": "id,title,url,duration,owner.screenname,owner.url,tags"})
        return [Candidate(
            provider=self.name, id=v.get("id", ""), title=v.get("title", ""), page_url=v.get("url", ""),
            author=v.get("owner.screenname", ""), author_url=v.get("owner.url", ""), licence="",
            duration=float(v.get("duration") or 0), tags=list(v.get("tags") or []), download_allowed=False,
            extra={"note": "Dailymotion videoya lisans bilgisi vermez ve platform dışı indirmeye izin vermez"})
            for v in data.get("list", [])]

    def resolve(self, c: Candidate) -> Candidate:
        return c


class Rutube:
    name = "rutube"
    needs = ""

    def search(self, query: str, limit: int = 30) -> list[Candidate]:
        data = get_json("https://rutube.ru/api/search/video/", params={"query": query, "format": "json"})
        out = []
        for v in (data.get("results") or [])[:limit]:
            au = v.get("author") or {}
            out.append(Candidate(
                provider=self.name, id=str(v.get("id", "")), title=v.get("title", ""), page_url=v.get("video_url", ""),
                author=au.get("name", ""), author_url=au.get("site_url", ""), licence="",
                duration=float(v.get("duration") or 0), description=(v.get("description") or "")[:500],
                download_allowed=False,
                extra={"note": "RUTUBE videoya lisans bilgisi vermez; platform dışı indirme izni belgelenmemiş"}))
        return out

    def resolve(self, c: Candidate) -> Candidate:
        return c
