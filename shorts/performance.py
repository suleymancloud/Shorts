"""Yayın sonrası öğrenme: 24 saat, 72 saat ve 7 gün sonra ölçüm (Süleyman, 13.12.2026).

Yalnızca API'nin verdiği değerler kaydedilir; verilmeyen ölçüm None olarak kalır ve nedeni yazılır,
tahmin edilmez. Her videonun denediği değişkenler (hook türü, süre aralığı, kullanılan başlık türü,
seri olup olmadığı) kaydedilir ki aynı anda az değişken değiştirilerek karşılaştırma yapılabilsin.

Kaynaklar:
- YouTube Data API v3 videos.list(part=statistics): görüntüleme, beğeni, yorum. Mevcut yükleme izni yetmez;
  youtube.readonly izni ya da bir API anahtarı gerekir.
- YouTube Analytics API reports.query: ortalama izlenme süresi, izlenme yüzdesi, paylaşım, abone kazanımı ve
  izleyici tutma eğrisi (erken bırakma). yt-analytics.readonly izniyle yeni bir yenileme anahtarı gerekir;
  bu Süleyman'ın adımıdır.
- Tekrar izleme sayısı API'de ayrı bir değer olarak yok: tutma eğrisinde %100'ü aşan noktalar dolaylı işarettir.
"""

from __future__ import annotations

from datetime import datetime, timedelta

CHECKPOINTS = {"24h": timedelta(hours=24), "72h": timedelta(hours=72), "7d": timedelta(days=7)}

METRICS = {
    "views": ("data", "statistics.viewCount"),
    "likes": ("data", "statistics.likeCount"),
    "comments": ("data", "statistics.commentCount"),
    "average_view_duration": ("analytics", "averageViewDuration"),
    "average_view_percentage": ("analytics", "averageViewPercentage"),
    "shares": ("analytics", "shares"),
    "subscribers_gained": ("analytics", "subscribersGained"),
    "early_drop_off": ("analytics", "audienceWatchRatio @ elapsedVideoTimeRatio<=0.1"),
    "rewatches": ("none", "API ayrı değer vermiyor; tutma eğrisinde 1.0'ı aşan noktalar dolaylı işaret"),
}


def due_checkpoints(published_at: datetime, now: datetime, done: set[str]) -> list[str]:
    return [k for k, d in CHECKPOINTS.items() if k not in done and now >= published_at + d]


def experiment_vars(report: dict) -> dict:
    """Bir videonun karşılaştırmada kullanılacak değişkenleri (rapordan, tahmin yok)."""
    e = report.get("editorial") or {}
    titles = e.get("titles") or {}
    used = report.get("metadata", {}).get("title", "")
    kind = next((k for k in ("curiosity", "seo", "community") if titles.get(k) and titles[k] in used), "kaynak")
    return {"game": report.get("game"), "hook_kind": ((e.get("analysis") or {}).get("hook") or {}).get("kind"),
            "length_bucket": (e.get("plan") or {}).get("bucket"), "title_type": kind,
            "series": report.get("series_part") is not None, "editorial_score": (e.get("score") or {}).get("total")}


def snapshot(available: dict[str, object | None], missing_reason: dict[str, str] | None = None) -> dict:
    """API'den gelen değerleri ölçüm listesine yerleştirir; gelmeyenler None + neden."""
    missing_reason = missing_reason or {}
    out = {}
    for k, (src, _) in METRICS.items():
        v = available.get(k)
        out[k] = {"value": v, "reason": None if v is not None else
                  missing_reason.get(k) or ("API vermiyor" if src == "none" else f"{src} izni ya da verisi yok")}
    return out
