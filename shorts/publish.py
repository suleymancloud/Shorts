"""Yalnızca Süleyman'ın onayladığı, approved/ altındaki bildirime göre yükleme.

Bildirim: video dosyası, sha256, metadata, gizlilik ve onay bilgisi. Video dosyası bildirimdeki
sha256 ile birebir aynı değilse yükleme yapılmaz (onaylanan videodan başkası gitmesin)."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from . import upload
from .metadata import Metadata

log = logging.getLogger(__name__)


class NotApproved(RuntimeError):
    pass


def load(manifest: Path) -> dict:
    m = json.loads(manifest.read_text(encoding="utf-8"))
    ap = m.get("approval") or {}
    if not (ap.get("by") and ap.get("at") and ap.get("words")):
        raise NotApproved("bildirimde onay bilgisi yok")
    if m.get("privacy") not in ("private", "unlisted", "public"):
        raise NotApproved("gizlilik ayarı eksik")
    return m


def check_video(video: Path, sha256: str) -> None:
    h = hashlib.sha256(video.read_bytes()).hexdigest()
    if h != sha256:
        raise NotApproved(f"video onaylanan dosya değil (sha256 {h[:12]} != {sha256[:12]})")


def run(manifest: Path, video: Path) -> dict:
    m = load(manifest)
    check_video(video, m["sha256"])
    meta = Metadata(**m["metadata"])
    import os
    os.environ["YT_PRIVACY"] = m["privacy"]
    vid = upload.upload(video, meta)
    out = {"youtube_id": vid, "url": f"https://youtube.com/shorts/{vid}", "privacy": m["privacy"],
           "title": meta.title}
    log.info("Yayınlandı: %s", out)
    return out
