"""YouTube başlık/açıklama/etiket üretimi."""

from __future__ import annotations

from dataclasses import dataclass, field

from .config import Channel
from .script import VideoScript


@dataclass
class Metadata:
    title: str
    description: str
    tags: list[str] = field(default_factory=list)
    category_id: str = "22"
    language: str = "tr"


def build(script: VideoScript, channel: Channel, credits: list[str]) -> Metadata:
    title = script.title.strip()
    if "#shorts" not in title.lower() and len(title) <= 90:
        title = f"{title} #shorts"
    game = (channel.games or {}).get(script.game) or {}
    hashtags = []
    for h in [*game.get("hashtags", []), *channel.hashtags]:
        h = h if h.startswith("#") else f"#{h}"
        if h.lower() not in {x.lower() for x in hashtags}:
            hashtags.append(h)
    hashtags = hashtags[:5]
    parts = [script.description or script.hook]
    if channel.cta_text:
        cta = channel.cta_text + (f" 👉 {channel.cta_link}" if channel.cta_link else "")
        parts.append(cta)
    if hashtags:
        parts.append(" ".join(hashtags))
    if credits:
        parts.append("Görseller:\n" + "\n".join(f"• {c}" for c in dict.fromkeys(credits)))
    if game.get("disclaimer"):
        parts.append(str(game["disclaimer"]).strip())
    description = "\n\n".join(p for p in parts if p)[:4900]
    tags: list[str] = []
    for t in [*script.tags, *game.get("tags", []), *channel.tags]:
        if t and t.lower() not in {x.lower() for x in tags}:
            tags.append(t)
    while tags and sum(len(t) + 2 for t in tags) > 480:  # YouTube 500 karakter sınırı
        tags.pop()
    return Metadata(title[:100], description, tags, str(channel.category_id), channel.language)


def build_clip(title: str, game, channel: Channel) -> Metadata:
    """Oyun klibi için başlık/açıklama/etiket (`game`: clips.Game)."""
    title = title.strip()
    if "#shorts" not in title.lower() and len(title) <= 90:
        title = f"{title} #shorts"
    hashtags = []
    for h in [*game.hashtags, *channel.hashtags]:
        h = h if h.startswith("#") else f"#{h}"
        if h.lower() not in {x.lower() for x in hashtags}:
            hashtags.append(h)
    parts = [f"{game.label} oyun anları."]
    if channel.cta_text:
        parts.append(channel.cta_text + (f" 👉 {channel.cta_link}" if channel.cta_link else ""))
    if hashtags:
        parts.append(" ".join(hashtags[:5]))
    if game.disclaimer:
        parts.append(game.disclaimer)
    description = "\n\n".join(parts)[:4900]
    tags: list[str] = []
    for t in [*game.tags, *channel.tags]:
        if t and t.lower() not in {x.lower() for x in tags}:
            tags.append(t)
    while tags and sum(len(t) + 2 for t in tags) > 480:
        tags.pop()
    return Metadata(title[:100], description, tags, str(channel.category_id), channel.language)
