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
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import requests

from . import clips, editorial, ffmpeg, hooks
from .clip_render import video_filter
from .config import ROOT, Channel, env
from .metadata import Metadata
from .render import FPS
from .sources import Candidate, ProviderError, ProviderReport, all_providers
from .sources.base import UA, retry_after
from .sources.rights import HOLD, OK, REJECT, classify_licence, decide, provenance_hold
from .state import History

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
                    elif provenance_hold(c.title, getattr(c, "description", "")):
                        c.verdict, c.reason = HOLD, provenance_hold(c.title, getattr(c, "description", ""))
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


def download(c: Candidate, dest: Path, *, retries: int = 2) -> Path:
    for attempt in range(retries + 1):
        with requests.get(c.download_url, stream=True, timeout=60, headers={"User-Agent": UA}) as r:
            if r.status_code == 429 and attempt < retries:
                # Wikimedia gibi siteler yoğunlukta 429 verir: istenen süre kadar bekle, sonra bir kez daha dene
                time.sleep(retry_after(r.headers.get("Retry-After"), attempt))
                continue
            return _save(r, dest)
    raise ProviderError("indirme reddedildi: HTTP 429", "blocked")


def _save(r: requests.Response, dest: Path) -> Path:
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
# Cinsel, şok edici ya da intihar içerikli kaynaklar hiç indirilmez (başlığa göre; 15.12.2026)
UNSAFE_RE = re.compile(r"(f[\W_]*[u*][\W_]*c?k(?:ing)?|\bsex|nsfw|porn|nude|hentai|\bgore\b|suicide|intihar|ronnie\s*mc\s*nutt)", re.I)


def _segments_note(segments) -> str:
    rng = ", ".join(f"{int(a)}-{int(round(b))}" for a, b in segments)
    return f"kaynağın şu saniyeleri alındı: {rng}"


def credit_line(c: Candidate) -> str:
    """Süleyman, 13.12.2026: açıklamaya kaynak/lisans/değişiklik bloğu eklenmez. CC0 ve kamu malında hiç
    yazılmaz; CC BY ve CC BY-SA'da lisans şartı olduğu için yalnızca tek kısa satır kalır."""
    _, lic_name = classify_licence(c.licence or c.licence_url)
    if lic_name.startswith("CC0"):
        return ""
    who = c.author or "kaynak video"
    return f"Görüntü: {who} ({lic_name}, kırpıldı) {c.page_url}".strip()


def build_metadata(c: Candidate, channel: Channel, start: int, end: int,
                   check: dict | None = None, part: int | None = None, *, titles: dict | None = None,
                   desc: str | None = None, segments: list | None = None, has_next: bool = True,
                   tags: list[str] | None = None) -> Metadata:
    g = (channel.games or {}).get(c.game) or {}
    label = g.get("label", c.game)
    src_title = re.sub(r"\s+", " ", re.sub(r"[_]+", " ", c.title)).strip()
    # Başlık önceliği: merak başlığı, SEO başlığı (ikisi de görüntüde doğrulanmış), eski hook başlığı, kaynak başlık.
    titles = titles or {}
    title = titles.get("curiosity") or titles.get("seo") or hooks.hook_title(check, label, src_title)
    if title and label.lower() not in title.lower() and titles.get("curiosity") == title:
        title = f"{label}: {title}"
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
    credit = credit_line(c)
    first = desc or hooks.hook_line(check, src_title) or f"{label} oyun anı."
    if part == 1 and has_next:
        first += " Devamı Part 2'de."
    elif part == 2:
        first = f"Part 1'in devamı. {first}"
    # İncelemenin ekranda doğrulanan etiketlerinden ikisi hashtag olur (karakter, mod ya da olay)
    base = {t.lower() for t in [*g.get("tags", []), *channel.tags]}
    extra = [f"#{re.sub(r'[^0-9a-zçğıöşü]', '', t.lower())}" for t in (tags or []) if t.lower() not in base]
    hashtags = list(dict.fromkeys([*hashtags[:2], *[h for h in extra if len(h) > 2][:2], *hashtags[2:]]))
    parts = [first, credit, " ".join(hashtags[:5]), str(g.get("disclaimer", "")).strip()]
    tags_out: list[str] = []
    for t in [*(tags or []), *g.get("tags", []), *channel.tags]:
        if t and t.lower() not in {x.lower() for x in tags_out}:
            tags_out.append(t)
    return Metadata(title[:100], "\n\n".join(p for p in parts if p)[:4900], tags_out[:15],
                    str(channel.category_id), channel.language)


