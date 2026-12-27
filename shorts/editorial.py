"""Editoryal kurgu: izleyiciyi tutan kısa video (Süleyman'ın 13.12.2026 kalite direktifi).

Akış, her aday kaynak için:
1. Hareket ve ses puanından aday pencereler çıkarılır (yalnızca aday; anlamı bunlar belirlemez).
2. Pencereden zaman damgalı kareler bir ya da iki kare tablosu hâlinde görsel modele gider. Model yalnızca
   görünen olayları zamanlarıyla yazar: hook anı, hazırlık, gerilim, doruk, sonuç, ölü anlar.
3. Bu yapıdan değişken süreli (7-60 sn) kurgu planı çıkar: gerçek hook ile açılır, ölü anlar kesilir,
   sonuçla biter. 12 saniyelik olay 30 saniyeye uzatılmaz.
4. Kurgulanmış video ayrı bir incelemeyle 100 puan üzerinden değerlendirilir; her puanın zaman damgalı
   gerekçesi olur. Lisans, teknik kalite ve yanıltmayan metadata ayrı geçti/kaldı kapılarıdır.
5. Üç başlık (SEO, merak, topluluk) yalnızca görüntüde doğrulanan olaylara dayanır.

Seslendirme, TTS, altyazı ve Türkçe anlatım eklenmez. Puan bir viral tahmini değildir; son karar Süleyman'ın.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import ffmpeg, hooks
from .llm import LLMUnavailable, vision_clients

log = logging.getLogger(__name__)

# Süleyman 25.12.2026: oyun klipleri mümkünse 20 sn ve üstü. Üretim akışı SHORTS_MIN_LEN=20 ile çalışır;
# kısa olay uzatılmaz, reddedilir. Aday pencere eşiği 7 sn kalır.
WINDOW_MIN = 7.0
MIN_LEN, MAX_LEN = float(os.environ.get("SHORTS_MIN_LEN", "7")), 60.0
BUCKETS = [(7, 15), (15, 25), (25, 40), (40, 60)]
STRONG, REVISE = 80, 65  # Süleyman, 13.12.2026 05:05: 80+ onaya, 65-79 revize edip onaya, <65 yayınlama
DEAD_SCORE = 0.12

GAME_EVENTS = {
    "brawl": "last players standing in Showdown, close 1v1 fight, critical escape on low health, "
             "team wipe only if every enemy is shown eliminated, last-second win, last-second gem/ball steal",
    "mlbb": "real team fight with several heroes, multi-kill banner (Double/Triple/Maniac/Savage) clearly visible, "
            "1vX fight, objective fight (Lord/Turtle), tower dive, last-second save",
    "roblox": "hard obby jump, fail at the last moment, unexpected save, tense escape or chase, funny physics, "
              "reaching a checkpoint or the finish",
    "fortnite": "final circle fight, last players standing, close build fight, elimination shown on screen, "
                "Victory Royale banner, last-second escape from the storm",
    "clash_royale": "tower destroyed in the last seconds, three-crown win, overtime finish, big spell or "
                    "counter that swings the match, crown count changing",
    "clash_of_clans": "three-star attack, last-second destruction percentage jump, town hall destroyed, "
                      "big spell or hero ability that turns the attack",
}
DEFAULT_EVENTS = "surprising move, close fight, last-second save, funny mistake, real danger, multi kill, reflex moment"
HOOK_KINDS = {"unexpected_event", "last_second_save", "hard_fight", "surprising_move", "funny_mistake",
              "real_danger", "multi_kill", "reflex", "curiosity"}

SYSTEM = ("You are a strict video editor for a gaming Shorts channel. Answer ONLY with JSON. Describe only what is "
          "visible in the frames; never invent kills, wins, ranks or outcomes. Each frame shows its timestamp.")

ANALYZE = """The images are contact sheets of frames from a video titled "{title}" that claims to show {game}.
Each frame is labelled with its time in seconds (t=...). The frames cover {a:.1f}s to {b:.1f}s.{context}
Moments that make a strong hook in {game}: {events}.
Weak openings (never a hook): walking, waiting, menus, loading screens, ordinary movement.
Return JSON with keys:
"is_in_game_footage": true only if most frames are real in-game footage of {game} (not menus only, not a slideshow,
  not a fan animation, not a different game),
