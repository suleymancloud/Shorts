"""Sahne görselleri: Pexels stok video, Wikimedia Commons fotoğrafı, yerel marka görselleri
ya da (hiçbiri yoksa) üretilmiş renk geçişli arka plan.

Pexels için ücretsiz PEXELS_API_KEY gerekir. Wikimedia ve yerel görseller anahtarsız çalışır.
Wikimedia görsellerinin lisans/yazar bilgisi video açıklamasına otomatik eklenir.
"""

from __future__ import annotations

import html
import logging
import random
import re
from dataclasses import dataclass
from pathlib import Path

import requests

from .config import Channel, env
from .script import Scene

log = logging.getLogger(__name__)

UA = env("HTTP_USER_AGENT", "shorts-pipeline/0.1 (automated YouTube Shorts renderer; python-requests)")
WIKI_API = "https://commons.wikimedia.org/w/api.php"
PEXELS_API = "https://api.pexels.com/videos/search"
OK_LICENSE = re.compile(r"^(cc0|public domain|pd\b|cc[- ]by(-sa)?[- ]\d)", re.I)
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp"}
VID_EXT = {".mp4", ".mov", ".webm"}


@dataclass
class Visual:
    kind: str                 # video | image | gradient
    path: Path | None = None
    credit: str = ""          # açıklamaya eklenecek atıf
    source: str = ""
    key: str = ""             # aynı videoda tekrar kullanmamak için


def _get(url: str, **kw) -> requests.Response:
    headers = kw.pop("headers", {})
    headers.setdefault("User-Agent", UA)
    r = requests.get(url, headers=headers, timeout=kw.pop("timeout", 30), **kw)
    r.raise_for_status()
    return r


def _download(url: str, dest: Path, headers: dict | None = None) -> Path:
    with requests.get(url, headers={"User-Agent": UA, **(headers or {})}, timeout=90, stream=True) as r:
        r.raise_for_status()
        with dest.open("wb") as fh:
            for chunk in r.iter_content(1 << 16):
                fh.write(chunk)
    if dest.stat().st_size < 10_000:
        raise RuntimeError(f"İndirilen dosya çok küçük: {url}")
    return dest


def _strip_html(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


# ---------------------------------------------------------------- Wikimedia
def wikimedia_candidates(query: str, limit: int = 20) -> list[dict]:
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"{query} filetype:bitmap",
        "gsrnamespace": 6,
        "gsrlimit": limit,
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiurlwidth": 1440,
    }
    data = _get(WIKI_API, params=params).json()
    pages = sorted((data.get("query", {}).get("pages") or {}).values(), key=lambda p: p.get("index", 0))
    out = []
    for p in pages:
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        lic = _strip_html((meta.get("LicenseShortName") or {}).get("value", ""))
        if not OK_LICENSE.search(lic):
            continue
        if info.get("mime") not in ("image/jpeg", "image/png"):
            continue
        if min(info.get("width", 0), info.get("height", 0)) < 700:
            continue
        artist = _strip_html((meta.get("Artist") or {}).get("value", ""))[:80] or "Wikimedia Commons"
        out.append(
            {
                "url": info.get("thumburl") or info.get("url"),
                "credit": f"{p.get('title', '').replace('File:', '')} — {artist} ({lic}), {info.get('descriptionurl', '')}",
                "key": p.get("title", ""),
            }
        )
    return out


def from_wikimedia(scene: Scene, channel: Channel, work: Path, used: set[str], idx: int) -> Visual | None:
    base = scene.image_query.strip()
    loc = channel.location_hint.strip()
    short = " ".join(base.split()[:1])
    queries = [q for q in (base, f"{base} {loc}".strip(), f"{short} {loc}".strip() if short and short != loc else "") if q]
    for q in dict.fromkeys(queries):
        for cand in wikimedia_candidates(q):
            if cand["key"] in used:
                continue
            dest = work / f"scene{idx:02d}_wiki{Path(cand['url']).suffix.split('?')[0] or '.jpg'}"
            try:
                _download(cand["url"], dest)
            except Exception as exc:  # noqa: BLE001
                log.debug("Wikimedia indirme hatası: %s", exc)
                continue
            return Visual("image", dest, cand["credit"], "wikimedia", cand["key"])
    return None


