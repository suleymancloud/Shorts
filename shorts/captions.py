"""Kelime kelime vurgulu altyazı (ASS) üretimi."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .tts import Word

W, H = 1080, 1920


# Türkçe metinde geçen İngilizce özel adlar: "Mobile" -> "MOBILE" (MOBİLE değil)
LATIN_NAMES = ("mobile", "legends", "bang", "brawl", "stars", "roblox", "obby", "gem", "grab",
               "showdown", "ball", "lord", "tycoon", "supercell", "moonton")


def _upper_word(w: str, lang: str) -> str:
    if re.fullmatch(r"\d+v\d+\W*", w, re.I):  # 1v5 gibi oyuncu yazımı olduğu gibi kalır
        return w.lower()
    if lang.startswith(("tr", "az")) and not w.lower().startswith(LATIN_NAMES):
        w = w.replace("i", "İ").replace("ı", "I")
    return w.upper()


def tr_upper(s: str, lang: str = "tr") -> str:
    return re.sub(r"\S+", lambda m: _upper_word(m.group(0), lang), s)


def ass_time(t: float) -> str:
    t = max(t, 0.0)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def ass_color(hex_rgb: str, alpha: int = 0) -> str:
    h = hex_rgb.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def escape(s: str) -> str:
    return s.replace("\\", "").replace("{", "(").replace("}", ")")


def chunk_words(words: list[Word], max_words: int = 3, max_chars: int = 18) -> list[list[Word]]:
    chunks: list[list[Word]] = []
    cur: list[Word] = []
    for w in words:
        length = sum(len(x.text) + 1 for x in cur) + len(w.text)
        if cur and (len(cur) >= max_words or length > max_chars):
            chunks.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?…:;,]$", w.text):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return chunks


@dataclass
class Overlay:
    hook: str
    cta: str
    cta_start: float
    total: float
    brand_color: str = "#FFD400"
    lang: str = "tr"
    font: str = "Inter Display Black"
    tag: str = ""        # videonun altında sabit küçük etiket (örn. oyun adı)
    cta_y: int = 780     # çağrı kutusunun dikey konumu
    tag_y: int = 1490    # etiketin dikey konumu


HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,8,3,5,60,60,0,1
Style: Hook,{font},66,&H00FFFFFF,&H00FFFFFF,&H50000000,&H00000000,-1,0,0,0,100,100,0,0,3,20,0,8,80,80,170,1
Style: CTA,{font},74,&H00000000,&H00000000,{cta_box},&H00000000,-1,0,0,0,100,100,0,0,3,24,0,5,80,80,0,1
Style: Tag,{font},50,{cta_box},{cta_box},&H00000000,&H64000000,-1,0,0,0,100,100,2,0,1,6,2,5,60,60,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def build_ass(words: list[Word], ov: Overlay) -> str:
    hi = ass_color(ov.brand_color)
    lines = [HEADER.format(W=W, H=H, font=ov.font, cta_box=ass_color(ov.brand_color))]
    # Üst kanca metni: tüm video boyunca, ilk 0.4 sn'de belirerek
    if ov.hook:
        hook = escape(tr_upper(ov.hook, ov.lang))
        lines.append(f"Dialogue: 2,{ass_time(0)},{ass_time(ov.total)},Hook,,0,0,0,,{{\\fad(250,0)}}{hook}")
    if ov.tag:
        tag = escape(tr_upper(ov.tag, ov.lang))
        lines.append(f"Dialogue: 2,{ass_time(0)},{ass_time(ov.total)},Tag,,0,0,0,,{{\\an5\\pos({W // 2},{ov.tag_y})}}{tag}")
    # Kelime kelime altyazı
    chunks = chunk_words(words)
    for ci, chunk in enumerate(chunks):
        chunk_end = chunk[-1].end + 0.25
        if ci + 1 < len(chunks):  # bir sonraki parça başlamadan kapan (üst üste binmesin)
            chunk_end = min(chunk_end, chunks[ci + 1][0].start)
        for i, w in enumerate(chunk):
            start = w.start
            end = chunk[i + 1].start if i + 1 < len(chunk) else chunk_end
            if end - start < 0.04:
                continue
            parts = []
            for j, x in enumerate(chunk):
                txt = escape(tr_upper(x.text, ov.lang))
                if j == i:
                    parts.append(f"{{\\c{hi}&\\fscx112\\fscy112}}{txt}{{\\c&H00FFFFFF&\\fscx100\\fscy100}}")
                else:
                    parts.append(txt)
            text = " ".join(parts)
            lines.append(
                f"Dialogue: 1,{ass_time(start)},{ass_time(end)},Caption,,0,0,0,,{{\\an5\\pos({W // 2},1230)}}{text}"
            )
    # Son sahnede harekete geçirici çağrı kutusu
    if ov.cta:
        cta = escape(tr_upper(ov.cta, ov.lang))
        lines.append(
            f"Dialogue: 3,{ass_time(ov.cta_start)},{ass_time(ov.total)},CTA,,0,0,0,,"
            f"{{\\an5\\pos({W // 2},{ov.cta_y})\\fad(200,0)\\t(0,250,\\fscx106\\fscy106)}}{cta}"
        )
    return "\n".join(lines) + "\n"