"game_seen": game you see or "unknown",
"real_people_visible": true if real human faces or bodies (camera/webcam) appear,
"overlay_text_or_watermark": true if a channel logo, watermark or big added text covers the picture,
"modded_or_private_server": true if you see clear signs of a modded game or private server,
"visible_summary": max 12 words, only what is visible,
"characters_seen": names you can clearly read or recognise, else [],
"mode_seen": game mode if readable, else "",
"events": list of {{"t": seconds, "type": short label, "what": short English phrase, "confidence": 0..1}}
  for clearly visible moments only,
"hook": {{"t": seconds, "kind": one of {kinds}, "what": short English phrase}} for the single strongest real
  moment that would stop a viewer from scrolling, or null if there is none,
"setup_start": seconds where the situation leading to the strongest moment starts,
"climax_t": seconds of the peak of the action,
"payoff_end": seconds where the result is shown (or the last useful moment),
"outcome_visible": true only if the result (win, loss, escape, fail, kill) is clearly shown,
"outcome": short English phrase for the visible result, or "",
"dead_spans": list of [from, to] seconds with walking, waiting, menus, repeats or nothing happening,
"ends_on_tension": true if the last frame is in the middle of an unresolved fight, jump or chase,
"continues_previous": {continues},
"confidence": 0..1"""

REVIEW = """The images are contact sheets of a finished vertical Shorts edit of {game}. Each frame shows its time in
the EDIT (t=...). The edit is {total:.1f}s long. The editor's notes say the strongest moment is "{hook}" and the
result is "{outcome}". Judge only what you can see.
Score it like a strict editor (this is not a viral prediction):
"scores": {{
  "hook": {{"points": 0-25, "t": "time range", "reason": "what is visible in the first 2 seconds and why it does or
    does not stop the scroll"}},
  "interest": {{"points": 0-25, "t": "...", "reason": "..."}},
  "pace": {{"points": 0-20, "t": "...", "reason": "waiting, walking or repeated parts left in the edit"}},
  "payoff": {{"points": 0-15, "t": "...", "reason": "is the critical moment and its result clear"}},
  "av_quality": {{"points": 0-10, "t": "...", "reason": "sharpness, framing, HUD kept, nothing cut off"}},
  "title_fit": {{"points": 0-5, "t": "...", "reason": "do the titles below match what is shown"}}
}},
"first_2s": "what is visible in the first 2 seconds",
"strongest_moment": {{"t": seconds, "what": "..."}},
"unneeded": list of {{"from": s, "to": s, "why": "..."}},
"outcome": "visible result or ''",
"titles": {{"seo": "Turkish search title with game, character and event, max 60 chars",
  "curiosity": "Turkish curiosity title, max 55 chars, one emoji allowed",
  "community": "Turkish community/discussion title, max 55 chars"}},
"description_tr": "two Turkish sentences, max 220 chars, no hashtags: first a curiosity hook about the visible
  moment using game, character and event words; second a question that invites a comment (what would the viewer do,
  who would win, was it luck or skill)",
"tags": "5-8 short search tags (Turkish or English) for the game, the visible characters or mode and the event",
Title rules: state only events visible in the frames; no invented numbers, "1v5", kills, wins or ranks; never
"part" or "bölüm"; short and natural."""


@dataclass
class Plan:
    segments: list[tuple[float, float]]
    teaser: bool
    hook_t: float
    climax_t: float
    payoff_end: float
    total: float
    bucket: str
    cuts: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["segments"] = [[round(a, 2), round(b, 2)] for a, b in self.segments]
        return d


class EditorialError(RuntimeError):
    """Aday bu pencerede kullanılamaz (neden mesajda)."""


class VisionUnavailable(EditorialError):
    """Görsel inceleme modeli geçici olarak yok (kota, 503, anahtar yok): pencere denenmiş sayılmaz."""


# ---------------------------------------------------------------- aday pencereler

def candidate_windows(scores: list[float], *, n: int = 3, lead: int = 35, tail: int = 20,
                      separation: int = 40) -> list[tuple[int, int]]:
    """Hareket/ses tepelerinin çevresinde en fazla `n` aday pencere (yalnızca aday; anlamı model belirler)."""
    m = len(scores)
    if m < WINDOW_MIN:
        return []
    sm = [sum(scores[max(0, i - 1):i + 2]) / len(scores[max(0, i - 1):i + 2]) for i in range(m)]
    order = sorted(range(m), key=lambda i: -sm[i])
    peaks: list[int] = []
    for i in order:
        if all(abs(i - p) >= separation for p in peaks):
            peaks.append(i)
        if len(peaks) >= n:
            break
    out = []
    for p in peaks:
        a = max(0, p - lead)
        b = min(m, p + tail)
        if b - a >= WINDOW_MIN:
            out.append((a, b))
    return out


# ---------------------------------------------------------------- kare tablosu

def frame_times(a: float, b: float, *, step: float = 2.5, max_frames: int = 24) -> list[float]:
    span = max(b - a, 0.1)
    k = max(min(int(span / step) + 1, max_frames), 4)
    return [round(a + span * (i + 0.5) / k, 2) for i in range(k)]


def contact_sheets(video: Path, times: list[float], work: Path, prefix: str, *, cols: int = 4,
                   per_sheet: int = 12, width: int = 400, label_offset: float = 0.0) -> list[Path]:
    """Zaman damgalı kare tabloları (JPEG). Etiket = t + label_offset (kaynak ya da kurgu zamanı)."""
    from PIL import Image, ImageDraw, ImageFont

    frames: list[tuple[float, Image.Image]] = []
    for i, t in enumerate(times):
        p = work / f"{prefix}_{i:02d}.jpg"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", f"scale={width}:-2", "-q:v", "4", str(p)], check=False)
        if p.exists():
            frames.append((t + label_offset, Image.open(p).convert("RGB")))
    if not frames:
        return []
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
    sheets = []
    for s in range(0, len(frames), per_sheet):
        chunk = frames[s:s + per_sheet]
        fw, fh = chunk[0][1].size
        rows = (len(chunk) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * fw, rows * fh), "black")
        draw = ImageDraw.Draw(sheet)
        for j, (t, im) in enumerate(chunk):
            x, y = (j % cols) * fw, (j // cols) * fh
            sheet.paste(im.resize((fw, fh)), (x, y))
            label = f"t={t:.1f}s"
            draw.rectangle([x, y, x + 120, y + 30], fill="black")
            draw.text((x + 6, y + 3), label, fill="yellow", font=font)
        out = work / f"{prefix}_sheet{s // per_sheet}.jpg"
        sheet.save(out, quality=82)
        sheets.append(out)
    return sheets


def _parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        log.warning("Editoryal cevap JSON değil: %r", (text or "")[:200])
        return {}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        log.warning("Editoryal cevap çözülemedi: %r", m.group(0)[:200])
        return {}


def ask_vision(prompt: str, images: list[Path]) -> dict:
    clients = vision_clients()
    if not clients:
        raise VisionUnavailable("beklet: görsel inceleme için GEMINI_API_KEY yok (NVIDIA_API_KEY de yok)")
    content: list = [{"type": "text", "text": prompt}]
    for im in images:
        content.append({"type": "image_url",
                        "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(im.read_bytes()).decode()}})
    for c in clients:
        try:
            data = _parse(c.chat(SYSTEM, content, temperature=0.0, retries=2 if c.name == "nvidia" else 4) or "")
        except (LLMUnavailable, ValueError) as exc:
            log.warning("Görsel inceleme (%s %s) cevap vermedi: %s", c.name, c.model, exc)
            continue
        if data:
            data["_model"] = c.model
            return data
    raise VisionUnavailable("beklet: görsel inceleme yapılamadı")


# ---------------------------------------------------------------- 1. anlam incelemesi

def analyze(video: Path, a: float, b: float, *, game_key: str, game_label: str, title: str, work: Path,
            context: str = "") -> dict:
    times = frame_times(a, b)
    sheets = contact_sheets(video, times, work, f"an{int(a)}")
    if not sheets:
        raise EditorialError("kare alınamadı")
    ctx = (f"\nContext: these frames come right after a previous clip where: {context}. "
           "Say whether they clearly continue the same match/situation.") if context else ""
    prompt = ANALYZE.format(title=title[:120], game=game_label, a=a, b=b, context=ctx,
                            events=GAME_EVENTS.get(game_key, DEFAULT_EVENTS), kinds=sorted(HOOK_KINDS),
                            continues="true/false" if context else "false")
    data = ask_vision(prompt, sheets)
    data["_window"] = [a, b]
    return data


def gate_analysis(data: dict) -> None:
    """Oyun içi değilse, gerçek insan, modlu oyun ya da güçlü an yoksa adayı eler."""
    if data.get("real_people_visible"):
        raise EditorialError("ret: videoda gerçek insanlar görünüyor")
    if not data.get("is_in_game_footage"):
        raise EditorialError(f"ret: oyun içi görüntü değil (görülen: {data.get('game_seen', '?')})")
    if data.get("modded_or_private_server"):
        raise EditorialError("beklet: modlu ya da özel sunucu oyunu görünüyor")
    if float(data.get("confidence") or 0) < 0.6:
        raise EditorialError("beklet: model emin değil (güven düşük)")
    hook = data.get("hook") or {}
    if not hook or hook.get("kind") not in HOOK_KINDS or not isinstance(hook.get("t"), (int, float)):
        raise EditorialError("ret: ilk saniyelerde izleyiciyi durduracak gerçek bir an yok")


# ---------------------------------------------------------------- 2. kurgu planı

def _num(x, default: float) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def low_runs(scores: list[float], a: float, b: float, *, min_len: float = 3.0) -> list[tuple[float, float]]:
    """Hareket puanı uzun süre çok düşük kalan aralıklar (bekleme, yürüme, menü)."""
    out, start = [], None
    for i in range(int(a), int(min(b, len(scores)))):
        low = scores[i] < DEAD_SCORE
        if low and start is None:
            start = i
        if not low and start is not None:
            if i - start >= min_len:
                out.append((float(start), float(i)))
            start = None
    if start is not None and min(b, len(scores)) - start >= min_len:
        out.append((float(start), float(min(b, len(scores)))))
    return out


def bucket_of(total: float) -> str:
    for lo, hi in BUCKETS:
        if total <= hi:
            return f"{lo}-{hi} sn"
    return "60+ sn"


def build_plan(data: dict, scores: list[float], src_duration: float) -> Plan:
    a, b = data.get("_window", [0, src_duration])
    hook_t = _num((data.get("hook") or {}).get("t"), a)
    climax = _num(data.get("climax_t"), hook_t)
    lo, hi = max(0.0, a - 2), min(src_duration, b + 4)
    hook_t, climax = min(max(hook_t, lo), hi), min(max(climax, lo), hi)
    setup = min(max(_num(data.get("setup_start"), climax - 8), lo), climax - 1.5)
    payoff = min(max(_num(data.get("payoff_end"), climax + 3), climax + 1.5), hi)
    setup = max(setup, 0.0)
    notes: list[str] = []

    # Hook kurgunun ilk saniyesinde olmalı: yakınsa baştaki boş kısım kesilir, uzaksa gerçek hook başa alınır.
    teaser = False
    if hook_t < setup:
        setup = max(hook_t - 0.3, 0.0)
    elif hook_t - setup <= 6:
        notes.append(f"giriş hook'a göre {hook_t - setup:.1f} sn kısaltıldı")
        setup = max(hook_t - 0.3, 0.0)
    elif data.get("outcome_visible") and payoff - hook_t >= 3:
        # Sonuç gösteriliyorsa gerçek an başa alınır, ardından olay baştan akar (soğuk açılış)
        teaser = True
        notes.append(f"kaynağın {hook_t:.1f}. saniyesindeki gerçek an açılışa alındı")
    else:
        # Sonuç yoksa zaman sırası bozulmaz: kurgu doğrudan hook anında başlar
        notes.append(f"zayıf giriş atlandı, kurgu {hook_t:.1f}. saniyedeki gerçek anla başlıyor")
        setup = max(hook_t - 0.3, 0.0)

    protect = [(hook_t - 1.5, hook_t + 2.0), (climax - 2.0, climax + 2.0), (payoff - 1.5, payoff)]
    spans = [(float(x), float(y)) for x, y in (data.get("dead_spans") or [])
             if isinstance(x, (int, float)) and isinstance(y, (int, float)) and y > x]
    spans += low_runs(scores, setup, payoff)
    cuts: list[dict] = []
    keep: list[tuple[float, float]] = [(setup, payoff)]
    for x, y in sorted(spans):
        x, y = max(x + 0.3, setup), min(y - 0.3, payoff)
        for p, q in protect:
            if x < q and y > p:  # korunan anla kesişiyorsa yalnızca dışını kes
                if x < p:
                    y = min(y, p)
                else:
                    x = max(x, q)
        if y - x < 1.5:
            continue
        new = []
        for s, e in keep:
            if x >= e or y <= s:
                new.append((s, e))
                continue
            if x > s:
                new.append((s, x))
            if y < e:
                new.append((y, e))
        keep = [(s, e) for s, e in new if e - s >= 0.8]
        cuts.append({"from": round(x, 1), "to": round(y, 1), "why": "boş an (bekleme, yürüme ya da tekrar)"})

    segs = list(keep)
    if teaser:
        segs = [(max(hook_t - 0.3, 0.0), min(hook_t + 1.7, src_duration))] + segs
    total = sum(e - s for s, e in segs)
    # 60 sn'yi geçerse hazırlığın başından kısalt (hook, doruk ve sonuç korunur)
    first = 1 if teaser else 0
    while total > MAX_LEN and len(segs) > first:
        s, e = segs[first]
        over = total - MAX_LEN
        if e - s - over >= 1.0 and s + over < climax - 2:
            segs[first] = (s + over, e)
            total = MAX_LEN
            notes.append(f"60 sn sınırı için hazırlık {over:.1f} sn kısaltıldı")
            break
        if s >= climax - 2:
            break
        segs.pop(first)
        total = sum(e - s for s, e in segs)
    if total > MAX_LEN + 0.5:
        raise EditorialError(f"revize: olay 60 sn'ye sığmıyor ({total:.0f} sn)")
    if total < MIN_LEN:
        raise EditorialError(f"ret: olay çok kısa ({total:.1f} sn), uzatılmaz")
    return Plan(segs, teaser, round(hook_t, 2), round(climax, 2), round(payoff, 2), round(total, 2),
                bucket_of(total), cuts, notes)


def to_edit_time(t: float, plan: Plan) -> float | None:
    """Kaynak zamanını kurgu zamanına çevirir (açılış tekrarından sonraki ilk geçiş)."""
    acc = 0.0
    for i, (s, e) in enumerate(plan.segments):
        if s <= t <= e and not (plan.teaser and i == 0):
            return round(acc + t - s, 2)
        acc += e - s
    return None


# ---------------------------------------------------------------- 3. render

def render_plan(src, plan: Plan, channel, out: Path) -> str:
    """Parçaları birleştirip 9:16 yapar. Yalnızca oyunun kendi sesi; parça geçişlerinde kısa ses yumuşatma."""
    from .clip_render import video_filter
    from .render import FPS

    base = max(min(s for s, _ in plan.segments) - 1.0, 0.0)
    span = max(e for _, e in plan.segments) - base + 0.5
    chain, layout = video_filter(src, float(channel.extra.get("fg_aspect", 1.4)))
    n = len(plan.segments)
    parts = [f"[0:v]split={n}" + "".join(f"[vs{i}]" for i in range(n))] if n > 1 else []
    vin = [f"[vs{i}]" for i in range(n)] if n > 1 else ["[0:v]"]
    if src.has_audio:
        parts.append(f"[0:a]asplit={n}" + "".join(f"[as{i}]" for i in range(n)) if n > 1 else "[0:a]anull[as0]")
    for i, (s, e) in enumerate(plan.segments):
        a0, b0, d = s - base, e - base, e - s
        parts.append(f"{vin[i]}trim=start={a0:.3f}:end={b0:.3f},setpts=PTS-STARTPTS[v{i}]")
        if src.has_audio:
            parts.append(f"[as{i}]atrim=start={a0:.3f}:end={b0:.3f},asetpts=PTS-STARTPTS,"
                         f"afade=t=in:st=0:d=0.04,afade=t=out:st={max(d - 0.06, 0):.3f}:d=0.06[a{i}]")
        else:
            parts.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{d:.3f}[a{i}]")
    parts.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vc][ac]")
    total = plan.total
    parts.append(chain.replace("[0:v]", "[vc]", 1))
    parts.append(f"[base]fade=t=in:st=0:d=0.15,fade=t=out:st={max(total - 0.35, 0):.3f}:d=0.35,format=yuv420p[v]")
    parts.append("[ac]aresample=48000,loudnorm=I=-14:TP=-1.5:LRA=11,"
                 f"afade=t=out:st={max(total - 0.5, 0):.3f}:d=0.5[a]")
    out.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg.run(["-ss", f"{base:.3f}", "-t", f"{span:.3f}", "-i", str(src.path.resolve()),
                "-filter_complex", ";".join(parts), "-map", "[v]", "-map", "[a]",
                "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS),
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(out.resolve())])
    return layout


# ---------------------------------------------------------------- 4. inceleme ve puan

WEIGHTS = {"hook": 25, "interest": 25, "pace": 20, "payoff": 15, "av_quality": 10, "title_fit": 5}


def review(video: Path, *, game_label: str, total: float, hook: str, outcome: str, work: Path) -> dict:
    times = frame_times(0, total, step=1.5)
    if total > 2.2:  # ilk 2 saniye ayrıca örneklenir
        times = sorted(set([0.3, 1.0, 1.8] + times))[:24]
    sheets = contact_sheets(video, times, work, "rv")
    if not sheets:
        raise EditorialError("kurgudan kare alınamadı")
    return ask_vision(REVIEW.format(game=game_label, total=total, hook=hook or "?", outcome=outcome or "?"), sheets)


def edit_signals(video: Path, work: Path) -> dict:
    """Kurgunun ölçülebilen sinyalleri: ilk 2 sn hareketi, boş saniye oranı, ses seviyesi, siyah kare."""
    from . import clips

    src = clips.probe_source(clips.Source(video, "", "edit"))
    sc = clips.activity(src, work)
    med = sorted(sc)[len(sc) // 2] if sc else 0
    first = sum(sc[:2]) / max(len(sc[:2]), 1) if sc else 0
    dead = sum(s < DEAD_SCORE for s in sc) / max(len(sc), 1)
    vol = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-af", "volumedetect", "-vn", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    mv = re.search(r"mean_volume:\s*(-?[\d.]+)", vol)
    blk = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-vf", "blackdetect=d=0.8:pix_th=0.08",
                          "-an", "-f", "null", "-"], capture_output=True, text=True).stderr
    return {"duration": round(src.duration, 2), "width": src.width, "height": src.height,
            "first2_activity": round(first, 3), "median_activity": round(med, 3), "dead_ratio": round(dead, 3),
            "mean_volume_db": float(mv.group(1)) if mv else None,
            "black_segments": len(re.findall(r"black_start", blk))}


def score(rev: dict, signals: dict) -> dict:
    """100 puan. Gerekçesi ya da zamanı olmayan puan sayılmaz; ölçülen sinyaller puanı sınırlar."""
    out, total = {}, 0
    raw = rev.get("scores") or {}
    for k, cap in WEIGHTS.items():
        item = raw.get(k) or {}
        pts = max(0, min(int(_num(item.get("points"), 0)), cap))
        reason, t = str(item.get("reason") or "").strip(), str(item.get("t") or "").strip()
        if not reason or not t:
            pts, reason = 0, "gerekçe ya da zaman yok, puan sayılmadı"
        notes = []
        if k == "hook" and signals.get("median_activity") and \
                signals["first2_activity"] < 0.5 * signals["median_activity"] and pts > 12:
            pts = 12
            notes.append("ölçüm: ilk 2 sn hareketi kurgunun ortancasının yarısından az")
        if k == "pace" and signals.get("dead_ratio", 0) > 0.3 and pts > 10:
            pts = 10
            notes.append(f"ölçüm: saniyelerin %{signals['dead_ratio'] * 100:.0f}'i boş")
        out[k] = {"points": pts, "max": cap, "t": t, "reason": reason, "measured": notes}
        total += pts
    band = "onaya sun" if total >= STRONG else "revize et, sonra onaya sun" if total >= REVISE else "yayınlama, yeni kaynak ara"
    return {"total": total, "band": band, "criteria": out}


# ---------------------------------------------------------------- 5. başlıklar ve kapılar

def evidence(data: dict, rev: dict | None, src_title: str) -> str:
    bits = [src_title, data.get("visible_summary", ""), data.get("mode_seen", ""), data.get("outcome", ""),
            " ".join(data.get("characters_seen") or []),
            " ".join(str(e.get("what", "")) + " " + str(e.get("type", "")) for e in data.get("events") or []),
            str((data.get("hook") or {}).get("what", ""))]
    if rev:
        bits += [rev.get("outcome", ""), str((rev.get("strongest_moment") or {}).get("what", ""))]
    return " ".join(str(b) for b in bits).lower()


def clean_title(t: str, ev: str, label: str, *, need_label: bool, max_len: int) -> str | None:
    t = hooks.strip_parts(re.sub(r"#\w+", "", str(t or "")).strip().strip('"')).strip()
    if len(t) < 6:
        return None
    if any(c.lower().replace(" ", "") not in ev.replace(" ", "") for c in hooks.CLAIM_RE.findall(t)):
        return None  # görüntüde doğrulanmayan sayı/iddia
    if need_label and label.lower() not in t.lower():
        t = f"{label} {t}"
    return t[:max_len].rstrip(" |-:,")


def titles(rev: dict, data: dict, label: str, src_title: str) -> dict:
    ev = evidence(data, rev, src_title)
    raw = rev.get("titles") or {}
    return {"seo": clean_title(raw.get("seo"), ev, label, need_label=True, max_len=70),
            "curiosity": clean_title(raw.get("curiosity"), ev, label, need_label=False, max_len=60),
            "community": clean_title(raw.get("community"), ev, label, need_label=False, max_len=60)}


def description_line(rev: dict, data: dict, src_title: str) -> str | None:
    t = re.sub(r"#\w+", "", str(rev.get("description_tr") or "")).strip()
    t = hooks.strip_parts(t)
    if len(t) < 10:
        return None
    ev = evidence(data, rev, src_title)
    if any(c.lower().replace(" ", "") not in ev.replace(" ", "") for c in hooks.CLAIM_RE.findall(t)):
        return None
    return t[:220]


GENERIC_TAGS = {"gameplay", "oyun", "oyun anı", "mobile game", "mobil oyun", "highlights", "clutch", "epic",
                "funny", "komik", "win", "fail", "moment", "shorts", "gaming", "esports", "pro", "1v1"}


def tag_list(rev: dict, data: dict, src_title: str, base: list[str]) -> list[str]:
    """Oyunun sabit etiketleri + incelemenin önerdiği etiketlerden ekranda görünenler (kanıt metninde geçen ya da
    genel oyun kelimesi olanlar). Görüntüde olmayan karakter veya olay etiketi eklenmez."""
    ev = evidence(data, rev, src_title).replace(" ", "")
    out: list[str] = []
    seen: set[str] = set()
    extra = rev.get("tags") or []
    if isinstance(extra, str):  # model bazen listeyi virgüllü tek metin olarak veriyor
        extra = re.split(r"[,;\n]", extra)
    for t in [*base, *extra]:
        t = re.sub(r"[#\n\r]", "", str(t)).strip()[:30]
        k = t.lower()
        if len(t) < 2 or k in seen:
            continue
        if t not in base and k not in GENERIC_TAGS and any(w not in ev for w in k.split()):
            continue
        seen.add(k)
        out.append(t)
    return out[:12]


def gates(*, licence_ok: bool, licence_reason: str, signals: dict, tl: dict, disclaimer: str,
          has_audio: bool) -> dict:
    tech = []
    if not (MIN_LEN - 0.5 <= signals.get("duration", 0) <= MAX_LEN + 0.5):
        tech.append(f"süre {signals.get('duration')} sn")
    if (signals.get("width"), signals.get("height")) != (1080, 1920):
        tech.append(f"çözünürlük {signals.get('width')}x{signals.get('height')}")
    if has_audio and (signals.get("mean_volume_db") is None or signals["mean_volume_db"] < -45):
        tech.append("oyun sesi çok düşük ya da yok")
    if signals.get("black_segments"):
        tech.append("siyah kare var")
    meta = []
    if not all(tl.values()):
        meta.append("doğrulanamayan başlık: " + ", ".join(k for k, v in tl.items() if not v))
    if not disclaimer:
        meta.append("yayıncı notu yok")
    return {
        "licence": {"pass": licence_ok, "reason": licence_reason},
        "technical": {"pass": not tech, "reason": "; ".join(tech) or "1080x1920, ses ve görüntü temiz"},
        "metadata": {"pass": not meta, "reason": "; ".join(meta) or "üç başlık da görüntüdeki olaylara dayanıyor"},
    }


# ---------------------------------------------------------------- 6. Part 1/2 kuralı

def unfinished_ok(p1: dict, remaining: float) -> bool:
    """Kaynağın devamı hiç yoksa ve kurgu yarıda kalıyorsa yalnız 'Part 1' etiketi kullanılabilir."""
    a1 = p1.get("analysis") or {}
    return bool(a1.get("ends_on_tension") and not a1.get("outcome_visible") and remaining < 8
                and (p1.get("score") or {}).get("total", 0) >= REVISE)


def series_ok(p1: dict, p2: dict | None) -> tuple[bool, list[str]]:
    """Seri yalnızca beş koşulun hepsi sağlanırsa (Süleyman, 13.12.2026)."""
    a1 = p1.get("analysis") or {}
    why = []
    if not (a1.get("ends_on_tension") and not a1.get("outcome_visible")):
        why.append("Part 1 gerçek bir merakla bitmiyor")
    if p2 is None:
        why.append("devam görüntüsü yok ya da işlenemedi")
        return False, why
    a2 = p2.get("analysis") or {}
    if not a2.get("continues_previous"):
        why.append("Part 2 aynı anın devamı değil")
    if not a2.get("outcome_visible"):
        why.append("Part 2 beklenen sonucu göstermiyor")
    if not p2.get("video") or (p2.get("score") or {}).get("total", 0) < REVISE:
        why.append("Part 2 hazır ve yeterli kalitede değil")
    if (p1.get("score") or {}).get("total", 0) < REVISE:
        why.append("Part 1 tek başına izlenmeye değer değil")
    return not why, why
