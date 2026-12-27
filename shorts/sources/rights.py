"""Yeniden kullanım hakkı kararı.

Uygun = ticari kullanım VE türev (kesme, dikey kırpma) serbest: CC0 / kamu malı, CC BY, CC BY-SA.
Ret  = NC (ticari değil) ya da ND (türev yok) içeren lisanslar.
Beklet = lisans yok, belirsiz ya da platformun standart lisansı (izin belgelenmemiş).
Platform indirmeye izin vermiyorsa lisans uygun olsa da aday beklemede kalır.
"""

from __future__ import annotations

import re

OK, HOLD, REJECT = "uygun", "beklet", "ret"


def classify_licence(text: str) -> tuple[str, str]:
    """Lisans adı/adresinden (karar, normal ad)."""
    t = (text or "").lower().strip()
    if not t:
        return HOLD, "lisans belirtilmemiş"
    t = t.replace("_", "-").replace("–", "-")
    tokens = re.sub(r"[^a-z0-9.\-/ ]+", " ", t)
    if re.search(r"\bnon[- ]?commercial\b|\bnc\b|-nc\b|/by-nc|\bby-nc", tokens):
        return REJECT, "ticari kullanım yasak (NC)"
    if re.search(r"no[- ]?deriv|\bnd\b|-nd\b|/by-nd|\bby-nd", tokens):
        return REJECT, "değiştirme yasak (ND)"
    if re.search(r"\bcc0\b|publicdomain|public domain|kamu mal|\bpdm\b|zero/1\.0", tokens):
        return OK, "CC0 / kamu malı"
    if re.search(r"by-sa|attribution[ -]*share[ -]?alike", tokens):
        return OK, "CC BY-SA"
    if t == "by":  # Vimeo API'nin CC BY için verdiği kısa kod
        return OK, "CC BY"
    if re.search(r"\bcc[ -]?by\b|licenses/by/|\battribution\b|creativecommon", tokens):
        return OK, "CC BY"
    return HOLD, f"tanınmayan lisans: {text[:60]}"


_REUPLOAD = re.compile(
    r"\bre-?upload(ed)?\b|\bmirror of\b|channel (got |was )?(taken down|terminated|deleted)|copyright (claim|strike)",
    re.I)


def provenance_hold(title: str, description: str = "") -> str | None:
    """Başkasının videosunu yeniden yükleyen kişi ona lisans veremez: yeniden yükleme işaretleri varsa beklet."""
    if _REUPLOAD.search(f"{title or ''} {description or ''}"):
        return "başkasının videosunun yeniden yüklemesi; lisans gerçek sahibinden değil"
    return None


def decide(licence: str, download_allowed: bool | None, has_file: bool) -> tuple[str, str]:
    verdict, name = classify_licence(licence)
    if verdict != OK:
        return verdict, name
    if download_allowed is False:
        return HOLD, f"{name}, ama platform indirmeye izin vermiyor"
    if not has_file:
        return HOLD, f"{name}, ama platform indirilebilir dosya sunmuyor"
    return OK, name