class SameEvent(editorial.EditorialError):
    """Kurgu, aynı kaynaktan daha önce kullanılan bir olayla çakışıyor."""


def _cut(c: Candidate, channel: Channel, src: clips.Source, scores: list[float], data: dict, work: Path,
         name: str, licence_ok: bool, licence_reason: str, avoid: list | None = None,
         timings: dict | None = None) -> dict:
    """Analizden kurguya, incelemeye, puana ve kapılara: bir pencerenin tam sonucu.
    `avoid` verilirse kurgu bu aralıklarla çakıştığında render yapılmadan SameEvent atılır."""
    g = (channel.games or {}).get(c.game) or {}
    label = g.get("label", c.game)
    plan = editorial.build_plan(data, scores, src.duration)
    lo, hi = plan.segments[0][0], plan.segments[-1][1]
    if avoid and any(lo < ub and hi > ua for ua, ub in avoid):
        raise SameEvent(f"aynı olay: {lo:.0f}-{hi:.0f} sn daha önce kullanılan bir klip ile çakışıyor")
    video = work / name / "video.mp4"
    t = time.monotonic()
    layout = editorial.render_plan(src, plan, channel, video)
    sig = editorial.edit_signals(video, work)
    if timings is not None:
        timings["render"] = timings.get("render", 0.0) + time.monotonic() - t
    t = time.monotonic()
    rev = editorial.review(video, game_label=label, total=plan.total,
                           hook=str((data.get("hook") or {}).get("what", "")), outcome=data.get("outcome", ""),
                           work=work)
    if timings is not None:
        timings["analiz"] = timings.get("analiz", 0.0) + time.monotonic() - t
    sc = editorial.score(rev, sig)
    tl = editorial.titles(rev, data, label, c.title)
    gt = editorial.gates(licence_ok=licence_ok, licence_reason=licence_reason, signals=sig, tl=tl,
                         disclaimer=str(g.get("disclaimer", "")), has_audio=src.has_audio)
    return {"analysis": data, "plan": plan.to_dict(), "plan_obj": plan, "review": rev, "signals": sig, "score": sc,
            "titles": tl, "gates": gt, "desc": editorial.description_line(rev, data, c.title),
            "tags": editorial.tag_list(rev, data, c.title, [*g.get("tags", []), *channel.tags]), "video": str(video),
            "layout": layout}


def _licence(c: Candidate, channel: Channel) -> tuple[bool, str]:
    g = (channel.games or {}).get(c.game) or {}
    if c.verdict and c.verdict != OK:
        return False, f"lisans: {c.reason or c.verdict}"
    if MOD_RE.search(c.title or ""):
        return False, "modlu ya da özel sunucu oyunu (yayıncı kuralına aykırı olabilir)"
    if not g.get("publisher_ok"):
        return False, "yayıncı izni belirsiz: " + str(g.get("publisher_policy", "bilinmiyor"))
    return True, str(g.get("publisher_policy", ""))


APPROVABLE = ("onay bekliyor", "revize edildi, onay bekliyor", "revizyon denenemedi, onay bekliyor")
HELD = "kaliteli ama yayın izni belirsiz"


def _status(res: dict, revised: bool = False) -> str:
    """80+ onaya; 65-79 başka pencere denendikten sonra onaya; 65 altı yayınlanmaz.
    Lisans, teknik ve meta kapıları puandan ayrı ve zorunludur."""
    total = res["score"]["total"]
    gates_ok = all(v["pass"] for k, v in res["gates"].items() if k != "licence")
    if total < editorial.REVISE or not gates_ok:
        return "reddedildi"
    if not res["gates"]["licence"]["pass"]:
        return HELD
    if total >= editorial.STRONG:
        return "onay bekliyor"
    return "revize edildi, onay bekliyor" if revised else "revizyon denenemedi, onay bekliyor"