# ---------------------------------------------------------------- Pexels
def from_pexels(scene: Scene, channel: Channel, work: Path, used: set[str], idx: int) -> Visual | None:
    key = env("PEXELS_API_KEY")
    if not key or not scene.stock_query:
        return None
    r = _get(
        PEXELS_API,
        params={"query": scene.stock_query, "orientation": "portrait", "size": "medium", "per_page": 15},
        headers={"Authorization": key},
    )
    for video in r.json().get("videos", []):
        vkey = f"pexels:{video.get('id')}"
        if vkey in used or video.get("duration", 0) < 4:
            continue
        files = [
            f for f in video.get("video_files", [])
            if f.get("height") and f.get("width") and f["height"] > f["width"] and f["height"] >= 1280
        ]
        if not files:
            continue
        best = min(files, key=lambda f: f["height"])
        dest = work / f"scene{idx:02d}_pexels.mp4"
        try:
            _download(best["link"], dest)
        except Exception as exc:  # noqa: BLE001
            log.debug("Pexels indirme hatası: %s", exc)
            continue
        user = (video.get("user") or {}).get("name", "Pexels")
        return Visual("video", dest, f"Video: {user} / Pexels", "pexels", vkey)
    return None


# ---------------------------------------------------------------- Yerel
def from_local(scene: Scene, channel: Channel, work: Path, used: set[str], idx: int) -> Visual | None:
    folder = channel.brand_path
    if not folder.exists():
        return None
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in IMG_EXT | VID_EXT)
    words = set(re.findall(r"\w+", (scene.image_query + " " + scene.stock_query).lower()))
    scored = sorted(files, key=lambda p: -len(words & set(re.findall(r"\w+", p.stem.lower()))))
    for p in scored:
        if str(p) in used:
            continue
        kind = "video" if p.suffix.lower() in VID_EXT else "image"
        return Visual(kind, p, "", "local", str(p))
    return None


