"""Oyun kaydı → en iyi an → dikey Shorts → YouTube."""

from __future__ import annotations

import json
import logging
import random
import shutil
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from . import clips
from . import metadata as md
from . import upload as yt
from .clip_render import render_clip
from .config import ROOT, Channel, env
from .pipeline import _cleanup
from .state import History

log = logging.getLogger(__name__)


class NoFootage(RuntimeError):
    pass


def load_games(channel: Channel) -> dict[str, clips.Game]:
    games = {}
    for key, g in (channel.games or {}).items():
        g = g or {}
        games[key] = clips.Game(
            key=key,
            label=g.get("label", key),
            keywords=list(g.get("keywords", [])),
            hashtags=list(g.get("hashtags", [])),
            tags=list(g.get("tags", [])),
            hooks=list(g.get("hooks", [])) or ["Sonuna kadar izle"],
            titles=list(g.get("titles", [])) or ["{label} anı"],
            disclaimer=str(g.get("disclaimer", "")).strip(),
        )
    return games


def _pick_text(options: list[str], used: list[str], rng: random.Random, **fmt: str) -> str:
    fresh = [o for o in options if o.format(**fmt) not in used[-max(len(options) - 1, 0):]] or options
    return rng.choice(fresh).format(**fmt)


def plan(channel: Channel, history: History, work: Path, rng: random.Random):
    """Sıradaki klibi seçer: (kaynak, başlangıç, uzunluk) ya da NoFootage."""
    games = load_games(channel)
    sources = clips.find_sources(channel.inbox_path, games)
    if not sources:
        raise NoFootage(f"İşlenecek oyun kaydı yok: {channel.inbox_path}")
    recent = [i.get("game") for i in history.items if i.get("channel") == channel.slug][-4:][::-1]
    # Son paylaşımlarda az görünen oyunu, sonra en uzun süredir paylaşılmayanı, sonra eski kaydı öne al
    sources.sort(key=lambda s: (recent.count(s.game), -recent.index(s.game) if s.game in recent else -99,
                                s.path.stat().st_mtime))
    for src in sources:
        taken = history.segments(channel.slug, src.id)
        if len(taken) >= channel.max_clips_per_source:
            continue
        try:
            clips.probe_source(src)
        except Exception as exc:  # bozuk dosya tüm hattı durdurmasın
            log.warning("Kayıt okunamadı, atlandı: %s (%s)", src.path.name, exc)
            continue
        length = clips.clip_length(src.duration, channel.clip_seconds)
        if not length:
            log.info("Kayıt çok kısa, atlandı: %s (%.1f sn)", src.path.name, src.duration)
            continue
        sub = work / src.id
        sub.mkdir(exist_ok=True)
        scores = clips.activity(src, sub)
        start = clips.best_window(scores, length, taken=taken)
        if start is None:
            continue
        return src, games[src.game], start, length
    raise NoFootage("Tüm kayıtlardan klip çıkarıldı; yeni kayıt bekleniyor.")


def produce_clip(
    channel: Channel,
    *,
    out_dir: Path,
    history: History,
    do_upload: str = "auto",
    record: bool = False,
    seed: int | None = None,
    keep_work: bool = False,
) -> dict:
    rng = random.Random(seed)
    work = Path(tempfile.mkdtemp(prefix="clip-"))
    try:
        src, game, start, length = plan(channel, history, work, rng)
        log.info("Klip: %s, %s, %d-%d sn", game.label, src.path.name, start, start + length)
        mine = [i for i in history.items if i.get("channel") == channel.slug and i.get("game") == game.key]
        hook = _pick_text(game.hooks, [i.get("hook", "") for i in mine], rng, label=game.label)
        title = _pick_text(game.titles, [i.get("title", "") for i in mine], rng, label=game.label)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
        target = out_dir / f"{stamp}-{game.key}-{src.id}-{start}"
        target.mkdir(parents=True, exist_ok=True)
        result = render_clip(src, start, length, hook=hook, tag=game.label, channel=channel,
                             work=work, out=target / "video.mp4", rng=rng)
        meta = md.build_clip(title, game, channel)
        report = {
            "channel": channel.slug,
            "mode": "clips",
            "game": game.key,
            "source": src.path.name,
            "source_id": src.id,
            "start": start,
            "end": start + length,
            "hook": hook,
            "layout": result.layout,
            "metadata": asdict(meta),
            "duration": round(result.duration, 2),
            "video": str((target / "video.mp4").relative_to(ROOT) if target.is_relative_to(ROOT) else target / "video.mp4"),
            "youtube_id": None,
        }
        should_upload = do_upload == "yes" or (do_upload == "auto" and yt.configured())
        if should_upload:
            report["youtube_id"] = yt.upload(target / "video.mp4", meta)
        elif do_upload == "auto":
            log.info("YouTube anahtarları tanımlı değil; yükleme atlandı (video yalnızca üretildi).")
        if report["youtube_id"] or record:
            history.add(channel.slug, f"{src.id}@{start}", meta.title, game=game.key, source_id=src.id,
                        source=src.path.name, start=start, end=start + length, hook=hook,
                        youtube_id=report["youtube_id"])
            history.save()
        (target / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        log.info("Hazır: %s (%.1f sn, %s kayıt)", target / "video.mp4", result.duration, result.layout)
        _cleanup(out_dir, int(env("KEEP_OUTPUTS", "20") or 20))
        return report
    finally:
        if keep_work:
            log.info("Ara dosyalar: %s", work)
        else:
            shutil.rmtree(work, ignore_errors=True)