def _overlaps(a: float, b: float, used: list) -> bool:
    return any(a < ub + 5 and b > ua - 5 for ua, ub in used)


def produce(c: Candidate, channel: Channel, src_path: Path, work: Path, *, max_windows: int = 3,
            avoid: list | None = None) -> dict:
    """Bir kaynaktan aday pencereleri dener, en iyi kurguyu (gerekirse Part 2 ile) döndürür."""
    g = (channel.games or {}).get(c.game) or {}
    label = g.get("label", c.game)
    src = clips.probe_source(clips.Source(src_path, c.game, c.key.replace(":", "-")[:40]))
    scores = clips.activity(src, work)
    lic_ok, lic_reason = _licence(c, channel)
    attempts, best = [], None
    avoid = avoid or []
    wins = [w for w in editorial.candidate_windows(scores, n=max_windows + 2 * len(avoid)) if not _overlaps(*w, avoid)]
    for k, (a, b) in enumerate(wins[:max_windows]):
        try:
            data = editorial.analyze(src.path, a, b, game_key=c.game, game_label=label, title=c.title, work=work)
            editorial.gate_analysis(data)
            res = _cut(c, channel, src, scores, data, work, f"w{k}", lic_ok, lic_reason)
        except (editorial.EditorialError, ffmpeg.FFmpegError) as exc:
            attempts.append({"window": [a, b], "reason": str(exc)[:300]})
            continue
        attempts.append({"window": [a, b], "score": res["score"]["total"], "band": res["score"]["band"]})
        if best is None or res["score"]["total"] > best["score"]["total"]:
            best = res
        if res["score"]["total"] >= editorial.STRONG:
            break
    if best is None:
        return {"best": None, "attempts": attempts, "src": src}
    # 65-79: en az bir başka pencere denendiyse revize edilmiş sayılır
    best["status"] = _status(best, revised=len(attempts) > 1)
    # Part 1/2 yalnızca beş koşulun hepsi sağlanırsa
    a1, plan = best["analysis"], best["plan_obj"]
    p2 = None
    if a1.get("ends_on_tension") and not a1.get("outcome_visible") and src.duration - plan.payoff_end >= 8:
        a = plan.payoff_end
        b = min(a + 60, src.duration - 0.5)
        try:
            ctx = f"{a1.get('visible_summary', '')}; last moment: {(a1.get('hook') or {}).get('what', '')}"
            d2 = editorial.analyze(src.path, a, b, game_key=c.game, game_label=label, title=c.title, work=work,
                                   context=ctx)
            editorial.gate_analysis(d2)
            p2 = _cut(c, channel, src, scores, d2, work, "part2", lic_ok, lic_reason)
            p2["status"] = _status(p2)
        except (editorial.EditorialError, ffmpeg.FFmpegError) as exc:
            attempts.append({"window": [a, b], "part2": True, "reason": str(exc)[:300]})
    ok, why = editorial.series_ok(best, p2)
    solo = not ok and editorial.unfinished_ok(best, src.duration - plan.payoff_end)
    best["series"] = {"used": ok, "part1_only": solo, "why_not": why}
    return {"best": best, "part2": p2 if ok else None, "part1_only": solo, "attempts": attempts, "src": src}