# ---------------------------------------------------------------- Kart
FONT_BLACK = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "InterDisplay-Black.otf"
FONT_BOLD = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "InterDisplay-Bold.otf"


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _fit_lines(draw, text: str, font_path: Path, max_w: int, start: int, min_size: int):
    from PIL import ImageFont

    words = text.split()
    size = start
    while size >= min_size:
        font = ImageFont.truetype(str(font_path), size)
        for n_lines in (1, 2, 3):
            if n_lines > len(words):
                break
            per = -(-len(words) // n_lines)
            lines = [" ".join(words[i:i + per]) for i in range(0, len(words), per)]
            if all(draw.textlength(ln, font=font) <= max_w for ln in lines):
                return font, lines
        size -= 16
    from PIL import ImageFont as F

    return F.truetype(str(font_path), min_size), [text]


def make_card(path: Path, keyword: str, *, label: str, palette: list[str], accent: str,
              idx: int, rng: random.Random, lang: str = "tr", size: tuple[int, int] = (2160, 3840)) -> Path:
    """Oyunun renklerinde, ortasında büyük anahtar kelime olan sahne kartı (2x çözünürlük)."""
    from PIL import Image, ImageDraw, ImageFilter

    from .captions import tr_upper

    w, h = size
    pal = [_hex(c) for c in (palette or ["#141E30", "#243B55"])]
    c0, c1 = pal[idx % len(pal)], pal[(idx + 1) % len(pal)]
    small = Image.new("RGB", (2, 2))
    small.putdata([c0, c1, c1, c0] if idx % 2 else [c0, c0, c1, c1])
    img = small.resize((w, h), Image.BILINEAR)
    draw = ImageDraw.Draw(img, "RGBA")
    # Çapraz şeritler ve rastgele ışık lekeleri: her kart biraz farklı görünsün
    step = 260
    for x in range(-h, w + h, step):
        draw.polygon([(x, 0), (x + 90, 0), (x + 90 + h // 2, h), (x + h // 2, h)], fill=(255, 255, 255, 12))
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    ac = _hex(accent)
    # Anahtar kelimenin arkasında güçlü bir ışık, köşelerde rastgele lekeler
    gd.ellipse([w * 0.1, h * 0.22, w * 0.9, h * 0.52], fill=(*ac, 110))
    for _ in range(2):
        r = rng.randint(600, 1100)
        cx, cy = rng.choice([0, w]) + rng.randint(-300, 300), rng.randint(int(h * 0.55), h)
        gd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*ac, 70))
    glow = glow.filter(ImageFilter.GaussianBlur(240))
    img = Image.alpha_composite(img.convert("RGBA"), glow)
    draw = ImageDraw.Draw(img)
    cy = int(h * 0.37)
    if keyword:
        text = tr_upper(keyword, lang)
        font, lines = _fit_lines(draw, text, FONT_BLACK, int(w * 0.86), 330, 150)
        lh = int(font.size * 1.08)
        y = cy - lh * len(lines) // 2
        for ln in lines:
            tw = draw.textlength(ln, font=font)
            x = (w - tw) / 2
            draw.text((x + 18, y + 22), ln, font=font, fill=(0, 0, 0, 150))
            draw.text((x, y), ln, font=font, fill=(255, 255, 255), stroke_width=14, stroke_fill=(0, 0, 0))
            y += lh
        top = cy - lh * len(lines) // 2
        bar_w = min(max(draw.textlength(lines[-1], font=font) * 0.5, 500), w * 0.6)
        draw.rounded_rectangle([(w - bar_w) / 2, y + 30, (w + bar_w) / 2, y + 30 + 34], radius=17, fill=ac)
    else:
        top = cy
    if label:
        from PIL import ImageFont

        lf = ImageFont.truetype(str(FONT_BOLD), 92)
        lt = tr_upper(label, lang)
        tw = draw.textlength(lt, font=lf)
        px, py = 56, 26
        bx0, by1 = (w - tw) / 2 - px, top - 70
        by0 = by1 - 92 - 2 * py
        draw.rounded_rectangle([bx0, by0, bx0 + tw + 2 * px, by1], radius=50, fill=ac)
        draw.text(((w - tw) / 2, by0 + py - 8), lt, font=lf, fill=(10, 10, 10))
    img.convert("RGB").save(path, quality=92)
    return path


def from_card(scene: Scene, channel: Channel, work: Path, used: set[str], idx: int, game: str | None = None) -> Visual:
    g = (channel.games or {}).get(game or "") or {}
    dest = work / f"scene{idx:02d}_card.jpg"
    make_card(dest, scene.keyword, label=g.get("label", ""), palette=g.get("palette") or channel.palette,
              accent=g.get("accent", channel.brand_color), idx=idx, rng=random.Random(f"{scene.text}{idx}"),
              lang=channel.language)
    return Visual("image", dest, "", "card", f"card{idx}")


SOURCES = {"wikimedia": from_wikimedia, "pexels": from_pexels, "local": from_local, "card": from_card}


def _try_sources(names, scene, channel, work, used, dead, idx, game=None) -> Visual | None:
    for name in names:
        fn = SOURCES.get(name)
        if not fn or name in dead:
            continue
        try:
            found = fn(scene, channel, work, used, idx, **({"game": game} if name == "card" else {}))
        except requests.ConnectionError as exc:
            log.warning("%s kaynağına ulaşılamıyor, bu video için atlanıyor: %s", name, str(exc)[:160])
            dead.add(name)
            continue
        except Exception as exc:  # noqa: BLE001
            log.warning("%s görsel kaynağı hata verdi (sahne %d): %s", name, idx + 1, str(exc)[:160])
            continue
        if found:
            return found
    return None


def pick_visuals(scenes: list[Scene], channel: Channel, work: Path, rng: random.Random,
                 game: str | None = None) -> list[Visual]:
    used: set[str] = set()
    dead: set[str] = set()  # ağ hatası veren kaynakları bu videoda tekrar deneme
    visuals: list[Visual] = []
    order = [s for s in channel.visual_sources if s != "gradient"]
    for idx, scene in enumerate(scenes):
        last = idx == len(scenes) - 1
        chosen: Visual | None = None
        # Son sahne (çağrı): önce uygulama ekran görüntüleri, yoksa ilk sahnenin görseli
        # (Shorts başa sardığında akış kesintisiz görünür), o da yoksa normal arama.
        attempts = [["local"] if "local" in order else [], "reuse", order] if last else [order]
        for names in attempts:
            if names == "reuse":
                if visuals and visuals[0].kind != "gradient" and visuals[0].source != "card":
                    f = visuals[0]
                    chosen = Visual(f.kind, f.path, "", f.source, f.key + "#end")
                    break
                continue
            chosen = _try_sources(names, scene, channel, work, used, dead, idx, game)
            if chosen:
                break
        if not chosen:
            chosen = Visual("gradient", None, "", "gradient", f"gradient{idx}")
        used.add(chosen.key)
        log.info("Sahne %d görseli: %s", idx + 1, chosen.source)
        visuals.append(chosen)
    return visuals
