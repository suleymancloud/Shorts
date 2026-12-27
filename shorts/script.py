"""Video senaryosu veri modeli ve doğrulama."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any


class ScriptError(ValueError):
    pass


@dataclass
class Scene:
    text: str                      # seslendirilecek cümle(ler)
    image_query: str = ""          # yere/konuya özel arama (Wikimedia için, örn. "Odunpazarı evleri")
    stock_query: str = ""          # genel İngilizce stok video araması (Pexels için)
    keyword: str = ""              # sahne kartında büyük yazılacak 1-3 kelime (örn. "1v5")


@dataclass
class VideoScript:
    id: str
    title: str                     # YouTube başlığı (#shorts eklenir)
    hook: str                      # ekranın üstünde duran kısa kanca metni
    scenes: list[Scene]
    description: str = ""
    tags: list[str] = field(default_factory=list)
    topic: str = ""
    game: str = ""                 # oyun kanalında oyun anahtarı (mlbb, brawl, roblox)
    source: str = "queue"          # queue | llm

    @property
    def narration(self) -> str:
        return " ".join(s.text for s in self.scenes)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def slugify(text: str, limit: int = 48) -> str:
    table = str.maketrans("çğıöşüÇĞİÖŞÜâîû", "cgiosuCGIOSUaiu")
    s = text.translate(table).lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:limit].strip("-") or "video"


def from_dict(data: dict[str, Any], *, default_id: str = "", source: str = "queue") -> VideoScript:
    if not isinstance(data, dict):
        raise ScriptError("Senaryo bir sözlük olmalı")
    title = str(data.get("title", "")).strip()
    hook = str(data.get("hook", "")).strip() or title
    raw_scenes = data.get("scenes") or []
    if not title:
        raise ScriptError("title boş")
    if not isinstance(raw_scenes, list) or len(raw_scenes) < 3:
        raise ScriptError("En az 3 sahne gerekli")
    scenes: list[Scene] = []
    for i, rs in enumerate(raw_scenes):
        if isinstance(rs, str):
            rs = {"text": rs}
        text = str(rs.get("text", "")).strip()
        if not text:
            raise ScriptError(f"{i + 1}. sahnenin metni boş")
        scenes.append(
            Scene(
                text=text,
                image_query=str(rs.get("image_query", "")).strip(),
                stock_query=str(rs.get("stock_query", "")).strip(),
                keyword=str(rs.get("keyword", "")).strip()[:24],
            )
        )
    words = sum(len(s.text.split()) for s in scenes)
    if words < 40 or words > 170:
        raise ScriptError(f"Seslendirme {words} kelime; 40-170 arası olmalı")
    tags = data.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",")]
    return VideoScript(
        id=str(data.get("id") or default_id or slugify(title)),
        title=title[:95],
        hook=hook[:60],
        scenes=scenes,
        description=str(data.get("description", "")).strip(),
        tags=[str(t).strip().lstrip("#") for t in tags if str(t).strip()][:15],
        topic=str(data.get("topic", "")).strip(),
        game=str(data.get("game", "")).strip().lower(),
        source=source,
    )


_JSON_BLOCK = re.compile(r"\{.*\}", re.S)


def parse_llm_json(text: str) -> dict[str, Any]:
    """LLM cevabından JSON nesnesini çıkarır (```json bloklarını da tolere eder)."""
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        m = _JSON_BLOCK.search(cleaned)
        if not m:
            raise ScriptError("Cevapta JSON bulunamadı")
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError as exc:
            raise ScriptError(f"JSON çözülemedi: {exc}") from exc
