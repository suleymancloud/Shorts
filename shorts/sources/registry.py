from __future__ import annotations

from .archive import InternetArchive
from .commons import Commons
from .keyed import Dailymotion, Rutube, Vimeo, YouTube
from .peertube import PeerTube

# Sıra önemli: indirme izni ve lisans alanı olan kaynaklar önce denenir
PROVIDERS = {p.name: p for p in (PeerTube, Commons, InternetArchive, Vimeo, YouTube, Dailymotion, Rutube)}


# Süleyman'ın isteği (16.12): Wikimedia Commons kaynak olarak kullanılmaz
DISABLED = {"wikimedia_commons"}


def all_providers(names: list[str] | None = None):
    return [PROVIDERS[n]() for n in (names or list(PROVIDERS)) if n not in DISABLED]
