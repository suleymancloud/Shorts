"""Seslendirme: sahne başına ses dosyası + kelime zamanlamaları.

Motorlar (sırayla denenir, TTS_ENGINES ile değiştirilebilir):
  edge   -> Microsoft Edge nöral sesleri (ücretsiz, anahtar gerekmez, kelime zamanlaması verir)
  gtts   -> Google Translate TTS (ücretsiz, yedek; zamanlama tahmini)
  silent -> sessiz ses (yalnızca test/çevrimdışı deneme için)
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import ffmpeg
from .config import env

log = logging.getLogger(__name__)

TICKS = 10_000_000  # edge-tts zaman birimi: 100 ns


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class SpeechClip:
    path: Path               # 48 kHz stereo WAV
    duration: float
    words: list[Word] = field(default_factory=list)
    engine: str = ""


class TTSError(RuntimeError):
    pass


def tokens(text: str) -> list[str]:
    return [t for t in re.split(r"\s+", text.strip()) if t]


def spread_words(text: str, start: float, end: float) -> list[Word]:
    """Zamanlama bilinmiyorsa kelimeleri harf sayısına göre süreye yayar."""
    toks = tokens(text)
    if not toks:
        return []
    weights = [max(len(re.sub(r"\W", "", t)), 1) + 1.5 for t in toks]
    total = sum(weights)
    span = max(end - start, 0.1)
    out: list[Word] = []
    t = start
    for tok, w in zip(toks, weights):
        d = span * w / total
        out.append(Word(tok, t, t + d))
        t += d
    return out


def align(text: str, boundaries: list[Word], audio_end: float) -> list[Word]:
    """Edge-tts kelime sınırlarını orijinal (noktalamalı) kelimelere eşler."""
    toks = tokens(text)
    if not boundaries:
        return spread_words(text, 0.05, audio_end - 0.05)
    if len(boundaries) == len(toks):
        return [Word(tok, b.start, b.end) for tok, b in zip(toks, boundaries)]
    # Sayılar tutmuyorsa: konuşma aralığına orantılı yay.
    return spread_words(text, boundaries[0].start, boundaries[-1].end)


def _to_wav(src: Path, dst: Path, tempo: float = 1.0) -> None:
    af = ["aresample=48000", "aformat=sample_fmts=s16:channel_layouts=stereo"]
    if abs(tempo - 1.0) > 1e-3:
        af.insert(0, f"atempo={tempo:.3f}")
    ffmpeg.run(["-i", src, "-af", ",".join(af), dst])


async def _edge_async(text: str, voice: str, rate: str, mp3: Path) -> list[Word]:
    import edge_tts

    try:
        comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    except TypeError:  # eski edge-tts sürümleri
        comm = edge_tts.Communicate(text, voice, rate=rate)
    words: list[Word] = []
    with mp3.open("wb") as fh:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                fh.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / TICKS
                words.append(Word(chunk["text"], s, s + chunk["duration"] / TICKS))
    if mp3.stat().st_size == 0:
        raise TTSError("edge-tts boş ses döndürdü")
    return words


def synth_edge(text: str, out: Path, voice: str, rate: str) -> SpeechClip:
    mp3 = out.with_suffix(".edge.mp3")
    boundaries = asyncio.run(_edge_async(text, voice, rate, mp3))
    _to_wav(mp3, out)
    dur = ffmpeg.duration(out)
    return SpeechClip(out, dur, align(text, boundaries, dur), "edge")


def synth_gtts(text: str, out: Path, lang: str) -> SpeechClip:
    from gtts import gTTS

    mp3 = out.with_suffix(".gtts.mp3")
    gTTS(text=text, lang=lang).save(str(mp3))
    _to_wav(mp3, out, tempo=1.15)
    dur = ffmpeg.duration(out)
    return SpeechClip(out, dur, spread_words(text, 0.1, dur - 0.15), "gtts")


def synth_silent(text: str, out: Path) -> SpeechClip:
    dur = max(1.2, len(tokens(text)) / 2.7)
    ffmpeg.run(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{dur:.3f}", "-c:a", "pcm_s16le", out])
    return SpeechClip(out, dur, spread_words(text, 0.05, dur - 0.05), "silent")


def synthesize(text: str, out: Path, *, voice: str, rate: str, lang: str) -> SpeechClip:
    engines = [e.strip() for e in (env("TTS_ENGINES", "edge,gtts") or "").split(",") if e.strip()]
    errors = []
    for engine in engines:
        try:
            if engine == "edge":
                return synth_edge(text, out, voice, rate)
            if engine == "gtts":
                return synth_gtts(text, out, lang)
            if engine == "silent":
                return synth_silent(text, out)
            errors.append(f"bilinmeyen motor {engine}")
        except Exception as exc:  # noqa: BLE001
            log.warning("TTS motoru %s başarısız: %s", engine, exc)
            errors.append(f"{engine}: {exc}")
    raise TTSError("Hiçbir TTS motoru çalışmadı: " + " | ".join(errors))
