"""İnternette bulunan, yeniden kullanım hakkı uygun oyun videosundan otomatik Shorts.

Akış: sağlayıcıları tara → oyunu ve lisansı doğrula → indirilebilir ilk uygun videoyu edin →
en hareketli anı bul → 9:16 dikey kes (yalnızca oyunun kendi sesi; seslendirme, altyazı, müzik yok)
→ kaynağı ve lisansı belirten başlık/açıklama → onay kuyruğu. Yayın yalnızca onaydan sonra.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import requests

from . import clips, ffmpeg, hooks
from .clip_render import video_filter
from .config import ROOT, Channel, env
from .metadata import Metadata
from .render import FPS
from .sources import Candidate, ProviderError, ProviderReport, all_providers
from .sources.base import UA
from .sources.rights import HOLD, OK, REJECT, classify_licence, decide
from .state import History
from .verify import check_gameplay

log = logging.getLogger(__name__)

MAX_BYTES = int(env("FOUND_MAX_MB", "600") or 600) * 1024 * 1024
MIN_SECS, MAX_SECS = 15, 3 * 3600


def _norm(s: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", (s or "").lower()) + " "


def match_game(c: Candidate, games: dict) -> str:
    """Oyun adı başlıkta ya da etiketlerde açıkça geçiyorsa oyunu döndürür (açıklama tek başına yetmez)."""
    title, tags = _norm(c.title), _norm(" ".join(c.tags))
    for key, g in games.items():
        kws = [k for k in g.get("match", [key]) if k]
        if any(_norm(k).strip() and _norm(k) in title for k in kws):
            return key
    for key, g in games.items():
        if any(_norm(k) in tags for k in g.get("match", [key]) if k):
            return key
    return ""


def discover(channel: Channel, history: History, *, providers: list[str] | None = None,
             per_query: int = 30, resolve_limit: int = 12) -> dict:
    games = channel.games or {}
    used = {i.get("source_key") for i in history.items if i.get("source_key")}
    reports: list[ProviderReport] = []
    for prov in all_providers(providers):
        resolved = 0
        for key, g in games.items():
            for q in g.get("queries", [g.get("label", key)]):
                rep = ProviderReport(prov.name, q)
                try:
                    found = prov.search(q, per_query)
                except ProviderError as exc:
                    rep.status, rep.message = exc.kind, str(exc)
                    reports.append(rep)
                    log.warning("%s '%s': %s", prov.name, q, exc)
                    if exc.kind in ("missing_credentials", "blocked"):
                        break
                    continue
                except Exception as exc:  # noqa: BLE001 - bir sağlayıcı hatası diğerlerini durdurmasın
                    rep.status, rep.message = "error", f"{type(exc).__name__}: {exc}"
                    reports.append(rep)
                    continue
                rep.found = len(found)
                for c in found:
                    c.game = match_game(c, games)
                    if not c.game:
                        c.verdict, c.reason = REJECT, "başlıkta/etiketlerde oyun adı yok"
                    elif c.key in used:
                        c.verdict, c.reason = REJECT, "daha önce kullanıldı"
                    elif c.duration and not (MIN_SECS <= c.duration <= MAX_SECS):
                        c.verdict, c.reason = REJECT, f"süre uygun değil ({int(c.duration)} sn)"
                    else:
                        pre, why = classify_licence(c.licence or c.licence_url)
                        if pre != OK or c.download_allowed is False:
                            c.verdict, c.reason = decide(c.licence or c.licence_url, c.download_allowed, False)
                        elif resolved < resolve_limit:
                            try:
                                prov.resolve(c)
                                resolved += 1
                                c.verdict, c.reason = decide(c.licence or c.licence_url, c.download_allowed,
                                                             bool(c.download_url))
                                if c.verdict == OK and c.download_size > MAX_BYTES:
                                    c.verdict, c.reason = HOLD, f"dosya çok büyük ({c.download_size >> 20} MB)"
                            except ProviderError as exc:
                                c.verdict, c.reason = HOLD, f"ayrıntı alınamadı: {exc}"
                        else:
                            c.verdict, c.reason = HOLD, "bu turda ayrıntısına bakılmadı (sınır)"
                rep.candidates = found
                reports.append(rep)
            else:
                continue
            break
    return summarize(reports)


def summarize(reports: list[ProviderReport]) -> dict:
    by_provider: dict[str, dict] = {}
    seen: dict[str, Candidate] = {}
    for r in reports:
        p = by_provider.setdefault(r.provider, {"queries": 0, "ok_queries": 0, "results": 0, "status": set(),
                                                "messages": []})
        p["queries"] += 1
        p["ok_queries"] += r.status == "ok"
        p["results"] += r.found
        p["status"].add(r.status)
        if r.message and r.message not in p["messages"]:
            p["messages"].append(r.message)
        for c in r.candidates:
            if c.key not in seen or (c.verdict == OK and seen[c.key].verdict != OK):
                seen[c.key] = c
    for p in by_provider.values():
        p["status"] = sorted(p["status"])
    cands = list(seen.values())
    order = {OK: 0, HOLD: 1, REJECT: 2}
    cands.sort(key=lambda c: (order.get(c.verdict, 3), not c.game))
    counts = {v: sum(c.verdict == v for c in cands) for v in (OK, HOLD, REJECT)}
    game_cands = [c for c in cands if c.game]
    return {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "providers": by_provider,
        "counts": counts,
        "game_matches": len(game_cands),
        "eligible": [c.to_dict() for c in cands if c.verdict == OK],
        "held": [c.to_dict() for c in game_cands if c.verdict == HOLD][:60],
        "rejected_sample": [c.to_dict() for c in game_cands if c.verdict == REJECT][:30],
    }


def download(c: Candidate, dest: Path) -> Path:
    with requests.get(c.download_url, stream=True, timeout=60, headers={"User-Agent": UA}) as r:
        if r.status_code in (401, 403, 429):
            raise ProviderError(f"indirme reddedildi: HTTP {r.status_code}", "blocked")
        r.raise_for_status()
        ctype = r.headers.get("Content-Type", "")
        if ctype.startswith(("text/", "application/json")):
            raise ProviderError(f"dosya yerine {ctype} geldi")
        total = 0
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                total += len(chunk)
                if total > MAX_BYTES:
                    raise ProviderError("dosya sınırı aşıldı")
                f.write(chunk)
    return dest


def render_plain(src: clips.Source, start: float, length: float, channel: Channel, out: Path) -> float:
    """Metin, seslendirme ve müzik eklemeden dikey kesim; yalnızca oyunun kendi sesi."""
    chain, layout = video_filter(src, float(channel.extra.get("fg_aspect", 1.4)))
    total = float(length)
    vchain = f"{chain};[base]fade=t=in:st=0:d=0.25,fade=t=out:st={max(total - 0.35, 0):.3f}:d=0.35,format=yuv420p[v]"
    if src.has_audio:
        a = (f"[0:a]aresample=48000,loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.2,"
             f"afade=t=out:st={max(total - 0.6, 0):.3f}:d=0.6[a]")
    else:
        a = f"anullsrc=r=48000:cl=stereo,atrim=0:{total:.3f}[a]"
    out.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg.run(["-ss", f"{start:.3f}", "-t", f"{total:.3f}", "-i", str(src.path.resolve()),
                "-filter_complex", vchain + ";" + a, "-map", "[v]", "-map", "[a]",
                "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p", "-r", str(FPS),
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
                "-t", f"{total:.3f}", str(out.resolve())])
    return layout


MOD_RE = re.compile(r"\b(mod|modded|moddato|modlu|mods|private server|özel sunucu|null'?s|hack|hile)\b", re.I)


def build_metadata(c: Candidate, channel: Channel, start: int, end: int,
                   check: dict | None = None, part: int | None = None) -> Metadata:
    g = (channel.games or {}).get(c.game) or {}
    label = g.get("label", c.game)
    src_title = re.sub(r"\s+", " ", re.sub(r"[_]+", " ", c.title)).strip()
    # Önce karelerde görünenlere dayanan dikkat çekici başlık; yoksa kaynak başlık. Olay uydurulmaz,
    # "Part 1" gibi seri etiketleri yazılmaz.
    title = hooks.hook_title(check, label, src_title)
    if not title:
        clean = hooks.strip_parts(src_title) or src_title
        title = clean if _norm(label) in _norm(clean) else f"{label} | {clean}"
    if part:
        title = hooks.with_part(title, part)
    title = title[:88].rstrip(" |-") + " #shorts"
    hashtags = []
    for h in [*g.get("hashtags", []), *channel.hashtags]:
        h = h if h.startswith("#") else f"#{h}"
        if h.lower() not in {x.lower() for x in hashtags}:
            hashtags.append(h)
    _, lic_name = classify_licence(c.licence or c.licence_url)
    credit = [
        f"Kaynak video: \"{src_title}\"" + (f", {c.author}" if c.author else ""),
        c.page_url,
        f"Lisans: {lic_name}" + (f" ({c.licence_url})" if c.licence_url.startswith("http") else ""),
        f"Değişiklik: kaynağın {start}-{end}. saniyeleri kesildi ve dikey 9:16 formata getirildi. "
        "Seslendirme, altyazı ve müzik eklenmedi.",
    ]
    first = hooks.hook_line(check, src_title) or f"{label} oyun anı."
    if part == 1:
        first += " Devamı Part 2'de."
    elif part == 2:
        first = f"Part 1'in devamı. {first}"
    parts = [first, "\n".join(credit), " ".join(hashtags[:5]), str(g.get("disclaimer", "")).strip()]
    tags: list[str] = []
    for t in [*g.get("tags", []), *channel.tags]:
        if t and t.lower() not in {x.lower() for x in tags}:
            tags.append(t)
    return Metadata(title[:100], "\n\n".join(p for p in parts if p)[:4900], tags,
                    str(channel.category_id), channel.language)


def edit_first(channel: Channel, history: History, discovery: dict, out_dir: Path,
               *, clip_seconds: int | None = None, max_tries: int = 8,
               skip_titles: set | None = None, skip_keys: set | None = None) -> dict:
    """Uygun adaylardan ilk başarıyla edinilip düzenlenebileni işler."""
    tried = []
    skip_titles = skip_titles or set()
    skip_keys = skip_keys or set()
    target_len = int(clip_seconds or channel.clip_seconds or 30)
    def rank(d: dict) -> int:
        return -sum(w in _norm(d.get("title", "")) for w in (" gameplay ", " match ", " win ", " 1v", " kill", " clutch "))
    for d in sorted(discovery.get("eligible", []), key=rank)[:max_tries]:
        if _norm(d.get("title", "")) in skip_titles or d.get("provider", "") + ":" + d.get("id", "") in skip_keys:
            continue
        c = Candidate(**d)
        if MOD_RE.search(c.title or ""):
            tried.append({"key": c.key, "reason": "beklet: modlu ya da özel sunucu oyunu (yayıncı kuralına aykırı olabilir)"})
            continue
        work = Path(tempfile.mkdtemp(prefix="found-"))
        try:
            ext = Path(c.download_url.split("?")[0]).suffix or ".mp4"
            path = download(c, work / f"source{ext}")
            src = clips.probe_source(clips.Source(path, c.game, c.key.replace(":", "-")[:40]))
            length = clips.clip_length(src.duration, target_len)
            if not length:
                raise ProviderError(f"video çok kısa ({src.duration:.0f} sn)")
            scores = clips.activity(src, work)
            start = clips.best_window(scores, length)
            if start is None:
                raise ProviderError("uygun an bulunamadı")
            label = ((channel.games or {}).get(c.game) or {}).get("label", c.game)
            chk = check_gameplay(src.path, start, length, label, c.title, work)
            if chk.ok is not True:
                raise ProviderError(("ret: " if chk.ok is False else "beklet: ") + chk.reason)
            # Sonuç gösterilmeden bitiyorsa seri: devamı aynı kaynaktan Part 2 (doğrulanırsa)
            chk2 = None
            start2 = start + length
            length2 = min(length, int(src.duration - start2))
            if chk.data.get("ends_mid_action") and length2 >= 10:
                chk2 = check_gameplay(src.path, start2, length2, label, c.title, work)
                if chk2.ok is not True:
                    tried.append({"key": c.key + "#part2", "reason": "Part 2 hazırlanmadı: " + chk2.reason})
                    chk2 = None
            series = bool(chk2)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            target = out_dir / f"{stamp}-found-{c.game}-{c.provider}"
            layout = render_plain(src, start, length, channel, target / "video.mp4")
            meta = build_metadata(c, channel, start, start + length, chk.data, part=1 if series else None)
            g = (channel.games or {}).get(c.game) or {}
            report = {
                "status": "onay bekliyor",
                "publish_ready": bool(g.get("publisher_ok")),
                "publisher_policy": g.get("publisher_policy", "bilinmiyor"),
                "mode": "found",
                "game": c.game,
                "source": c.to_dict(),
                "source_seconds": round(src.duration, 1),
                "start": start, "end": start + length,
                "peak_score": round(max(scores[start:start + length]), 3),
                "layout": layout,
                "duration": round(ffmpeg.duration(target / "video.mp4"), 2),
                "metadata": asdict(meta),
                "content_check": chk.data,
                "video": str(target / "video.mp4"),
                "tried_before": tried,
            }
            if series:
                t2 = out_dir / f"{stamp}-found-{c.game}-{c.provider}-part2"
                layout2 = render_plain(src, start2, length2, channel, t2 / "video.mp4")
                meta2 = build_metadata(c, channel, start2, start2 + length2, chk.data, part=2)
                rep2 = dict(report, start=start2, end=start2 + length2, layout=layout2,
                            peak_score=round(max(scores[start2:start2 + length2] or [0]), 3),
                            duration=round(ffmpeg.duration(t2 / "video.mp4"), 2), metadata=asdict(meta2),
                            content_check=chk2.data, video=str(t2 / "video.mp4"), series_part=2,
                            series_of=str(target.name), tried_before=[])
                (t2 / "report.json").write_text(json.dumps(rep2, ensure_ascii=False, indent=2), encoding="utf-8")
                report["series_part"] = 1
                report["series_next"] = rep2
            (target / "report.json").write_text(
                json.dumps({k: v for k, v in report.items() if k != "series_next"}, ensure_ascii=False, indent=2),
                encoding="utf-8")
            log.info("Hazır (onay bekliyor): %s", target / "video.mp4")
            return report
        except (ProviderError, ffmpeg.FFmpegError, requests.RequestException) as exc:
            log.warning("%s atlandı: %s", c.key, exc)
            tried.append({"key": c.key, "reason": str(exc)[:300]})
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return {"status": "uygun video düzenlenemedi", "tried": tried}


def edit_many(channel: Channel, history: History, discovery: dict, out_dir: Path, count: int = 3,
              *, clip_seconds: int | None = None) -> dict:
    """Farklı kaynaklardan `count` taneye kadar onaya hazır video; oyunlar sırayla dönsün diye
    her turda bir önceki oyunun adayları sona alınır."""
    ready, tried = [], []
    skip_titles: set = set()
    skip_keys: set = set()
    elig = list(discovery.get("eligible", []))
    for _ in range(count):
        used_games = [r["game"] for r in ready]
        okg = {k for k, g in (channel.games or {}).items() if (g or {}).get("publisher_ok")}
        pool = sorted(elig, key=lambda d: (d.get("game") not in okg, used_games.count(d.get("game"))))
        rep = edit_first(channel, history, {"eligible": pool}, out_dir, clip_seconds=clip_seconds,
                         max_tries=12, skip_titles=skip_titles, skip_keys=skip_keys)
        for t in rep.get("tried_before", []) + rep.get("tried", []):
            skip_keys.add(t["key"])
            tried.append(t)
        if rep.get("status") != "onay bekliyor":
            break
        nxt = rep.pop("series_next", None)
        ready.append(rep)
        if nxt:
            ready.append(nxt)
        skip_keys.add(rep["source"]["provider"] + ":" + rep["source"]["id"])
        skip_titles.add(_norm(rep["source"]["title"]))
    return {"status": f"{len(ready)} video onay bekliyor" if ready else "uygun video düzenlenemedi",
            "ready": ready, "tried": tried}


def ready_list_md(edit: dict) -> str:
    lines = ["# Paylaşıma hazır Shorts", ""]
    for i, r in enumerate(edit.get("ready", []), 1):
        m, s = r["metadata"], r["source"]
        folder = Path(r.get("video", "")).parent.name if r.get("video") else ""
        lines += [f"## {i}. {m['title']}", "", f"- Dosya: `{folder}.mp4`",
                  f"- Oyun: {r['game']}, süre {r['duration']} sn, kaynağın {r['start']}-{r['end']}. saniyeleri",
                  f"- Görüntü kontrolü: {r.get('content_check', {}).get('visible_summary', '')}",
                  "- Yayın durumu: " + ("paylaşıma hazır" if r.get("publish_ready") else "beklet (yayıncı izni belirsiz)"),
                  f"- Yayıncı kuralı: {r.get('publisher_policy', '')}",
                  "", "Açıklama:", "", "```", m["description"], "```", "",
                  "Etiketler: " + ", ".join(m.get("tags", [])), ""]
    if edit.get("tried"):
        lines += ["## Elenen adaylar", ""] + [f"- {t['key']}: {t['reason']}" for t in edit["tried"]]
    return "\n".join(lines) + "\n"
