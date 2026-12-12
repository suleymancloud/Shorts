"""Komut satırı.

  python -m shorts run --channel channels/oyun-rehber.yaml             # üret (+ anahtar varsa yükle)
  python -m shorts run --channel ... --script content/queue/x.yaml # belirli senaryo
  python -m shorts run --channel ... --upload no                   # sadece üret
  python -m shorts check --channel channels/oyun-rehber.yaml            # kuyruğu ve ayarları doğrula
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .config import ROOT, load_channel
from .llm import available_clients
from .pipeline import load_script_file, produce
from .script import ScriptError
from .state import History
from .upload import configured as yt_configured
from .writer import NoContent, next_from_queue, queue_files


def _load_dotenv() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    import os

    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def cmd_run(a: argparse.Namespace) -> int:
    channel = load_channel(a.channel)
    history = History()
    if channel.mode == "clips":
        from .clip_pipeline import NoFootage, produce_clip

        try:
            report = produce_clip(channel, out_dir=Path(a.out), history=history, do_upload=a.upload,
                                  record=a.record, seed=a.seed, keep_work=a.keep_work)
        except NoFootage as exc:
            # Boş gelen kutusu hata değildir: zamanlanmış çalışma sessizce biter
            logging.warning("%s", exc)
            return 0
        print(json.dumps({k: report[k] for k in ("video", "duration", "game", "source", "start", "end", "youtube_id")},
                         ensure_ascii=False))
        return 0
    script = load_script_file(Path(a.script)) if a.script else None
    try:
        report = produce(
            channel,
            out_dir=Path(a.out),
            history=history,
            script=script,
            do_upload=a.upload,
            record=a.record,
            seed=a.seed,
            keep_work=a.keep_work,
            source=a.source,
        )
    except NoContent as exc:
        logging.error("%s", exc)
        return 3
    print(json.dumps({k: report[k] for k in ("video", "duration", "tts_engine", "visual_sources", "youtube_id")},
                     ensure_ascii=False))
    return 0


def cmd_check(a: argparse.Namespace) -> int:
    channel = load_channel(a.channel)
    history = History()
    if channel.mode == "clips":
        from .clip_pipeline import load_games
        from .clips import find_sources

        games = load_games(channel)
        sources = find_sources(channel.inbox_path, games)
        print(f"Kanal: {channel.name} ({channel.slug}), mod=klip, oyunlar: {', '.join(g.label for g in games.values())}")
        print(f"Gelen kutusu: {channel.inbox_path}, {len(sources)} kayıt")
        for s in sources:
            used = len(history.segments(channel.slug, s.id))
            print(f"  • {games[s.game].label}: {s.path.name} ({used}/{channel.max_clips_per_source} klip çıkarıldı)")
        print(f"YouTube yükleme: {'hazır' if yt_configured() else 'anahtarlar eksik'}")
        return 0 if games else 1
    ok = True
    files = queue_files(channel)
    print(f"Kanal: {channel.name} ({channel.slug}), dil={channel.language}, ses={channel.voice}")
    print(f"Kuyruk: {len(files)} dosya, kullanılmış: {len(history.used_ids(channel.slug))}")
    from .script import from_dict
    import yaml

    for f in files:
        try:
            s = from_dict(yaml.safe_load(f.read_text(encoding='utf-8')), default_id=f.stem)
            print(f"  ✓ {f.name}: {len(s.narration.split())} kelime, {len(s.scenes)} sahne")
        except ScriptError as exc:
            ok = False
            print(f"  ✗ {f.name}: {exc}")
    nxt = next_from_queue(channel, history)
    print(f"Sıradaki kuyruk senaryosu: {nxt.id if nxt else '(yok, LLM kullanılacak)'}")
    print(f"LLM sağlayıcıları: {', '.join(c.name for c in available_clients()) or '(yok)'}")
    print(f"YouTube yükleme: {'hazır' if yt_configured() else 'anahtarlar eksik'}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    _load_dotenv()
    p = argparse.ArgumentParser(prog="shorts")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="Bir Shorts üret (ve yükle)")
    r.add_argument("--channel", default="channels/oyun-rehber.yaml")
    r.add_argument("--script", help="Belirli bir senaryo YAML dosyası")
    r.add_argument("--upload", choices=["auto", "yes", "no"], default="auto")
    r.add_argument("--record", action="store_true", help="Yüklenmese de geçmişe kaydet")
    r.add_argument("--out", default=str(ROOT / "output"))
    r.add_argument("--seed", type=int)
    r.add_argument("--source", choices=["queue", "llm"], default="queue",
                   help="queue: önce hazır senaryolar; llm: senaryoyu doğrudan LLM yazar")
    r.add_argument("--keep-work", action="store_true")
    r.set_defaults(fn=cmd_run)
    c = sub.add_parser("check", help="Ayarları ve kuyruğu doğrula")
    c.add_argument("--channel", default="channels/oyun-rehber.yaml")
    c.set_defaults(fn=cmd_check)
    a = p.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if a.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
