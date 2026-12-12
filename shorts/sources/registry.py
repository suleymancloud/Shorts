from __future__ import annotations

from .archive import InternetArchive
from .commons import Commons
from .keyed import Dailymotion, Rutube, Vimeo, YouTube
from .peertube import PeerTube

# Sıra önemli: indirme izni ve lisans alanı olan kaynaklar önce denenir
PROVIDERS = {p.name: p for p in (PeerTube, Commons, InternetArchive, Vimeo, YouTube, Dailymotion, Rutube)}


def all_providers(names: list[str] | None = None):
    return [PROVIDERS[n]() for n in (names or list(PROVIDERS))]
