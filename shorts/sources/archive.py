"""Internet Archive: öğe başına `licenseurl` alanı; dosyalar doğrudan indirilebilir."""

from __future__ import annotations

from urllib.parse import quote

from .base import Candidate, get_json

SEARCH = "https://archive.org/advancedsearch.php"


class InternetArchive:
    name = "internet_archive"
    needs = ""

    def search(self, query: str, limit: int = 30) -> list[Candidate]:
        params = [("q", f"({query}) AND mediatype:movies AND licenseurl:*"), ("rows", min(limit, 100)),
                  ("page", 1), ("output", "json"), ("sort[]", "downloads desc")]
        params += [("fl[]", f) for f in ("identifier", "title", "creator", "licenseurl", "description", "subject")]
        data = get_json(SEARCH, params=params)
        out = []
        for d in (data.get("response") or {}).get("docs", []):
            ident = d.get("identifier", "")
            creator = d.get("creator") or ""
            subj = d.get("subject") or []
            out.append(Candidate(
                provider=self.name, id=ident, title=str(d.get("title", "")),
                page_url=f"https://archive.org/details/{ident}",
                author=", ".join(creator) if isinstance(creator, list) else str(creator),
                licence=d.get("licenseurl", ""), licence_url=d.get("licenseurl", ""),
                description=str(d.get("description", ""))[:500],
                tags=subj if isinstance(subj, list) else [str(subj)], download_allowed=True,
            ))
        return out

    def resolve(self, c: Candidate) -> Candidate:
        meta = get_json(f"https://archive.org/metadata/{c.id}")
        files = [f for f in meta.get("files", []) if str(f.get("name", "")).lower().endswith((".mp4", ".webm", ".mkv"))]
        files.sort(key=lambda f: (str(f.get("source")) != "derivative", int(f.get("size") or 0)))
        if files:
            f = files[0]
            c.download_url = f"https://archive.org/download/{quote(c.id)}/{quote(f['name'])}"
            c.download_size = int(f.get("size") or 0)
            c.duration = float(f.get("length") or 0) if str(f.get("length", "")).replace(".", "").isdigit() else 0.0
        md = meta.get("metadata") or {}
        if not c.title:
            c.title = str(md.get("title") or c.id)
        if not c.author and md.get("creator"):
            c.author = str(md["creator"] if not isinstance(md["creator"], list) else md["creator"][0])
        lic = md.get("licenseurl")
        if lic:
            c.licence = c.licence_url = lic
        return c
