"""Neon çizim: siyah zemin, ışık izi tamponu, parıltı, metin. Dünya koordinatı her zaman 1080x1920."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..config import ROOT

W, H = 1080, 1920
PURPLE = (186, 92, 255)
TEAL = (48, 226, 216)
GREEN = (96, 255, 150)
PINK = (255, 92, 196)
YELLOW = (255, 220, 90)
BLUE = (80, 150, 255)
WHITE = (235, 240, 250)
DIM = (120, 130, 150)
PALETTE = [PURPLE, TEAL, GREEN, PINK, YELLOW, BLUE]
NAMES = {PURPLE: "PURPLE", TEAL: "TEAL", GREEN: "GREEN", PINK: "PINK", YELLOW: "YELLOW", BLUE: "BLUE"}

_FONT_DIR = ROOT / "assets" / "fonts"


def font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    name = "InterDisplay-Black.otf" if bold else "InterDisplay-Bold.otf"
    return ImageFont.truetype(str(_FONT_DIR / name), size)


def lerp_color(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(t: float):
    """Mor → turkuaz → yeşil."""
    t = max(0.0, min(1.0, t))
    return lerp_color(PURPLE, TEAL, t * 2) if t < 0.5 else lerp_color(TEAL, GREEN, (t - 0.5) * 2)


class Canvas:
    """Kare kare çizer. scale=0.5 önizleme (540x960), 1.0 yüksek çözünürlük (1080x1920)."""

    def __init__(self, scale: float = 0.5, trail_decay: float = 0.965, trail_gain: float = 0.55,
                 glow: float = 0.9):
        self.s = scale
        self.w, self.h = int(W * scale) // 2 * 2, int(H * scale) // 2 * 2
        self.trail = np.zeros((self.h, self.w, 3), np.float32)
        self.decay, self.gain, self.glow = trail_decay, trail_gain, glow
        self._fonts: dict = {}

    def _f(self, size, bold=True):
        k = (int(size * self.s), bold)
        if k not in self._fonts:
            self._fonts[k] = font(max(8, k[0]), bold)
        return self._fonts[k]

    def p(self, x, y):
        return (x * self.s, y * self.s)

    def begin(self):
        self.em = Image.new("RGB", (self.w, self.h))
        self.tr = Image.new("RGB", (self.w, self.h))
        self.de = ImageDraw.Draw(self.em)
        self.dt = ImageDraw.Draw(self.tr)
        self.texts: list = []

    # --- çizim (dünya koordinatı)
    def line(self, a, b, color, width=4, trail=False):
        d = self.dt if trail else self.de
        d.line([self.p(*a), self.p(*b)], fill=color, width=max(1, round(width * self.s)))

    def poly(self, pts, color, width=4, close=True, trail=False):
        pts = [self.p(*q) for q in pts]
        if close:
            pts = pts + pts[:1]
        (self.dt if trail else self.de).line(pts, fill=color, width=max(1, round(width * self.s)), joint="curve")

    def dot(self, c, r, color, trail=False):
        x, y = self.p(*c)
        rr = max(1.0, r * self.s)
        (self.dt if trail else self.de).ellipse([x - rr, y - rr, x + rr, y + rr], fill=color)

    def ring(self, c, r, color, width=3):
        x, y = self.p(*c)
        rr = r * self.s
        self.de.ellipse([x - rr, y - rr, x + rr, y + rr], outline=color, width=max(1, round(width * self.s)))

    def text(self, xy, s, size, color=WHITE, bold=True, anchor="mm", alpha=1.0):
        self.texts.append((xy, s, size, color, bold, anchor, alpha))

    def end(self) -> bytes:
        tr = np.asarray(self.tr, np.float32)
        self.trail *= self.decay
        self.trail += tr * self.gain
        np.minimum(self.trail, 255, out=self.trail)
        em = np.asarray(self.em, np.float32)
        small = self.em.resize((self.w // 4, self.h // 4), Image.BILINEAR).filter(ImageFilter.GaussianBlur(3))
        glow = np.asarray(small.resize((self.w, self.h), Image.BILINEAR), np.float32)
        out = self.trail + em + glow * self.glow * 1.6
        img = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
        if self.texts:
            d = ImageDraw.Draw(img)
            for (x, y), s, size, color, bold, anchor, alpha in self.texts:
                col = tuple(int(c * alpha) for c in color)
                d.text(self.p(x, y), s, font=self._f(size, bold), fill=col, anchor=anchor)
        self.last = img
        return img.tobytes()


def arc_points(c, r, a0, a1, n=48):
    return [(c[0] + r * math.cos(a0 + (a1 - a0) * i / n), c[1] + r * math.sin(a0 + (a1 - a0) * i / n))
            for i in range(n + 1)]


def regular_polygon(c, r, n, rot=0.0):
    return [(c[0] + r * math.cos(rot + 2 * math.pi * i / n), c[1] + r * math.sin(rot + 2 * math.pi * i / n))
            for i in range(n)]
