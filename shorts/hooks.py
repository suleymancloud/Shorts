"""Dikkat çekici başlık ve açıklama satırı.

Görsel model, karelerde görünenlere dayanarak merak uyandıran bir Türkçe başlık önerir. Burada o
öneri temizlenir: seri/bölüm etiketleri ("Part 1", "Bölüm 2") silinir, karelerde ya da kaynak başlıkta
geçmeyen sayılar ve "1v5" gibi iddialar kabul edilmez, oyun adı başlıkta yoksa başa eklenir. Öneri
kullanılamazsa kaynak başlığa dönülür. Olay uydurulmaz.
"""

from __future__ import annotations

import re

PART_RE = re.compile(r"\s*[\(\[\-|:]*\s*((part|pt\.?|bölüm|bolum|episode|ep\.?)\s*#?\d+|#\d+\b)\s*[\)\]]*", re.I)
CLAIM_RE = re.compile(r"\b\d+\s*v\s*\d+\b|\b\d+\b", re.I)


def strip_parts(text: str) -> str:
    return re.sub(r"\s{2,}", " ", PART_RE.sub(" ", text)).strip(" -|:")


def _evidence(check: dict, src_title: str) -> str:
    bits = [src_title, check.get("visible_summary", ""), check.get("mode_seen", ""),
            " ".join(check.get("characters_seen") or []), " ".join(check.get("notable_moments") or [])]
    return " ".join(str(b) for b in bits).lower()


def hook_title(check: dict | None, label: str, src_title: str, max_len: int = 70) -> str | None:
    """Kullanılabilir bir dikkat çekici başlık ya da None."""
    if not check:
        return None
    t = str(check.get("hook_title_tr") or "").strip().strip('"')
    t = strip_parts(re.sub(r"#\w+", "", t)).strip()
    if len(t) < 8:
        return None
    ev = _evidence(check, src_title)
    for claim in CLAIM_RE.findall(t):
        if claim.lower().replace(" ", "") not in ev.replace(" ", ""):
            return None  # kanıtı olmayan sayı/iddia
    if label.lower() not in t.lower():
        t = f"{label}: {t}"
    return t[:max_len].rstrip(" |-:")


def hook_line(check: dict | None, src_title: str) -> str | None:
    if not check:
        return None
    t = strip_parts(str(check.get("hook_line_tr") or "").strip().strip('"'))
    if len(t) < 8:
        return None
    ev = _evidence(check, src_title)
    if any(c.lower().replace(" ", "") not in ev.replace(" ", "") for c in CLAIM_RE.findall(t)):
        return None
    return t[:140]


def with_part(title: str, part: int, max_len: int = 88) -> str:
    """Seri etiketi: yarım biten video "Part 1", devamı "Part 2" (Süleyman, 12.12.2026)."""
    tag = f" | Part {part}"
    return strip_parts(title)[: max_len - len(tag)].rstrip(" |-:") + tag
