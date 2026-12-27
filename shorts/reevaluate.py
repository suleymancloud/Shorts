"""İlk dört videoyu yeni editoryal sistemle yeniden değerlendirir ve yeniden kurgular (yükleme yok).

Her video için: eski 30 sn'lik kesimin puanı ve gerekçeleri (ilk 2 sn, en güçlü an, gereksiz kısımlar,
gerçek sonuç, başlık, önerilen süre, seri olabilirliği), ardından aynı kaynaktan yeni kurgu.
"""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
from pathlib import Path

import yaml

from . import clips, editorial, ffmpeg
from .config import Channel
from .found import MOD_RE, _licence, _report, _status, download, produce, render_plain
from .sources import Candidate, ProviderError
from .sources.registry import PROVIDERS
from .sources.rights import OK, decide

log = logging.getLogger(__name__)


def load_list(path: Path) -> list[dict]:
    return list((yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("videos") or [])


def assess_old(c: Candidate, channel: Channel, src: clips.Source, scores: list[float], a: float, b: float,
               work: Path) -> dict:
    """Eski kesimi olduğu gibi puanlar."""
    g = (channel.games or {}).get(c.game) or {}
    label = g.get("label", c.game)
    out: dict = {"old_window": [a, b]}
    data = editorial.analyze(src.path, a, b, game_key=c.game, game_label=label, title=c.title, work=work)
    out["analysis"] = data
    try:
        editorial.gate_analysis(data)
        plan = editorial.build_plan(data, scores, src.duration)
        out["suggested_length"] = f"{plan.total} sn ({plan.bucket})"
        out["suggested_plan"] = plan.to_dict()
    except editorial.EditorialError as exc:
        out["suggested_length"] = f"bu aralıktan kullanılabilir kurgu çıkmıyor ({exc})"
    video = work / "old" / "video.mp4"
    render_plain(src, a, b - a, channel, video)
    sig = editorial.edit_signals(video, work)
    rev = editorial.review(video, game_label=label, total=b - a, hook=str((data.get("hook") or {}).get("what", "")),
                           outcome=data.get("outcome", ""), work=work)
    lic_ok, lic_reason = _licence(c, channel)
    tl = editorial.titles(rev, data, label, c.title)
    out.update(review=rev, signals=sig, score=editorial.score(rev, sig), titles=tl,
               gates=editorial.gates(licence_ok=lic_ok, licence_reason=lic_reason, signals=sig, tl=tl,
                                     disclaimer=str(g.get("disclaimer", "")), has_audio=src.has_audio),
               series_potential=("var: son karede çözülmemiş an ve devam görüntüsü" if data.get("ends_on_tension")
                                 and not data.get("outcome_visible") and src.duration - b >= 8 else "yok"))
    return out


def run(channel: Channel, list_path: Path, out_dir: Path) -> dict:
    results = []
    for item in load_list(list_path):
        name = item["name"]
        prov = PROVIDERS[item["provider"]]()
        c = Candidate(item["provider"], item["id"], item.get("title", ""), item["page_url"], game=item["game"])
        rec: dict = {"name": name, "key": c.key}
        work = Path(tempfile.mkdtemp(prefix="reeval-"))
        try:
            prov.resolve(c)
            c.verdict, c.reason = decide(c.licence or c.licence_url, c.download_allowed, bool(c.download_url))
            rec.update(title=c.title, licence=c.reason, modded=bool(MOD_RE.search(c.title or "")))
            if c.verdict != OK:
                rec["error"] = f"lisans/indirme uygun değil: {c.reason}"
                continue
            path = download(c, work / "source.mp4")
            src = clips.probe_source(clips.Source(path, c.game, name))
            scores = clips.activity(src, work)
            a, b = item["old"]
            try:
                rec["old"] = assess_old(c, channel, src, scores, float(a), float(b), work)
            except editorial.EditorialError as exc:
                rec["old"] = {"error": str(exc)}
            res = produce(c, channel, path, work)
            rec["attempts"] = res["attempts"]
            best = res["best"]
            if best is None:
                rec["new"] = {"status": "yeni kurgu çıkmadı"}
                continue
            best.setdefault("status", _status(best))
            series = res.get("part2") is not None
            rep = _report(c, channel, best, out_dir / f"yeni-{name}", 1 if series else None, [])
            rec["new"] = rep
            if series:
                rec["new_part2"] = _report(c, channel, res["part2"], out_dir / f"yeni-{name}-part2", 2, [])
        except (ProviderError, ffmpeg.FFmpegError, editorial.EditorialError, OSError) as exc:
            rec["error"] = f"{type(exc).__name__}: {exc}"[:400]
            log.warning("%s yeniden değerlendirilemedi: %s", name, exc)
        except Exception as exc:  # noqa: BLE001 - bir video diğerlerini durdurmasın
            rec["error"] = f"{type(exc).__name__}: {exc}"[:400]
            log.exception("%s", name)
        finally:
            results.append(rec)
            shutil.rmtree(work, ignore_errors=True)
    return {"videos": results}


def report_md(rep: dict) -> str:
    L = ["# İlk dört videonun yeniden değerlendirmesi (yükleme yok)", ""]
    for r in rep["videos"]:
        L += [f"## {r['name']}", "", f"- Kaynak: {r.get('title', '')} ({r['key']}), lisans: {r.get('licence', '?')}"
              + (", modlu oyun" if r.get("modded") else "")]
        if r.get("error"):
            L += [f"- Hata: {r['error']}", ""]
            continue
        o = r.get("old") or {}
        if o.get("error"):
            L.append(f"- Eski kesim değerlendirilemedi: {o['error']}")
        elif o:
            rv, sc = o.get("review", {}), o.get("score", {})
            L += [f"- Eski kesim ({o['old_window'][0]}-{o['old_window'][1]}. sn): **{sc.get('total')}/100** "
                  f"({sc.get('band')})",
                  f"  - İlk 2 sn: {rv.get('first_2s', '')}",
                  f"  - En güçlü an: {(rv.get('strongest_moment') or {}).get('t', '?')}. sn, "
                  f"{(rv.get('strongest_moment') or {}).get('what', '')}",
                  "  - Gereksiz kısımlar: " + ("; ".join(f"{u.get('from')}-{u.get('to')} sn {u.get('why', '')}"
                                                       for u in rv.get("unneeded") or []) or "yok"),
                  f"  - Gerçek sonuç: {rv.get('outcome') or 'görünmüyor'}",
                  f"  - Başlık önerisi: {o.get('titles', {}).get('curiosity') or o.get('titles', {}).get('seo')}",
                  f"  - Önerilen süre: {o.get('suggested_length')}",
                  f"  - Seri olabilirliği: {o.get('series_potential')}"]
            for k, c in (sc.get("criteria") or {}).items():
                L.append(f"  - {k}: {c['points']}/{c['max']} ({c['t']}) {c['reason']}")
        n = r.get("new") or {}
        if n.get("editorial"):
            e = n["editorial"]
            L += [f"- Yeni kurgu: **{e['score']['total']}/100** ({e['score']['band']}), {n['duration']} sn, "
                  f"durum: {n['status']}",
                  f"  - Dosya: yeni-{r['name']}.mp4",
                  f"  - A) {e['titles'].get('seo')} | B) {e['titles'].get('curiosity')} | C) {e['titles'].get('community')}",
                  "  - Seri: " + ("Part 1 + Part 2" if r.get("new_part2") else
                                  "tek video (" + "; ".join((n.get("series") or {}).get("why_not") or []) + ")")]
        else:
            L.append(f"- Yeni kurgu: {n.get('status', 'yok')}")
        for at in r.get("attempts") or []:
            if at.get("reason"):
                L.append(f"  - Denenen pencere {at['window']}: {at['reason']}")
        L.append("")
    return "\n".join(L) + "\n"


def _strip(o):
    if isinstance(o, dict):
        return {k: _strip(v) for k, v in o.items() if k != "plan_obj"}
    if isinstance(o, list):
        return [_strip(v) for v in o]
    return o


def save(rep: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "yeniden-degerlendirme.json").write_text(json.dumps(_strip(rep), ensure_ascii=False, indent=2,
                                                                    default=str), encoding="utf-8")
    (out_dir / "yeniden-degerlendirme.md").write_text(report_md(rep), encoding="utf-8")
