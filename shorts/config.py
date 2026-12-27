"""Kanal profili (YAML) ve ortam değişkenlerinin okunması."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent


def env(name: str, default: str | None = None) -> str | None:
    """Boş string'i de 'yok' sayan os.environ okuyucu."""
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


@dataclass
class Channel:
    slug: str
    name: str
    language: str = "tr"
    niche: str = ""
    audience: str = ""
    tone: str = ""
    voice: str = "tr-TR-AhmetNeural"
    voice_rate: str = "+8%"
    topics: list[str] = field(default_factory=list)
    banned: list[str] = field(default_factory=list)
    cta_text: str = ""
    cta_spoken: str = ""
    cta_link: str = ""
    hashtags: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    category_id: str = "22"
    visual_sources: list[str] = field(default_factory=lambda: ["pexels", "wikimedia", "gradient"])
    location_hint: str = ""
    brand_color: str = "#FFD400"
    palette: list[str] = field(default_factory=lambda: ["#0f2027", "#203a43", "#2c5364", "#3a1c71"])
    music_volume: float = 0.10
    target_seconds: int = 40
    queue_dir: str = "content/queue"
    brand_dir: str = ""
    # Oyun klibi modu (mode: clips)
    mode: str = "story"               # story: senaryo+seslendirme, clips: oyun kaydından klip
    inbox_dir: str = "inbox"          # oyun kayıtlarının bekleyeceği klasör
    games: dict[str, Any] = field(default_factory=dict)
    clip_seconds: int = 30
    max_clips_per_source: int = 3
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def queue_path(self) -> Path:
        return (ROOT / self.queue_dir).resolve()

    @property
    def inbox_path(self) -> Path:
        p = Path(env("SHORTS_INBOX", self.inbox_dir) or self.inbox_dir)
        return p if p.is_absolute() else (ROOT / p).resolve()

    @property
    def brand_path(self) -> Path:
        return (ROOT / (self.brand_dir or f"assets/brand/{self.slug}")).resolve()


def load_channel(path: str | Path) -> Channel:
    p = Path(path)
    if not p.is_absolute():
        p = (ROOT / p).resolve()
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    known = set(Channel.__dataclass_fields__)  # type: ignore[attr-defined]
    kwargs = {k: v for k, v in data.items() if k in known and k != "extra"}
    kwargs["extra"] = {k: v for k, v in data.items() if k not in known}
    if "slug" not in kwargs:
        kwargs["slug"] = p.stem
    if "name" not in kwargs:
        kwargs["name"] = kwargs["slug"]
    return Channel(**kwargs)
