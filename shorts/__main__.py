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


def cmd_discover(a: argparse.Namespace) -> int:
    import json

    from .found import discover, edit_many, ready_list_md
    from .state import History

    channel = load_channel(a.channel)
    history = History()
    provs = [x.strip() for x in a.providers.split(",") if x.strip()] if a.providers else None
    rep = discover(channel, history, providers=provs, per_query=a.per_query)
    out = Path(a.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    print("\nKaynak taraması:")
    for name, p in rep["providers"].items():
        print(f"  {name:18} durum={','.join(p['status'])} sorgu={p['ok_queries']}/{p['queries']} sonuç={p['results']}"
              + (f"  not: {p['messages'][0][:140]}" if p["messages"] else ""))
    print(f"Oyunla eşleşen aday: {rep['game_matches']}  uygun={rep['counts']['uygun']} "
          f"beklet={rep['counts']['beklet']} ret={rep['counts']['ret']}")
    for c in rep["eligible"][:10]:
        print(f"  ✓ {c['provider']} {c['game']} {c['title'][:70]!r} {c['licence']} {c['page_url']}")
    if a.edit:
        used: dict = {}
        for m in sorted((ROOT / "approved").glob("*.json")):
            src = json.loads(m.read_text(encoding="utf-8")).get("source") if m.name != "published.json" else None
            if src:
                used.setdefault(src["key"], []).append(tuple(src["range"]))
        rep["edit"] = edit_many(channel, history, rep, Path(a.out), count=a.count, used=used)
        print("Düzenleme:", rep["edit"].get("status"))
        (Path(a.out) / "hazir.md").write_text(ready_list_md(rep["edit"]), encoding="utf-8")
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Rapor: {out}")
    return 0


def cmd_engine(a: argparse.Namespace) -> int:
    """Tek kaynak → çok olay → çok render → toplu onay (havuz önce, gerekirse tarama)."""
    import json

    from .engine import Engine, approval_list_md, seed_from_discovery, seed_used
    from .pool import Pool
    from .state import History

    channel = load_channel(a.channel)
    games = {g.strip() for g in (a.games or "").split(",") if g.strip()}
    if games:
        unknown = games - set(channel.games or {})
        if unknown:
            print(f"Kanalda olmayan oyun: {', '.join(sorted(unknown))}", file=sys.stderr)
            return 2
        channel.games = {k: v for k, v in channel.games.items() if k in games}
    pool = Pool(Path(a.pool))
    if a.seed and Path(a.seed).exists():
        n = seed_from_discovery(pool, json.loads(Path(a.seed).read_text(encoding="utf-8")))
        print(f"Havuza önceki taramadan {n} kaynak eklendi (yeniden tarama yok)")
    seed_used(pool, ROOT)
    pool.save()
    provs = [x.strip() for x in (a.providers or "").split(",") if x.strip()]
    eng = Engine(channel, History(), pool, Path(a.out), target=a.target, per_source=a.per_source,
                 budget_s=a.budget_min * 60, per_query=a.per_query, resolve_limit=a.resolve_limit)
    rep = eng.run(providers=provs, scan=not a.no_scan, games=games or None)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "onay-listesi.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "onay-listesi.md").write_text(approval_list_md(rep), encoding="utf-8")
    (out / "havuz.md").write_text(pool.summary_md(), encoding="utf-8")
    print(approval_list_md(rep))
    return 0


def cmd_reevaluate(a: argparse.Namespace) -> int:
    from .reevaluate import run, save

    channel = load_channel(a.channel)
    rep = run(channel, Path(a.list), Path(a.out))
    save(rep, Path(a.out))
    for r in rep["videos"]:
        n = (r.get("new") or {}).get("editorial", {}).get("score", {})
        o = (r.get("old") or {}).get("score", {})
        print(f"  {r['name']}: eski={o.get('total', '-')} yeni={n.get('total', '-')} {r.get('error', '')}")
    return 0


def cmd_yt_check(_a) -> int:
    from .upload import check_connection
    res = check_connection()
    print("YouTube bağlantısı:", "TAMAM" if res["ok"] else "HATA")
    for k, v in res.items():
        if k != "ok":
            print(f"  {k}: {v}")
    return 0 if res["ok"] else 1


def cmd_vision_check(_a) -> int:
    from .llm import vision_check

    rows = vision_check()
    if not rows:
        print("Görsel inceleme anahtarı yok (NVIDIA_API_KEY / GEMINI_API_KEY)")
        return 1
    for prov, model, res in rows:
        print(f"{prov:7} {model:55} {res}")
    return 0 if any(r[2] == "çalışıyor" for r in rows) else 1


def cmd_publish(a) -> int:
    from . import publish
    out = publish.run(Path(a.manifest), Path(a.video))
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False))
    return 0


def cmd_measure(a) -> int:
    import os
    from datetime import datetime, timezone

    from . import performance
    published = json.loads(Path(a.published).read_text(encoding="utf-8"))
    store_p = Path(a.store)
    store = json.loads(store_p.read_text(encoding="utf-8")) if store_p.exists() else {}
    now = datetime.now(timezone.utc)
    key = os.environ.get("YOUTUBE_API_KEY", "")
    stats = performance.fetch_stats([p["youtube_id"] for p in published], key) if key else {}
    if not key:
        print("YOUTUBE_API_KEY tanımlı değil: izlenme/beğeni/yorum alınamadı, kontrol noktaları sonraki ölçüme kaldı",
              file=sys.stderr)
    new = performance.measure(published, store, now, stats)
    store_p.parent.mkdir(parents=True, exist_ok=True)
    store_p.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    store_p.with_suffix(".md").write_text(performance.report_md(store), encoding="utf-8")
    print(json.dumps({"new": new}, ensure_ascii=False))
    return 0


