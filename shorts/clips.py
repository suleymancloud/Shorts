"""Oyun kayıtlarından klip seçimi.

Bir kaydı saniye saniye puanlar (görüntüdeki hareket + sesin yüksekliği) ve en
hareketli bölümü bulur. Uzun kayıtlardan birbirine binmeyen birden fazla klip çıkarılabilir.
"""

from __future__ import annotations

import hashlib
import logging
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import ffmpeg

log = logging.getLogger(__name__)

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}


@dataclass
class Game:
    key: str
    label: str
    keywords: list[str]
    hashtags: list[str]
    tags: list[str]
    hooks: list[str]
    titles: list[str]
    disclaimer: str = ""


@dataclass
class Source:
    path: Path
    game: str
    id: str
    duration: float = 0.0
    width: int = 0
    height: int = 0
    has_audio: bool = True


def source_id(path: Path) -> str:
    """Dosya adı + boyutundan kısa, kalıcı kimlik (dosya taşınsa da aynı kalır)."""
    size = path.stat().st_size
    return hashlib.sha1(f"{path.name}|{size}".encode()).hexdigest()[:12]


def detect_game(path: Path, games: dict[str, Game], root: Path | None = None) -> str | None:
    """Önce klasör adına, sonra dosya adına bakar: inbox/mlbb/x.mp4 ya da brawl_stars_01.mp4."""
    parts = [p.lower() for p in (path.relative_to(root).parts if root else path.parts)]
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", s)  # noqa: E731
    for text in [*parts[:-1], parts[-1]]:
        t = f" {norm(text)} "
        for key, g in games.items():
            for kw in [key, *g.keywords]:
                if f" {norm(kw).strip()} " in t:
                    return key
    return None


