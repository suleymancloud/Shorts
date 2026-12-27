"""GameClip Engine: tek kaynak → çok olay → çok render → toplu onay.

Süleyman, 13.12.2026 18:31 UTC: "Her Shorts için ayrı internet taraması yapmanı istemiyorum. Amacımız
bulduğun tek bir uygun kaynak videodan mümkün olan bütün farklı ve izlenmeye değer olayları çıkarabilmen."

Akış:
  1. Havuz önce: indirilmiş/bilinen kaynaklarda kullanılmamış, çakışmayan anlar aranır.
  2. Hedef dolmadıysa sağlayıcı sağlayıcı tarama yapılır; uygun kaynak bulunur bulunmaz (tüm tarama
     bitmeden) indirilip analiz edilir. Hedef dolunca tarama durur. Toplam süre sınırı vardır.
  3. Her kaynakta videonun tamamındaki hareket tepeleri aday pencere olur. Her pencere bir olaydır;
     kurgusu daha önce kullanılan bir olayla çakışırsa render edilmeden atlanır (aynı olay iki kez yok).
  4. 65-79 puan alan olay bir kez revize edilir (pencere genişletilip yeniden kesilir); iyi olan tutulur.
     Bir olaydan tek Shorts çıkar.
  5. Onaya uygun olanlar toplu onay listesine yazılır. Yayın yalnızca Süleyman'ın onayıyla.
Tarama, indirme, analiz ve render süreleri ayrı ölçülür.
"""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from . import clips, editorial, ffmpeg, found
from .sources.registry import DISABLED
from .sources.rights import provenance_hold
from .config import Channel
from .pool import Pool, sha256_file
from .sources import Candidate, ProviderError
from .state import History

log = logging.getLogger(__name__)

STAGES = ("tarama", "indirme", "analiz", "render")
SPACING = 45  # kaynak süresinin her ~45 saniyesi için bir aday pencere


class Clock:
    def __init__(self):
        self.t = {k: 0.0 for k in STAGES}
        self.start = time.monotonic()

    def add(self, stage: str, secs: float) -> None:
        self.t[stage] = self.t.get(stage, 0.0) + secs

    def elapsed(self) -> float:
        return time.monotonic() - self.start

    def as_dict(self) -> dict:
        d = {k: round(v, 1) for k, v in self.t.items()}
        d["toplam"] = round(self.elapsed(), 1)
        return d


def _overlap(a: float, b: float, spans, margin: float = 0.0) -> bool:
    return any(a < ub + margin and b > ua - margin for ua, ub in spans)


