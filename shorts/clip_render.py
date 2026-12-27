"""Oyun klibini 1080x1920 dikey Shorts'a çevirir."""

from __future__ import annotations

import os
import random
from dataclasses import dataclass
from pathlib import Path

from . import ffmpeg
from .captions import Overlay, build_ass
from .clips import Source
from .config import Channel
from .render import FONTS, FPS, H, W, _pick_music

VERTICAL = 0.75  # bu orandan dar kayıtlar dikey sayılır ve ekranı doldurur


@dataclass
class ClipResult:
    path: Path
    duration: float
    layout: str


FG_Y = 0.45  # yatay kaydın dikey merkezi (ekran yüksekliğine oranla)


def fg_height(src: Source, fg_aspect: float) -> int:
    ratio = src.width / src.height if src.height else 16 / 9
    if ratio <= VERTICAL:
        return H
    aspect = min(fg_aspect, ratio) if fg_aspect > 0 else ratio
    return int(round(W / aspect / 2)) * 2


def video_filter(src: Source, fg_aspect: float, *, fg_y: float = FG_Y) -> tuple[str, str]:
    """Kaynağı 9:16 tuvale yerleştiren filtre zinciri ve düzen adı."""
    ratio = src.width / src.height if src.height else 16 / 9
    base = f"fps={FPS},setsar=1"
    if ratio <= VERTICAL:
        return f"[0:v]{base},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}[base]", "dikey"
    # Yatay oyun kaydı: yanlardan hafif kırpılmış görüntü ortada, arkada bulanık kopyası
    aspect = min(fg_aspect, ratio) if fg_aspect > 0 else ratio
    fg_h = fg_height(src, fg_aspect)
    y = int(H * fg_y - fg_h / 2)
    chain = (
        f"[0:v]{base},split=2[a][b];"
        f"[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,gblur=sigma=10,"
        f"scale={W}:{H},eq=brightness=-0.12:saturation=1.1[bg];"
        f"[b]crop='min(iw,ih*{aspect:.4f})':ih,scale={W}:{fg_h}[fg];"
        f"[bg][fg]overlay=0:{y}[base]"
    )
    return chain, "yatay"


def render_clip(
    src: Source,
    start: float,
    length: float,
    *,
    hook: str,
    tag: str,
    channel: Channel,
    work: Path,
    out: Path,
    rng: random.Random | None = None,
) -> ClipResult:
    ffmpeg.require()
    rng = rng or random.Random()
    fg_aspect = float(channel.extra.get("fg_aspect", 1.4))
    chain, layout = video_filter(src, fg_aspect)
    total = float(length)

    cta = channel.cta_text
    # Shorts arayüzü ekranın alt ~%22'sini kapatır: etiket ve çağrı onun üstünde kalır
    fh = fg_height(src, fg_aspect)
    tag_y = min(int(H * FG_Y + fh / 2) + 60, 1330) if fh < H else 1330
    ass = work / "clip.ass"
    ass.write_text(
        build_ass([], Overlay(hook, cta, max(total - 3.0, 0), total, channel.brand_color, channel.language,
                              tag=tag, tag_y=tag_y, cta_y=1440)),
        encoding="utf-8",
    )
    bar = channel.brand_color.lstrip("#")
    fade_out = max(total - 0.35, 0)
    vchain = (
        f"{chain};[base]subtitles={ass.name}:fontsdir={FONTS},"
        f"drawbox=x=0:y=ih-14:w='iw*t/{total:.3f}':h=14:color=0x{bar}@0.95:t=fill,"
        f"fade=t=in:st=0:d=0.25,fade=t=out:st={fade_out:.3f}:d=0.35,format=yuv420p[v]"
    )
    inputs: list = ["-ss", f"{start:.3f}", "-t", f"{total:.3f}", "-i", str(src.path.resolve())]
    music = _pick_music(rng) if channel.extra.get("clip_music") else None
    afilt = []
    if src.has_audio:
        afilt.append(f"[0:a]aresample=48000,loudnorm=I=-14:TP=-1.5:LRA=11,"
                     f"afade=t=in:st=0:d=0.2,afade=t=out:st={max(total - 0.6, 0):.3f}:d=0.6[game]")
    else:
        afilt.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{total:.3f}[game]")
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
        afilt.append(f"[1:a]atrim=0:{total:.3f},aresample=48000,volume={channel.music_volume},"
                     f"afade=t=out:st={max(total - 1.5, 0):.3f}:d=1.5[bg]")
        afilt.append("[game][bg]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        afilt.append("[game]anull[a]")

    out.parent.mkdir(parents=True, exist_ok=True)
    cwd = os.getcwd()
    os.chdir(work)  # subtitles filtresinde yol kaçışından kaçınmak için
    try:
        ffmpeg.run([
            *inputs, "-filter_complex", vchain + ";" + ";".join(afilt),
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-maxrate", "10M", "-bufsize", "20M",
            "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", str(FPS),
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-movflags", "+faststart", "-t", f"{total:.3f}", str(out.resolve()),
        ])
    finally:
        os.chdir(cwd)
    return ClipResult(out, ffmpeg.duration(out), layout)