def find_sources(inbox: Path, games: dict[str, Game], default_game: str | None = None) -> list[Source]:
    if not inbox.exists():
        return []
    out = []
    for p in sorted(inbox.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in VIDEO_EXT or p.name.startswith("."):
            continue
        game = detect_game(p, games, inbox) or default_game
        if not game:
            log.warning("Oyun anlaşılamadı, atlandı: %s (klasör adı mlbb/brawl/roblox olmalı)", p.name)
            continue
        out.append(Source(p, game, source_id(p)))
    return out


def probe_source(src: Source) -> Source:
    info = ffmpeg.probe(src.path)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    if v is None:
        raise ffmpeg.FFmpegError(f"Videoda görüntü yok: {src.path.name}")
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(float(sd["rotation"]))
    rot = int(v.get("tags", {}).get("rotate", rot) or rot)
    if abs(rot) % 180 == 90:  # telefon kaydı döndürülmüş olabilir
        w, h = h, w
    src.width, src.height = w, h
    src.duration = float(info["format"].get("duration") or v.get("duration") or 0)
    src.has_audio = any(s["codec_type"] == "audio" for s in info["streams"])
    return src


def _parse_metadata(path: Path, key: str) -> list[tuple[float, float]]:
    rows: list[tuple[float, float]] = []
    t: float | None = None
    if not path.exists():
        return rows
    for line in path.read_text(errors="ignore").splitlines():
        m = re.search(r"pts_time:([-\d.]+)", line)
        if m:
            t = float(m.group(1))
            continue
        if t is not None and line.startswith(key + "="):
            try:
                rows.append((t, float(line.split("=", 1)[1])))
            except ValueError:
                pass
    return rows


def _per_second(rows: list[tuple[float, float]], n: int, floor: float) -> list[float]:
    """Saniye başına medyan: tek karelik sahne geçişi (kayıt sonu, uygulama değişimi) puanı şişirmez."""
    buckets: list[list[float]] = [[] for _ in range(n)]
    for t, v in rows:
        i = int(t)
        if 0 <= i < n:
            buckets[i].append(max(v, floor))
    out = []
    for b in buckets:
        if not b:
            out.append(floor)
            continue
        b.sort()
        out.append(b[len(b) // 2] if len(b) % 2 else (b[len(b) // 2 - 1] + b[len(b) // 2]) / 2)
    return out


def _normalize(xs: list[float]) -> list[float]:
    if not xs:
        return xs
    s = sorted(xs)
    lo = s[int(0.05 * (len(s) - 1))]
    hi = s[int(0.95 * (len(s) - 1))]
    if hi - lo < 1e-9:
        return [0.0] * len(xs)
    return [min(max((x - lo) / (hi - lo), 0.0), 1.0) for x in xs]


def activity(src: Source, work: Path) -> list[float]:
    """Her saniye için 0..1 arası bir 'hareket' puanı döndürür."""
    n = max(int(src.duration), 1)
    motion_file, loud_file = "motion.txt", "loud.txt"
    args = ["ffmpeg", "-hide_banner", "-nostats", "-loglevel", "error", "-i", str(src.path),
            "-filter_complex",
            f"[0:v]fps=6,scale=192:-2,scdet=threshold=100,metadata=mode=print:key=lavfi.scd.score:file={motion_file}[vo]"
            + (f";[0:a]ebur128=metadata=1,ametadata=mode=print:key=lavfi.r128.M:file={loud_file}[ao]"
               if src.has_audio else ""),
            "-map", "[vo]"] + (["-map", "[ao]"] if src.has_audio else []) + ["-f", "null", "-"]
    proc = subprocess.run(args, cwd=work, capture_output=True, text=True)
    if proc.returncode != 0:
        raise ffmpeg.FFmpegError(f"Kayıt analiz edilemedi: {proc.stderr[-800:]}")
    motion = _per_second(_parse_metadata(work / motion_file, "lavfi.scd.score"), n, 0.0)
    loud = _per_second(_parse_metadata(work / loud_file, "lavfi.r128.M"), n, -60.0) if src.has_audio else []
    m = _normalize(motion)
    if not loud:
        return m
    a = _normalize(loud)
    # Neredeyse hareketsiz saniyeler (menü, yükleme ekranı) ses yüksek olsa da düşük puan alır
    return [0.55 * mi + 0.45 * ai if motion[i] > 0.05 else 0.1 * ai for i, (mi, ai) in enumerate(zip(m, a))]


def best_window(
    scores: list[float],
    length: int,
    *,
    taken: list[tuple[float, float]] | None = None,
    skip_start: int = 3,
    skip_end: int = 2,
    gap: int = 5,
) -> int | None:
    """`length` saniyelik pencerelerden ortalama puanı en yüksek olanın başlangıcını verir.

    `taken` daha önce kullanılmış (başlangıç, bitiş) aralıklarıdır; bunlara `gap` saniyeden
    yakın pencereler atlanır. Uygun pencere yoksa None.
    """
    n = len(scores)
    taken = taken or []
    if n < length:
        return None
    lo = min(skip_start, max(n - length, 0))
    hi = max(n - length - skip_end, lo)
    prefix = [0.0]
    for s in scores:
        prefix.append(prefix[-1] + s)
    best, best_score = None, -1.0
    for st in range(lo, hi + 1):
        en = st + length
        if any(st < b + gap and en > a - gap for a, b in taken):
            continue
        score = (prefix[en] - prefix[st]) / length
        # Pencerenin son üçte biri güçlü bitsin: izleyici sona kadar kalsın
        tail = (prefix[en] - prefix[en - max(length // 3, 1)]) / max(length // 3, 1)
        score = 0.8 * score + 0.2 * tail
        if score > best_score + 1e-9:
            best, best_score = st, score
    return best


def clip_length(src_duration: float, target: int, minimum: int = 12, maximum: int = 58) -> int:
    """Kayıt kısaysa klibi ona göre kısaltır."""
    usable = int(src_duration) - 1
    return max(min(target, maximum, usable), 0) if usable >= minimum else 0