def event_windows(scores: list[float], duration: float, *, used=(), tried=()) -> list[tuple[int, int]]:
    """Videonun tamamında aday olay pencereleri, en güçlü hareketten başlayarak.
    Kullanılan kliplerle çakışan ya da daha önce denenen pencerelerle çoğunlukla örtüşen pencereler atlanır."""
    n = max(3, int(duration // SPACING) + 1)
    out = []
    for a, b in editorial.candidate_windows(scores, n=n):
        if _overlap(a, b, used, margin=2):
            continue
        if any(min(b, tb) - max(a, ta) > 0.5 * (b - a) for ta, tb in tried):
            continue
        out.append((a, b))
    return out


def _revise_window(a: float, b: float, duration: float) -> tuple[float, float]:
    return max(0.0, a - 10), min(duration - 0.5, b + 15)


class Engine:
    def __init__(self, channel: Channel, history: History, pool: Pool, out_dir: Path, *, target: int = 8,
                 per_source: int = 12, budget_s: float = 40 * 60, max_windows_per_source: int = 16,
                 per_query: int = 30, resolve_limit: int = 12):
        self.channel, self.history, self.pool, self.out = channel, history, pool, Path(out_dir)
        self.per_query, self.resolve_limit = per_query, resolve_limit
        self.vision_down = ""
        self.target, self.per_source, self.budget = target, per_source, budget_s
        self.max_windows = max_windows_per_source
        self.clock = Clock()
        self.ready: list[dict] = []
        self.sources_log: list[dict] = []
        self.scan_log: list[dict] = []
        self.n = 0

    # ------------------------------------------------------------ yardımcılar
    def approvable(self) -> int:
        return sum(r["status"] in found.APPROVABLE for r in self.ready)

    def done(self) -> bool:
        return bool(self.vision_down) or self.approvable() >= self.target or self.clock.elapsed() > self.budget

    def _label(self, c: Candidate) -> str:
        return ((self.channel.games or {}).get(c.game) or {}).get("label", c.game)

    def _order(self, keys: list[str]) -> list[str]:
        okg = {k for k, g in (self.channel.games or {}).items() if (g or {}).get("publisher_ok")}

        def k(key):
            e = self.pool.sources[key]
            c = e.get("candidate") or {}
            return (c.get("game") not in okg, self.pool.local_file(key) is None, -(c.get("duration") or 0))
        return sorted(keys, key=k)

    # ------------------------------------------------------------ bir kaynak
    def process(self, key: str) -> dict:
        c = self.pool.candidate(key)
        rec = {"key": key, "title": c.title, "game": c.game, "events": 0, "approvable": 0, "held": 0,
               "low": 0, "skipped_same": 0, "failed": 0, "timings": {}}
        self.sources_log.append(rec)
        if found.UNSAFE_RE.search(c.title or ""):
            self.pool.set_exhausted(key, "uygunsuz içerik (başlık)")
            rec["note"] = "atlandı: uygunsuz içerik"
            return rec
        if found.MOD_RE.search(c.title or ""):
            self.pool.set_exhausted(key, "modlu ya da özel sunucu oyunu")
            rec["note"] = "atlandı: modlu ya da özel sunucu"
            return rec
        work = Path(tempfile.mkdtemp(prefix="engine-"))
        local = {k: 0.0 for k in STAGES}
        try:
            try:
                path, info = self.pool.fetch(c, found.download)
            except (ProviderError, requests.RequestException, OSError) as exc:
                msg = str(exc)
                self.pool.note_error(key, f"indirilemedi: {msg[:120]}", temporary="429" in msg, limit=1)
                rec["note"] = f"indirilemedi: {str(exc)[:160]}"
                return rec
            local["indirme"] += info["seconds"]
            rec["download"] = info
            t = time.monotonic()
            src = clips.probe_source(clips.Source(path, c.game, key.replace(":", "-")[:40]))
            scores = clips.activity(src, work)
            local["analiz"] += time.monotonic() - t
            self.pool.sources[key]["duration"] = round(src.duration, 2)
            lic_ok, lic_reason = found._licence(c, self.channel)
            wins = event_windows(scores, src.duration, used=self.pool.used(key), tried=self.pool.tried(key))
            rec["windows"] = len(wins)
            label = self._label(c)
            for k, (a, b) in enumerate(wins[: self.max_windows]):
                if self.done() or rec["approvable"] >= self.per_source:
                    break
                res = self._event(c, src, scores, (a, b), work, f"o{k}", lic_ok, lic_reason, label, local, rec)
                if res is None:
                    continue
                self._emit(c, res, rec)
            if not self.vision_down and not event_windows(scores, src.duration, used=self.pool.used(key),
                                                          tried=self.pool.tried(key)):
                self.pool.set_exhausted(key, "kullanılmamış aday an kalmadı")
        except ffmpeg.FFmpegError as exc:
            rec["note"] = f"ffmpeg: {str(exc)[:160]}"
            self.pool.note_error(key, "video işlenemedi")
        finally:
            shutil.rmtree(work, ignore_errors=True)
            for s, v in local.items():
                self.clock.add(s, v)
            rec["timings"] = {s: round(v, 1) for s, v in local.items()}
            self.pool.save()
        return rec

    def _analyze_cut(self, c, src, scores, win, work, name, lic_ok, lic_reason, label, local, context=""):
        t = time.monotonic()
        data = editorial.analyze(src.path, win[0], win[1], game_key=c.game, game_label=label, title=c.title,
                                 work=work, **({"context": context} if context else {}))
        editorial.gate_analysis(data)
        local["analiz"] += time.monotonic() - t
        tm: dict = {}
        try:
            return found._cut(c, self.channel, src, scores, data, work, name, lic_ok, lic_reason,
                              avoid=self.pool.used(c.key), timings=tm)
        finally:
            local["analiz"] += tm.get("analiz", 0.0)
            local["render"] += tm.get("render", 0.0)

    def _event(self, c, src, scores, win, work, name, lic_ok, lic_reason, label, local, rec):
        try:
            res = self._analyze_cut(c, src, scores, win, work, name, lic_ok, lic_reason, label, local)
        except found.SameEvent as exc:
            rec["skipped_same"] += 1
            self.pool.record_tried(c.key, win, str(exc))
            return None
        except editorial.VisionUnavailable as exc:
            # geçici: pencere denenmiş sayılmaz, kaynak kapanmaz; bu çalışma burada durur
            self.vision_down = str(exc)
            rec["note"] = "görsel inceleme yapılamadı (kota ya da geçici hata); kaynak açık kaldı"
            return None
        except (editorial.EditorialError, ffmpeg.FFmpegError) as exc:
            rec["failed"] += 1
            self.pool.record_tried(c.key, win, str(exc))
            return None
        revised = False
        sc = res["score"]["total"]
        if editorial.REVISE <= sc < editorial.STRONG:
            # bir kez revize: aynı olayı daha geniş pencereyle yeniden kes, iyi olanı tut
            w2 = _revise_window(win[0], win[1], src.duration)
            notes = [f"{k}: {v.get('reason', '')}" for k, v in ((res["review"] or {}).get("scores") or {}).items()
                     if isinstance(v, dict)]
            ctx = f"previous cut of this same event scored {sc}/100; review notes: {'; '.join(notes)[:400]}"
            try:
                r2 = self._analyze_cut(c, src, scores, w2, work, name + "r", lic_ok, lic_reason, label, local,
                                       context=ctx)
                revised = True
                if r2["score"]["total"] > sc:
                    res = r2
            except found.SameEvent:
                pass
            except (editorial.EditorialError, ffmpeg.FFmpegError) as exc:
                log.info("revizyon olmadı: %s", exc)
        res["status"] = found._status(res, revised=revised)
        res["window"] = list(win)
        return res

    def _emit(self, c: Candidate, res: dict, rec: dict) -> None:
        plan = res["plan_obj"]
        rng = [round(plan.segments[0][0], 1), round(plan.segments[-1][1], 1)]
        st = res["status"]
        ev = {"range": rng, "window": res["window"], "score": res["score"]["total"], "status": st,
              "approvable": st in found.APPROVABLE}
        rec["events"] += 1
        if st == "reddedildi":
            rec["low"] += 1
            self.pool.record_event(c.key, ev)  # aynı olay tekrar denenmesin
            return
        self.n += 1
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        target = self.out / f"{stamp}-found-{c.game}-{c.provider}-o{self.n:02d}"
        res["series"] = {"used": False, "part1_only": False, "why_not": "olay tek başına"}
        rep = found._report(c, self.channel, res, target, None, [], has_next=False)
        rep["sha256"] = sha256_file(target / "video.mp4")
        rep["source_sha256"] = self.pool.sources[c.key].get("sha256")
        rep["event_range"] = rng
        (target / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        ev.update({"out": target.name, "sha256": rep["sha256"], "title": rep["editorial"]["titles"]})
        self.pool.record_event(c.key, ev)
        self.ready.append(rep)
        if st in found.APPROVABLE:
            rec["approvable"] += 1
        else:
            rec["held"] += 1

    # ------------------------------------------------------------ tarama
    def scan(self, providers: list[str]) -> None:
        for prov in [p for p in providers if p not in DISABLED]:
            if self.done():
                break
            t = time.monotonic()
            try:
                rep = found.discover(self.channel, self.history, providers=[prov], per_query=self.per_query,
                                     resolve_limit=self.resolve_limit)
            except Exception as exc:  # bir sağlayıcı çökerse diğerleri sürsün
                self.scan_log.append({"provider": prov, "error": str(exc)[:200]})
                continue
            secs = time.monotonic() - t
            self.clock.add("tarama", secs)
            new = []
            for d in rep.get("eligible", []):
                c = Candidate(**d)
                if c.key not in self.pool.sources:
                    self.pool.add(c)
                    new.append(c.key)
            self.pool.save()
            reasons: dict[str, int] = {}
            for d in (rep.get("held") or []) + (rep.get("rejected_sample") or []):
                r = str((d or {}).get("reason", ""))[:80]
                reasons[r] = reasons.get(r, 0) + 1
            top = sorted(reasons.items(), key=lambda kv: -kv[1])[:4]
            self.scan_log.append({"provider": prov, "seconds": round(secs, 1), "eligible": len(rep.get("eligible", [])),
                                  "new": len(new), "counts": rep.get("counts", {}),
                                  "game_matches": rep.get("game_matches"), "top_reasons": top})
            for key in self._order(new):  # bulunur bulunmaz işle
                if self.done():
                    break
                self.process(key)

    def run(self, *, providers: list[str] | None = None, scan: bool = True, games: set[str] | None = None) -> dict:
        keys = [k for k in self.pool.open_sources()
                if (self.pool.sources[k].get("candidate") or {}).get("provider") not in DISABLED]
        # Kanalda artık olmayan oyunun (ör. Halo, Süleyman 25.12.2026) havuzdaki kaynakları kullanılmaz.
        allowed = set(games) if games else set(self.channel.games or {})
        keys = [k for k in keys if ((self.pool.sources[k].get("candidate") or {}).get("game")) in allowed]
        # Yeniden yükleme kaynakları (lisans gerçek sahibinden değil) havuzda kalsa da işlenmez.
        keys = [k for k in keys if not provenance_hold((self.pool.sources[k].get("candidate") or {}).get("title", ""),
                                                       (self.pool.sources[k].get("candidate") or {}).get("description", ""))]
        for key in self._order(keys):
            if self.done():
                break
            self.process(key)
        if scan and not self.done():
            self.scan(providers or [])
        return self.report()

    # ------------------------------------------------------------ rapor
    def report(self) -> dict:
        n = self.approvable()
        return {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "status": (f"{n} Shorts onaya hazır" if n else "onaya hazır Shorts çıkmadı")
                + (f" (görsel inceleme durdu: {self.vision_down})" if self.vision_down else ""),
                "target": self.target, "timings": self.clock.as_dict(), "sources": self.sources_log,
                "scan": self.scan_log, "ready": self.ready}


def seed_from_discovery(pool: Pool, discovery: dict) -> int:
    n = 0
    for d in discovery.get("eligible", []):
        c = Candidate(**d)
        if c.provider in DISABLED:
            continue
        if c.key not in pool.sources:
            pool.add(c)
            n += 1
    return n


def seed_used(pool: Pool, root: Path) -> None:
    """approved/ bildirimlerindeki (yayınlanan) ve approved/bekleyen.json'daki (onay bekleyen) aralıkları işaretle."""
    for m in sorted((root / "approved").glob("*.json")):
        if m.name == "published.json":
            continue
        data = json.loads(m.read_text(encoding="utf-8"))
        items = data.get("items") if isinstance(data, dict) and "items" in data else [data]
        for it in items:
            src = (it or {}).get("source")
            if src and src.get("key") and src.get("range"):
                pool.mark_external(src["key"], src["range"], m.name)


def approval_list_md(rep: dict) -> str:
    t = rep["timings"]
    lines = [f"# Toplu onay listesi ({rep['at'][:16].replace('T', ' ')} UTC)", "",
             f"Durum: {rep['status']} (hedef {rep['target']})", "",
             f"Süreler: tarama {t['tarama']} sn, indirme {t['indirme']} sn, analiz {t['analiz']} sn, "
             f"render {t['render']} sn, toplam {t['toplam']} sn", "", "## Tarama", ""]
    for sc in rep.get("scan", []):
        if "error" in sc:
            lines.append(f"- {sc['provider']}: hata: {sc['error']}")
            continue
        why = "; ".join(f"{r} ({n})" for r, n in sc.get("top_reasons", []))
        lines.append(f"- {sc['provider']}: {sc.get('game_matches', '-')} oyun eşleşmesi, sayılar {sc.get('counts', {})}, "
                     f"uygun {sc['eligible']}, yeni {sc['new']}, {sc['seconds']} sn" + (f"; nedenler: {why}" if why else ""))
    lines += ["", "## Kaynaklar", ""]
    for s in rep["sources"]:
        dl = s.get("download") or {}
        how = "havuzdan" if dl.get("reused") else ("indirildi" if dl else "-")
        lines.append(f"- {s['title'][:60]} ({s['key']}): {s['events']} olay, onaya {s['approvable']}, "
                     f"bekletilen {s['held']}, düşük puan {s['low']}, aynı olay atlandı {s['skipped_same']}, "
                     f"olaysız pencere {s['failed']}; dosya {how}" + (f"; {s['note']}" if s.get("note") else ""))
    lines += ["", "## Onaya sunulanlar", ""]
    for i, r in enumerate([r for r in rep["ready"] if r["status"] in found.APPROVABLE], 1):
        tl = r["editorial"]["titles"]
        lines.append(f"{i}. {Path(r['video']).parent.name}.mp4: {r['editorial']['score']['total']}/100, "
                     f"{r['duration']:.1f} sn, kaynak {r['event_range'][0]:.0f}-{r['event_range'][1]:.0f} sn. "
                     f"A: {tl.get('seo')} | B: {tl.get('curiosity')} | C: {tl.get('community')}")
    held = [r for r in rep["ready"] if r["status"] == found.HELD]
    if held:
        lines += ["", "## Kaliteli ama yayın izni belirsiz (yayınlanmaz)", ""]
        for r in held:
            lines.append(f"- {Path(r['video']).parent.name}.mp4: {r['editorial']['score']['total']}/100, "
                         f"{r['editorial']['titles'].get('seo')}")
    return "\n".join(lines) + "\n"
