"""Kaynak havuzu: bir kez indirilen, hakkı uygun kaynak videolar ve onlardan çıkarılan olaylar.

Süleyman, 13.12.2026: "Daha önce alınmış kaynakları tekrar indirme. İşlenmiş videoların kaynak kimliği ve
hash bilgisini sakla. Önce mevcut kaynak havuzunda kullanılmamış güçlü anlara bak."

Dizin yapısı:
    <kök>/index.json   kaynak kimliği, sha256, süre, kullanılan/denenen aralıklar, olaylar
    <kök>/files/       indirilmiş kaynak dosyaları (Actions'ta önbellekte, kendi sunucuda kalıcı diskte)

Bir aralık iki şekilde "kullanılmış" sayılır:
  * events: kurgusu çıkmış klipler (onaya sunulan, bekletilen ya da düşük puanla düşen)
  * tried:  analiz edilip olay çıkmayan pencereler (aynı pencere tekrar tekrar analiz edilmesin)
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .sources import Candidate

VERSION = 1


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe(key: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", key)[:90]


def _vision_down(reason: str) -> bool:
    return "görsel inceleme yapılamadı" in reason or "GEMINI_API_KEY yok" in reason


class Pool:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()  # ffmpeg başka dizinde çalışabilir: yol mutlak olmalı
        self.files = self.root / "files"
        self.index_path = self.root / "index.json"
        self.data = {"version": VERSION, "sources": {}}
        if self.index_path.exists():
            self.data = json.loads(self.index_path.read_text(encoding="utf-8"))
            self.data.setdefault("sources", {})
        for e in self.sources.values():
            # görsel inceleme yapılamadığı için denenmiş sayılan pencereler geri açılır (15.12 kota hatası)
            reasons = e.get("tried_reasons") or []
            if reasons and len(reasons) == len(e.get("tried") or []):
                keep = [i for i, r in enumerate(reasons) if not _vision_down(r)]
                if len(keep) < len(reasons):
                    e["tried"] = [e["tried"][i] for i in keep]
                    e["tried_reasons"] = [reasons[i] for i in keep]
                    if e.get("exhausted_why") == "kullanılmamış aday an kalmadı":
                        e["exhausted"] = False
                        e.pop("exhausted_why", None)
            why = str(e.get("exhausted_why", ""))
            # geçici hatalar kaynağı kalıcı olarak kapatmaz (13.12 ilk çalışmadaki göreli yol hatası, HTTP 429)
            if e.get("exhausted") and (why == "video işlenemedi" and not e.get("errors") or "429" in why):
                e["exhausted"] = False
                e.pop("exhausted_why", None)

    # ------------------------------------------------------------ kayıt
    @property
    def sources(self) -> dict:
        return self.data["sources"]

    def save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.index_path)

    def add(self, c: Candidate) -> dict:
        """Kaynağı havuza tanıtır (indirmeden). Zaten varsa adayı günceller, geçmişi korur."""
        e = self.sources.get(c.key)
        if e is None:
            e = self.sources[c.key] = {"key": c.key, "added_at": _now(), "file": None, "sha256": None,
                                       "bytes": None, "duration": c.duration, "events": [], "tried": [],
                                       "external_used": [], "exhausted": False, "downloads": 0}
        e["candidate"] = c.to_dict()
        e["game"] = c.game
        return e

    def candidate(self, key: str) -> Candidate:
        return Candidate(**self.sources[key]["candidate"])

    # ------------------------------------------------------------ dosya
    def local_file(self, key: str) -> Path | None:
        e = self.sources.get(key) or {}
        if not e.get("file"):
            return None
        p = self.files / e["file"]
        if p.exists() and (e.get("bytes") is None or p.stat().st_size == e["bytes"]):
            return p
        return None

    def fetch(self, c: Candidate, download: Callable[[Candidate, Path], Path]) -> tuple[Path, dict]:
        """Dosya havuzda varsa onu döndürür, yoksa bir kez indirir. İkinci döndürülen: ölçüm bilgisi."""
        e = self.add(c)
        p = self.local_file(c.key)
        if p is not None:
            return p, {"reused": True, "seconds": 0.0, "sha256": e["sha256"]}
        self.files.mkdir(parents=True, exist_ok=True)
        ext = Path((c.download_url or "").split("?")[0]).suffix or ".mp4"
        dest = self.files / (_safe(c.key) + ext)
        t = time.monotonic()
        download(c, dest)
        secs = time.monotonic() - t
        digest = sha256_file(dest)
        # aynı dosya başka bir kimlikle zaten varsa ikinci kopyayı tutma
        for k, other in self.sources.items():
            if k != c.key and other.get("sha256") == digest and self.local_file(k):
                dest.unlink(missing_ok=True)
                e["duplicate_of"] = k
                e["exhausted"] = True
                e["sha256"] = digest
                self.save()
                return self.local_file(k), {"reused": True, "seconds": secs, "sha256": digest, "duplicate_of": k}
        before = e.get("sha256")
        e.update({"file": dest.name, "sha256": digest, "bytes": dest.stat().st_size, "downloaded_at": _now(),
                  "downloads": int(e.get("downloads") or 0) + 1})
        if before and before != digest:
            e["note"] = "kaynak dosya değişmiş (sha256 farklı)"
        self.save()
        return dest, {"reused": False, "seconds": secs, "sha256": digest, "redownload": bool(before)}

    # ------------------------------------------------------------ aralıklar
    def used(self, key: str) -> list[tuple[float, float]]:
        """Tekrar kullanılmayacak aralıklar: çıkan klipler ve dışarıdan bildirilenler (yayınlanan/onay bekleyen)."""
        e = self.sources.get(key) or {}
        out = [tuple(x["range"]) for x in e.get("events", []) if x.get("range")]
        out += [tuple(r) for r in e.get("external_used", [])]
        return out

    def tried(self, key: str) -> list[tuple[float, float]]:
        return [tuple(r) for r in (self.sources.get(key) or {}).get("tried", [])]

    def mark_external(self, key: str, rng, why: str = "") -> None:
        e = self.sources.setdefault(key, {"key": key, "added_at": _now(), "file": None, "sha256": None,
                                          "bytes": None, "duration": None, "events": [], "tried": [],
                                          "external_used": [], "exhausted": False, "downloads": 0})
        r = [round(float(rng[0]), 1), round(float(rng[1]), 1)]
        if r not in e["external_used"]:
            e["external_used"].append(r)

    def record_event(self, key: str, event: dict) -> None:
        event = {"at": _now(), **event}
        self.sources[key]["events"].append(event)

    def record_tried(self, key: str, window, reason: str) -> None:
        e = self.sources[key]
        e["tried"].append([round(float(window[0]), 1), round(float(window[1]), 1)])
        e.setdefault("tried_reasons", []).append(reason[:160])

    def set_exhausted(self, key: str, why: str) -> None:
        self.sources[key]["exhausted"] = True
        self.sources[key]["exhausted_why"] = why

    def note_error(self, key: str, why: str, *, temporary: bool = False, limit: int = 2) -> None:
        """Geçici hata (HTTP 429 gibi) kaynağı kapatmaz; diğer hatalar `limit` kez olunca kapatır."""
        e = self.sources[key]
        e["last_error"] = why[:200]
        if temporary:
            return
        e["errors"] = int(e.get("errors") or 0) + 1
        if e["errors"] >= limit:
            self.set_exhausted(key, why[:120])

    def open_sources(self) -> list[str]:
        return [k for k, e in self.sources.items() if not e.get("exhausted") and e.get("candidate")]

    # ------------------------------------------------------------ özet
    def summary_md(self) -> str:
        lines = ["# Kaynak havuzu", "", "| Kaynak | Süre | sha256 | Çıkan klip | Denenen pencere | Durum |",
                 "|---|---|---|---|---|---|"]
        for k, e in sorted(self.sources.items()):
            title = (e.get("candidate") or {}).get("title", "")[:50]
            dur = f"{e['duration']:.0f} sn" if e.get("duration") else "-"
            sha = (e.get("sha256") or "-")[:12]
            ok = sum(1 for x in e.get("events", []) if x.get("approvable"))
            state = "tükendi: " + e.get("exhausted_why", "") if e.get("exhausted") else "açık"
            lines.append(f"| {title} ({k}) | {dur} | {sha} | {len(e.get('events', []))} (onaylık {ok}) | "
                         f"{len(e.get('tried', []))} | {state} |")
        return "\n".join(lines) + "\n"
