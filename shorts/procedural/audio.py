"""Programatik ses efektleri: çarpışma 'tık'ları ve bitiş akoru. Lisanslı müzik yok, hepsi kodla üretilir."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 44100
PENTA = [261.63, 293.66, 329.63, 392.00, 440.00, 523.25, 587.33, 659.25, 783.99, 880.00]


def blip(freq: float, dur: float = 0.09, gain: float = 0.25) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    env = np.exp(-t * 38) * np.minimum(1, t * 900)
    return (np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(4 * np.pi * freq * t)) * env * gain


def chord(freqs, dur=1.2, gain=0.18) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    env = np.exp(-t * 2.5) * np.minimum(1, t * 60)
    return sum(np.sin(2 * np.pi * f * t) for f in freqs) / len(freqs) * env * gain


def render(events: list[tuple[float, int, float]], total: float, out: Path, *, end_at: float | None = None,
           max_per_frame: int = 4, fps: int = 30) -> Path:
    """events: (zaman sn, nota sırası, şiddet 0-1). Aynı karede en fazla `max_per_frame` tık (göz/kulak yormasın)."""
    buf = np.zeros(int(SR * (total + 1.5)), np.float32)
    per: dict[int, int] = {}
    for t, note, g in events:
        k = int(t * fps)
        if per.get(k, 0) >= max_per_frame:
            continue
        per[k] = per.get(k, 0) + 1
        b = blip(PENTA[note % len(PENTA)] * (2 if note >= len(PENTA) else 1), gain=0.12 + 0.18 * min(1.0, g))
        i = int(t * SR)
        buf[i:i + len(b)] += b[: max(0, len(buf) - i)]
    if end_at is not None:
        c = chord([523.25, 659.25, 783.99])
        i = int(end_at * SR)
        buf[i:i + len(c)] += c[: max(0, len(buf) - i)]
    buf = buf[: int(SR * total)]
    peak = float(np.max(np.abs(buf))) or 1.0
    buf = np.tanh(buf / max(peak, 0.5) * 1.2) * 0.6
    pcm = (buf * 32767).astype("<i2")
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return out
