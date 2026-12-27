"""Ortak veri yapıları ve HTTP yardımcıları."""

from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass, field
from typing import Any

import requests

log = logging.getLogger(__name__)

UA = "ShortsDiscovery/0.1 (open-licence video finder; python-requests)"


class ProviderError(RuntimeError):
    """Sağlayıcıya erişilemedi (ağ, HTTP hatası, eksik kimlik)."""

    def __init__(self, msg: str, kind: str = "error"):
        super().__init__(msg)
        self.kind = kind  # error | missing_credentials | blocked | not_found


@dataclass
class Candidate:
    provider: str
    id: str
    title: str
    page_url: str
    author: str = ""
    author_url: str = ""
    licence: str = ""            # platformun verdiği ham lisans adı / adresi
    licence_url: str = ""
    duration: float = 0.0
    description: str = ""
    tags: list[str] = field(default_factory=list)
    download_url: str = ""       # yalnızca platform indirmeye izin veriyorsa dolar
    download_size: int = 0
    download_allowed: bool | None = None  # None: platform bir şey söylemedi
    game: str = ""
    verdict: str = ""            # uygun | beklet | ret
    reason: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.id}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProviderReport:
    provider: str
    query: str
    status: str = "ok"           # ok | error | missing_credentials | blocked
    http_status: int | None = None
    message: str = ""
    found: int = 0
    candidates: list[Candidate] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["candidates"] = [c.to_dict() for c in self.candidates]
        return d


def retry_after(value: str | None, attempt: int, cap: float = 60.0) -> float:
    """429 sonrası bekleme: sitenin Retry-After değeri (saniye), yoksa artan bekleme; en fazla `cap`."""
    try:
        secs = float(value) if value is not None else 15.0 * (attempt + 1)
    except ValueError:
        secs = 15.0 * (attempt + 1)
    return max(1.0, min(cap, secs))


def get_json(url: str, *, params: Any = None, headers: dict | None = None, timeout: int = 30,
             retries: int = 2) -> Any:
    """GET + JSON. Platform korumalarını aşmaya çalışmaz: 401/403/429 olduğu gibi raporlanır."""
    h = {"User-Agent": UA, "Accept": "application/json", **(headers or {})}
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            r = requests.get(url, params=params, headers=h, timeout=timeout)
        except requests.RequestException as exc:
            last = exc
            time.sleep(1.5 * (attempt + 1))
            continue
        if r.status_code in (401, 403):
            raise ProviderError(f"HTTP {r.status_code}: erişim reddedildi ({r.text[:160]!r})", "blocked")
        if r.status_code == 429:
            # Sitenin istediği kadar bekleyip (en fazla 60 sn) yeniden sorar; sınır aşılmaz, korumalar atlatılmaz.
            if attempt < retries:
                time.sleep(retry_after(r.headers.get("Retry-After"), attempt))
                last = ProviderError("HTTP 429")
                continue
            raise ProviderError("HTTP 429: istek sınırı; bu turda bekletildi", "blocked")
        if r.status_code == 404:
            raise ProviderError(f"HTTP 404: {r.url}", "not_found")
        if r.status_code >= 500:
            last = ProviderError(f"HTTP {r.status_code}")
            time.sleep(1.5 * (attempt + 1))
            continue
        if r.status_code >= 400:
            raise ProviderError(f"HTTP {r.status_code}: {r.text[:200]!r}")
        try:
            return r.json()
        except ValueError as exc:
            raise ProviderError(f"JSON değil: {r.text[:120]!r}") from exc
    raise ProviderError(f"ulaşılamadı: {last}")
