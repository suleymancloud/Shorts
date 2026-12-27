"""YouTube Data API v3 ile yükleme (OAuth yenileme anahtarı ile, tarayıcısız)."""

from __future__ import annotations

import logging
from pathlib import Path

from .config import env
from .metadata import Metadata

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
TOKEN_URI = "https://oauth2.googleapis.com/token"
REQUIRED = ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")


class UploadNotConfigured(RuntimeError):
    pass


def configured() -> bool:
    return all(env(k) for k in REQUIRED)


def _service():
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    missing = [k for k in REQUIRED if not env(k)]
    if missing:
        raise UploadNotConfigured("Eksik gizli anahtar(lar): " + ", ".join(missing))
    creds = Credentials(
        None,
        refresh_token=env("YT_REFRESH_TOKEN"),
        token_uri=TOKEN_URI,
        client_id=env("YT_CLIENT_ID"),
        client_secret=env("YT_CLIENT_SECRET"),
        scopes=SCOPES,
    )
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload(video: Path, meta: Metadata) -> str:
    from googleapiclient.http import MediaFileUpload

    privacy = env("YT_PRIVACY", "private")
    if privacy not in ("private", "unlisted", "public"):
        raise ValueError("YT_PRIVACY private, unlisted ya da public olmalı")
    body = {
        "snippet": {
            "title": meta.title,
            "description": meta.description,
            "tags": meta.tags,
            "categoryId": meta.category_id,
            "defaultLanguage": meta.language,
            "defaultAudioLanguage": meta.language,
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }
    if env("YT_SYNTHETIC_MEDIA", "false") == "true":
        body["status"]["containsSyntheticMedia"] = True
    media = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = _service().videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            log.info("Yükleniyor: %%%d", int(status.progress() * 100))
    vid = response["id"]
    log.info("Yüklendi: https://youtube.com/shorts/%s (%s)", vid, privacy)
    return vid


def check_connection() -> dict:
    """Yükleme yapmadan bağlantıyı dener: yenileme anahtarıyla erişim anahtarı alır ve verilen
    izinleri döndürür. Hiçbir anahtar değeri yazdırılmaz."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    missing = [k for k in REQUIRED if not env(k)]
    if missing:
        return {"ok": False, "reason": "Eksik gizli anahtar(lar): " + ", ".join(missing)}
    creds = Credentials(None, refresh_token=env("YT_REFRESH_TOKEN"), token_uri=TOKEN_URI,
                        client_id=env("YT_CLIENT_ID"), client_secret=env("YT_CLIENT_SECRET"))
    try:
        creds.refresh(Request())
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        for k in REQUIRED:  # güvenlik: hata metninde değer geçerse sil
            if env(k):
                msg = msg.replace(env(k), "***")
        return {"ok": False, "reason": msg[:300]}
    granted = sorted(getattr(creds, "granted_scopes", None) or [])
    return {"ok": True, "upload_scope": SCOPES[0] in granted if granted else None, "scopes": granted}