def _report(c: Candidate, channel: Channel, res: dict, target: Path, part: int | None, tried: list,
            has_next: bool = True) -> dict:
    g = (channel.games or {}).get(c.game) or {}
    plan = res["plan_obj"]
    target.mkdir(parents=True, exist_ok=True)
    shutil.move(res["video"], target / "video.mp4")
    meta = build_metadata(c, channel, int(plan.segments[0][0]), int(round(plan.segments[-1][1])), res["analysis"],
                          part=part, titles=res["titles"], desc=res["desc"], segments=plan.segments,
                          has_next=has_next, tags=res.get("tags"))
    rep = {
        "status": res["status"],
        "publish_ready": res["status"] in APPROVABLE,
        "publisher_policy": g.get("publisher_policy", "bilinmiyor"),
        "mode": "found",
        "game": c.game,
        "source": c.to_dict(),
        "start": round(plan.segments[0][0], 1), "end": round(plan.segments[-1][1], 1),
        "layout": res["layout"],
        "duration": round(ffmpeg.duration(target / "video.mp4"), 2),
        "metadata": asdict(meta),
        "editorial": {k: res[k] for k in ("analysis", "plan", "review", "signals", "score", "titles", "gates")},
        "series": res.get("series"),
        "video": str(target / "video.mp4"),
        "tried_before": tried,
    }
    if part:
        rep["series_part"] = part
    (target / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    return rep


def edit_first(channel: Channel, history: History, discovery: dict, out_dir: Path,
               *, max_tries: int = 8, skip_titles: set | None = None, skip_keys: set | None = None,
               max_windows: int = 3, used: dict | None = None, **_ignored) -> dict:
    """Uygun adaylardan ilk güçlü kurguyu çıkarır. Zayıf adaylar atlanır; sayıya göre üretim yok."""
    tried, fallback = [], None
    skip_titles = skip_titles or set()
    skip_keys = skip_keys or set()

    def rank(d: dict) -> int:
        return -sum(w in _norm(d.get("title", "")) for w in (" gameplay ", " match ", " win ", " 1v", " kill", " clutch "))
    for d in sorted(discovery.get("eligible", []), key=rank)[:max_tries]:
        if _norm(d.get("title", "")) in skip_titles or d.get("provider", "") + ":" + d.get("id", "") in skip_keys:
            continue
        c = Candidate(**d)
        if UNSAFE_RE.search(c.title or ""):
            tried.append({"key": c.key, "reason": "atlandı: uygunsuz içerik"})
            continue
        if MOD_RE.search(c.title or ""):
            tried.append({"key": c.key, "reason": "beklet: modlu ya da özel sunucu oyunu (yayıncı kuralına aykırı olabilir)"})
            continue
        work = Path(tempfile.mkdtemp(prefix="found-"))
        try:
            ext = Path(c.download_url.split("?")[0]).suffix or ".mp4"
            path = download(c, work / f"source{ext}")
            out = produce(c, channel, path, work, max_windows=max_windows, avoid=(used or {}).get(c.key, []))
            best = out["best"]
            if best is None:
                tried.append({"key": c.key, "reason": "; ".join(a["reason"] for a in out["attempts"] if "reason" in a)
                              or "uygun an yok", "attempts": out["attempts"]})
                continue
            if best["status"] not in (*APPROVABLE, HELD):
                tried.append({"key": c.key, "reason": f"{best['status']}: {best['score']['total']}/100",
                              "attempts": out["attempts"]})
                continue
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            target = out_dir / f"{stamp}-found-{c.game}-{c.provider}"
            series = out.get("part2") is not None
            solo = bool(out.get("part1_only"))
            rep = _report(c, channel, best, target, 1 if (series or solo) else None, tried, has_next=series)
            if series:
                rep2 = _report(c, channel, out["part2"], out_dir / f"{target.name}-part2", 2, [])
                rep["series_next"] = rep2
            log.info("Hazır (%s): %s", rep["status"], target / "video.mp4")
            return rep
        except (ProviderError, ffmpeg.FFmpegError, requests.RequestException, editorial.EditorialError) as exc:
            log.warning("%s atlandı: %s", c.key, exc)
            tried.append({"key": c.key, "reason": str(exc)[:300]})
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return {"status": "uygun video düzenlenemedi", "tried": tried}


PER_SOURCE = 3  # uzun bir kaynaktan çakışmayan en fazla 3 ayrı an (Süleyman, 13.12.2026: günde en az 5 video)


def edit_many(channel: Channel, history: History, discovery: dict, out_dir: Path, count: int = 3,
              used: dict | None = None, **_ignored) -> dict:
    """Yayına uygun en fazla `count` video. Kalite tutmazsa daha az çıkar; sayı için zayıf video üretilmez.
    Uzun bir kaynaktan çakışmayan birden fazla an çıkabilir; daha önce yayınlanan aralıklar (`used`) atlanır."""
    ready, tried = [], []
    skip_titles: set = set()
    skip_keys: set = set()
    used = {k: list(v) for k, v in (used or {}).items()}
    elig = list(discovery.get("eligible", []))
    okg = {k for k, g in (channel.games or {}).items() if (g or {}).get("publisher_ok")}
    for _ in range(count * 3):
        if sum(r["status"] in APPROVABLE for r in ready) >= count:
            break
        used_games = [r["game"] for r in ready]
        pool = sorted(elig, key=lambda d: (d.get("game") not in okg, used_games.count(d.get("game"))))
        rep = edit_first(channel, history, {"eligible": pool}, out_dir, max_tries=12,
                         skip_titles=skip_titles, skip_keys=skip_keys, used=used)
        for t in rep.get("tried_before", []) + rep.get("tried", []):
            skip_keys.add(t["key"])
            tried.append(t)
        if rep.get("status") not in (*APPROVABLE, HELD):
            break
        nxt = rep.pop("series_next", None)
        key = rep["source"]["provider"] + ":" + rep["source"]["id"]
        for r in (rep, nxt):
            if r:
                ready.append(r)
                used.setdefault(key, []).append((r["start"], r["end"]))
        if rep["status"] not in APPROVABLE or len(used[key]) >= PER_SOURCE:
            skip_keys.add(key)
            skip_titles.add(_norm(rep["source"]["title"]))
    n = sum(r["status"] in APPROVABLE for r in ready)
    return {"status": f"{n} yayına uygun video" if n else "yayına uygun video çıkmadı (zayıf adaylar atlandı)",
            "ready": ready, "tried": tried}


def _editorial_md(e: dict) -> list[str]:
    sc, tl, pl, rv = e.get("score", {}), e.get("titles", {}), e.get("plan", {}), e.get("review", {})
    lines = [f"- Editoryal puan: **{sc.get('total', '?')}/100** ({sc.get('band', '')}); viral tahmini değildir",
             f"- Süre: {pl.get('total', '?')} sn ({pl.get('bucket', '')}), parçalar: "
             + ", ".join(f"{a}-{b}" for a, b in pl.get("segments", [])),
             f"- İlk 2 sn: {rv.get('first_2s', '')}",
             f"- En güçlü an: {(rv.get('strongest_moment') or {}).get('t', '?')}. sn, "
             f"{(rv.get('strongest_moment') or {}).get('what', '')}",
             f"- Sonuç: {rv.get('outcome', '') or 'görünmüyor'}"]
    for k, c in (sc.get("criteria") or {}).items():
        lines.append(f"  - {k}: {c['points']}/{c['max']} ({c['t']}) {c['reason']}"
                     + (f" [{'; '.join(c['measured'])}]" if c.get("measured") else ""))
    lines.append("- Başlıklar: A) SEO: " + str(tl.get("seo")) + " | B) Merak: " + str(tl.get("curiosity"))
                 + " | C) Topluluk: " + str(tl.get("community")))
    for k, gt in (e.get("gates") or {}).items():
        lines.append(f"- Kapı {k}: {'geçti' if gt['pass'] else 'kaldı'} ({gt['reason']})")
    return lines


def ready_list_md(edit: dict) -> str:
    lines = ["# Onaya sunulan Shorts (yükleme yok)", ""]
    for i, r in enumerate(edit.get("ready", []), 1):
        m, s = r["metadata"], r["source"]
        folder = Path(r.get("video", "")).parent.name if r.get("video") else ""
        lines += [f"## {i}. {m['title']}", "", f"- Dosya: `{folder}.mp4`",
                  f"- Oyun: {r['game']}, süre {r['duration']} sn, kaynağın {r['start']}-{r['end']}. saniyeleri",
                  f"- Durum: {r.get('status', '')}",
                  *_editorial_md(r.get("editorial") or {}),
                  f"- Yayıncı kuralı: {r.get('publisher_policy', '')}",
                  "", "Açıklama:", "", "```", m["description"], "```", "",
                  "Etiketler: " + ", ".join(m.get("tags", [])), ""]
    if edit.get("tried"):
        lines += ["## Elenen adaylar", ""] + [f"- {t['key']}: {t['reason']}" for t in edit["tried"]]
    return "\n".join(lines) + "\n"
