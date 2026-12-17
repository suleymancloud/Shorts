"""Yayın geçmişi: hangi senaryo üretildi, hangisi yüklendi."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import ROOT

DEFAULT_STATE = ROOT / "state" / "history.json"


class History:
    def __init__(self, path: Path = DEFAULT_STATE):
        self.path = path
        self.items: list[dict[str, Any]] = []
        if path.exists():
            try:
                self.items = json.loads(path.read_text(encoding="utf-8")).get("items", [])
            except (json.JSONDecodeError, AttributeError):
                self.items = []

    def used_ids(self, channel: str) -> set[str]:
        return {i["id"] for i in self.items if i.get("channel") == channel}

    def segments(self, channel: str, source_id: str) -> list[tuple[float, float]]:
        """Bir oyun kaydından daha önce yayınlanmış (başlangıç, bitiş) aralıkları."""
        return [
            (float(i["start"]), float(i["end"]))
            for i in self.items
            if i.get("channel") == channel and i.get("source_id") == source_id and "start" in i
        ]

    def recent_titles(self, channel: str, n: int = 40) -> list[str]:
        return [i["title"] for i in self.items if i.get("channel") == channel][-n:]

    def add(self, channel: str, script_id: str, title: str, **extra: Any) -> None:
        self.items.append(
            {
                "channel": channel,
                "id": script_id,
                "title": title,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                **extra,
            }
        )

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"items": self.items}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
