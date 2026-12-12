"""Uçtan uca üretim hattı."""

from __future__ import annotations

import json
import logging
import random
import shutil
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import metadata as md
from . import upload as yt
from .config import ROOT, Channel, env
from .render import render
from .script import VideoScript, from_dict
from .state import History
from .tts import synthesize
from .visuals import pick_visuals
from .writer import next_script

log = logging.getLogger(__name__)


def load_script_file(path: Path) -> VideoScript:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return from_dict(data, default_id=path.stem, source="file")


def produce(
    channel: Channel,
    *,
    out_dir: Path,
    history: History,
    script: VideoScript | None = None,
    do_upload: str = "auto",   # auto | yes | no
    record: bool = False,
    seed: int | None = None,
    keep_work: bool = False,
    source: str = "queue",   # queue | llm
) -> dict:
    rng = random.Random(seed)
    script = script or next_script(channel, history, prefer=source)
    log.info("Senaryo: %s (%s, %d sahne)", script.title, script.source, len(script.scenes))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    target = out_dir / f"{stamp}-{script.id}"
    target.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="shorts-"))
    try:
        speech = [
            synthesize(s.text, work / f"voice{i:02d}.wav", voice=channel.voice, rate=channel.voice_rate, lang=channel.language)
            for i, s in enumerate(script.scenes)
        ]
        log.info("Seslendirme: %s, toplam %.1f sn", speech[0].engine, sum(s.duration for s in speech))
        visuals = pick_visuals(script.scenes, channel, work, rng, game=script.game or None)
        result = render(speech, visuals, hook=script.hook, channel=channel, work=work,
                        out=target / "video.mp4", rng=rng)
        meta = md.build(script, channel, result.credits)
        report = {
            "channel": channel.slug,
            "script": script.to_dict(),
            "metadata": asdict(meta),
            "duration": round(result.duration, 2),
            "tts_engine": speech[0].engine,
            "visual_sources": [v.source for v in visuals],
            "video": str((target / "video.mp4").relative_to(ROOT) if target.is_relative_to(ROOT) else target / "video.mp4"),
            "youtube_id": None,
        }
        should_upload = do_upload == "yes" or (do_upload == "auto" and yt.configured())
        if should_upload:
            report["youtube_id"] = yt.upload(target / "video.mp4", meta)
        elif do_upload == "auto":
            log.info("YouTube anahtarları tanımlı değil; yükleme atlandı (video yalnızca üretildi).")
        if report["youtube_id"] or record:
            history.add(channel.slug, script.id, script.title, topic=script.topic,
                        youtube_id=report["youtube_id"], source=script.source,
                        **({"game": script.game} if script.game else {}))
            history.save()
        (target / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        log.info("Hazır: %s (%.1f sn)", target / "video.mp4", result.duration)
        _cleanup(out_dir, int(env("KEEP_OUTPUTS", "20") or 20))
        return report
    finally:
        if keep_work:
            log.info("Ara dosyalar: %s", work)
        else:
            shutil.rmtree(work, ignore_errors=True)


def _cleanup(out_dir: Path, keep: int) -> None:
    """Çıktı klasöründe yalnızca son `keep` videoyu tutar (VPS diskini doldurmamak için)."""
    if keep <= 0 or not out_dir.exists():
        return
    runs = sorted((p for p in out_dir.iterdir() if p.is_dir() and (p / "report.json").exists()), key=lambda p: p.name)
    for old in runs[:-keep]:
        shutil.rmtree(old, ignore_errors=True)