def cmd_procedural(a) -> int:
    import json as _json
    from .procedural import produce
    out = Path(a.out)
    if a.hd:
        rep = produce.hd(a.hd, out)
        print(_json.dumps({k: rep[k] for k in ("id", "resolution", "sha256", "qc_pass")}, ensure_ascii=False))
        return 0 if rep["qc_pass"] else 1
    formats = a.formats.split(",") if a.formats else None
    reps = produce.batch(a.count, out, formats=formats, seed=a.seed)
    (out / "onay-listesi.md").write_text(produce.approval_md(reps), encoding="utf-8")
    (out / "onay-listesi.json").write_text(_json.dumps(reps, ensure_ascii=False, indent=2), encoding="utf-8")
    ok = [r for r in reps if r["qc_pass"]]
    print(f"{len(ok)} video kalite kontrolünden geçti, {len(reps) - len(ok)} atıldı")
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
    ev = sub.add_parser("reevaluate", help="İlk dört videoyu yeni kurgu sistemiyle değerlendir (yükleme yok)")
    ev.add_argument("--channel", default="channels/bulunan.yaml")
    ev.add_argument("--list", default="channels/ilk-dort.yaml")
    ev.add_argument("--out", default=str(ROOT / "output"))
    ev.set_defaults(fn=cmd_reevaluate)
    d = sub.add_parser("discover", help="İnternette yeniden kullanım hakkı uygun oyun videosu ara (ve ilkini düzenle)")
    d.add_argument("--channel", default="channels/bulunan.yaml")
    d.add_argument("--providers", help="virgülle: peertube,wikimedia_commons,internet_archive,vimeo,youtube,dailymotion,rutube")
    d.add_argument("--per-query", type=int, default=30)
    d.add_argument("--report", default=str(ROOT / "output" / "discovery.json"))
    d.add_argument("--edit", action="store_true", help="İlk uygun videoyu indirip dikey Shorts yap (yüklemez)")
    d.add_argument("--out", default=str(ROOT / "output"))
    d.add_argument("--count", type=int, default=3, help="En fazla kaç video düzenlensin")
    d.set_defaults(fn=cmd_discover)
    en = sub.add_parser("engine", help="Tek kaynaktan çok olay: havuz önce, gerekirse tarama; toplu onay listesi")
    en.add_argument("--channel", default="channels/bulunan.yaml")
    en.add_argument("--pool", default=str(ROOT / "pool"))
    en.add_argument("--seed", help="Önceki tarama raporu (discovery.json): kaynakları yeniden taramadan havuza ekler")
    en.add_argument("--providers", default="internet_archive,peertube,wikimedia_commons,vimeo,youtube,dailymotion")
    en.add_argument("--no-scan", action="store_true", help="Yalnızca havuzdaki kaynaklar")
    en.add_argument("--target", type=int, default=8, help="Onaya sunulacak Shorts hedefi")
    en.add_argument("--per-source", type=int, default=12, help="Bir kaynaktan en fazla kaç onaylık Shorts")
    en.add_argument("--budget-min", type=float, default=40, help="Toplam süre sınırı (dakika)")
    en.add_argument("--per-query", type=int, default=30, help="Sağlayıcı başına sorgu sonucu")
    en.add_argument("--resolve-limit", type=int, default=12, help="Sağlayıcı başına ayrıntısına bakılacak aday")
    en.add_argument("--games", default="", help="Yalnızca bu oyunlar (virgülle, kanal anahtarları), örn. roblox")
    en.add_argument("--out", default=str(ROOT / "output"))
    en.set_defaults(fn=cmd_engine)
    pb = sub.add_parser("publish", help="Onaylanmış bildirime göre tek videoyu yükle")
    pb.add_argument("--manifest", required=True)
    pb.add_argument("--video", required=True)
    pb.add_argument("--out", default="output/yayin.json")
    pb.set_defaults(fn=cmd_publish)
    ms = sub.add_parser("measure", help="Yayınlanan videoların 24 sa / 72 sa / 7 gün ölçümü")
    ms.add_argument("--published", default="approved/published.json")
    ms.add_argument("--store", default="output/olcum/olcumler.json")
    ms.set_defaults(fn=cmd_measure)
    pr = sub.add_parser("procedural", help="Özgün fizik simülasyonu videoları (Procedural / Satisfying)")
    pr.add_argument("--count", type=int, default=4)
    pr.add_argument("--formats", default="", help="multiply,race,fit,escape (boş = hepsi sırayla)")
    pr.add_argument("--seed", type=int, default=None)
    pr.add_argument("--hd", default="", help="Kayıttaki bir videoyu 1080x1920 yeniden üret")
    pr.add_argument("--out", default="out/procedural")
    pr.set_defaults(fn=cmd_procedural)
    vc = sub.add_parser("vision-check", help="Görsel inceleme modellerini küçük bir test görseliyle dene")
    vc.set_defaults(fn=cmd_vision_check)
    y = sub.add_parser("yt-check", help="YouTube anahtarlarını yükleme yapmadan dene")
    y.set_defaults(fn=cmd_yt_check)
    a = p.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if a.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
