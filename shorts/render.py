"""ffmpeg ile 1080x1920, 30 fps dikey MP4 montajı."""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from . import ffmpeg
from .captions import Overlay, build_ass
from .config import ROOT, Channel
from .tts import SpeechClip, Word
from .visuals import Visual

log = logging.getLogger(__name__)

W, H, FPS = 1080, 1920, 30
SCENE_GAP = 0.18   # sahneler arası nefes payı (sn)
TAIL = 0.9         # son sahneden sonra kalan süre
FONTS = ROOT / "assets" / "fonts"
MUSIC = ROOT / "assets" / "music"
INTERMEDIATE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS), "-an"]


@dataclass
class RenderResult:
    path: Path
    duration: float
    credits: list[str]


def _prep_image(src: Path, dst: Path, rng: random.Random) -> None:
    """Görseli 2x çözünürlükte 9:16 kareye hazırlar (yatay görselde bulanık dolgu)."""
    cw, ch = W * 2, H * 2
    img = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    ratio = img.width / img.height
    if ratio <= 0.72:
        out = ImageOps.fit(img, (cw, ch), Image.LANCZOS)
    else:
        bg = ImageOps.fit(img, (cw // 4, ch // 4), Image.BILINEAR).filter(ImageFilter.GaussianBlur(18))
        bg = ImageEnhance.Brightness(bg.resize((cw, ch), Image.BILINEAR)).enhance(0.55)
        # Yatay görsel: yanlardan kırpıp ekranın ~%62'sini kaplayacak şekilde ortala
        fg_h = int(ch * 0.62)
        fg = ImageOps.fit(img, (cw, fg_h), Image.LANCZOS) if cw / fg_h < ratio else img.resize((cw, int(cw / ratio)), Image.LANCZOS)
        fg_h = fg.height
        bg.paste(fg, (0, int(ch * 0.47 - fg_h / 2)))
        out = bg
    out.save(dst, quality=92)


def _scene_clip(visual: Visual, dur: float, out: Path, idx: int, channel: Channel, rng: random.Random) -> None:
    frames = max(int(round(dur * FPS)), 1)
    shade = "drawbox=x=0:y=0:w=iw:h=ih:color=black@0.22:t=fill" if visual.source != "card" else "null"
    if visual.kind == "video" and visual.path:
        vf = (
            f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},setsar=1,"
            f"eq=saturation=1.08,{shade},format=yuv420p"
        )
        ffmpeg.run(["-stream_loop", "-1", "-i", visual.path, "-t", f"{dur:.3f}", "-vf", vf, *INTERMEDIATE, out])
        return
    if visual.kind == "image" and visual.path:
        prepared = out.with_suffix(".jpg")
        _prep_image(visual.path, prepared, rng)
        if idx % 2 == 0:  # yavaş yakınlaşma
            z = f"1.0+0.12*on/{frames}"
            x, y = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
        else:  # sabit yakınlıkta yukarıdan aşağı kaydırma
            z = "1.12"
            x, y = "iw/2-(iw/zoom/2)", f"(ih-ih/zoom)*on/{frames}"
        vf = (
            f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={W}x{H}:fps={FPS},setsar=1,{shade},format=yuv420p"
        )
        ffmpeg.run(["-loop", "1", "-framerate", str(FPS), "-i", prepared, "-t", f"{dur:.3f}", "-vf", vf, *INTERMEDIATE, out])
        return
    # Renk geçişli arka plan
    pal = channel.palette or ["#0f2027", "#2c5364"]
    c0, c1 = pal[idx % len(pal)], pal[(idx + 1) % len(pal)]
    src = (
        f"gradients=s={W}x{H}:r={FPS}:d={dur:.3f}:c0={c0}:c1={c1}:type=linear:speed=0.012:"
        f"seed={rng.randrange(1 << 30)}"
    )
    vf = f"noise=alls=6:allf=t,vignette=PI/5,format=yuv420p"
    ffmpeg.run(["-f", "lavfi", "-i", src, "-vf", vf, *INTERMEDIATE, out])


def _pick_music(rng: random.Random) -> Path | None:
    if not MUSIC.exists():
        return None
    tracks = [p for p in MUSIC.iterdir() if p.suffix.lower() in {".mp3", ".m4a", ".wav", ".ogg"}]
    return rng.choice(tracks) if tracks else None


def render(
    speech: list[SpeechClip],
    visuals: list[Visual],
    *,
    hook: str,
    channel: Channel,
    work: Path,
    out: Path,
    rng: random.Random | None = None,
) -> RenderResult:
    ffmpeg.require()
    rng = rng or random.Random()
    assert len(speech) == len(visuals)
    durations = []
    for i, sp in enumerate(speech):
        d = sp.duration + SCENE_GAP + (TAIL if i == len(speech) - 1 else 0)
        durations.append(round(d * FPS) / FPS)
    total = sum(durations)

    # 1) Sahne klipleri
    clips = []
    for i, (vis, d) in enumerate(zip(visuals, durations)):
        clip = work / f"clip{i:02d}.mp4"
        try:
            _scene_clip(vis, d, clip, i, channel, rng)
        except ffmpeg.FFmpegError as exc:
            log.warning("Sahne %d görseli işlenemedi, renk geçişine dönülüyor: %s", i + 1, exc)
            _scene_clip(Visual("gradient"), d, clip, i, channel, rng)
        clips.append(clip)
    listing = work / "clips.txt"
    listing.write_text("".join(f"file '{c.name}'\n" for c in clips), encoding="utf-8")
    joined = work / "video_noaudio.mp4"
    ffmpeg.run(["-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", joined])

    # 2) Seslendirme (sahne süresine göre dolgulu) + müzik
    inputs: list = []
    filt = []
    for i, (sp, d) in enumerate(zip(speech, durations)):
        inputs += ["-i", sp.path]
        filt.append(f"[{i}:a]apad=whole_dur={d:.3f},atrim=0:{d:.3f}[s{i}]")
    n = len(speech)
    filt.append("".join(f"[s{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1,loudnorm=I=-14:TP=-1.5:LRA=11[voice]")
    music = _pick_music(rng)
    if music:
        inputs += ["-stream_loop", "-1", "-i", music]
        filt.append(
            f"[{n}:a]atrim=0:{total:.3f},aresample=48000,volume={channel.music_volume},"
            f"afade=t=out:st={max(total - 1.5, 0):.3f}:d=1.5[bg]"
        )
        filt.append("[voice]asplit=2[v1][v2]")
        filt.append("[bg][v2]sidechaincompress=threshold=0.04:ratio=6:attack=20:release=400[duck]")
        filt.append("[v1][duck]amix=inputs=2:duration=first:normalize=0[aout]")
    else:
        filt.append("[voice]anull[aout]")
    voice = work / "audio.m4a"
    ffmpeg.run([*inputs, "-filter_complex", ";".join(filt), "-map", "[aout]", "-t", f"{total:.3f}",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", voice])

    # 3) Altyazı
    words: list[Word] = []
    offset = 0.0
    for sp, d in zip(speech, durations):
        words += [Word(w.text, w.start + offset, w.end + offset) for w in sp.words]
        offset += d
    cta_start = total - durations[-1]
    ass = work / "captions.ass"
    ass.write_text(
        build_ass(words, Overlay(hook, channel.cta_text, cta_start, total, channel.brand_color, channel.language,
                                 # kartın ortasındaki büyük yazıyla çakışmasın
                                 cta_y=1460 if visuals[-1].source == "card" else 780)),
        encoding="utf-8",
    )

    # 4) Son montaj: altyazı + ilerleme çubuğu + ses
    bar = channel.brand_color.lstrip("#")
    vf = (
        f"subtitles={ass.name}:fontsdir={FONTS},"
        f"drawbox=x=0:y=ih-14:w='iw*t/{total:.3f}':h=14:color=0x{bar}@0.95:t=fill"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    import os

    cwd = os.getcwd()
    os.chdir(work)  # subtitles filtresi yol kaçışından kaçınmak için
    try:
        ffmpeg.run([
            "-i", joined.name, "-i", voice.name, "-vf", vf,
            "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-maxrate", "8M", "-bufsize", "16M",
            "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "copy",
            "-movflags", "+faststart", "-t", f"{total:.3f}", str(out.resolve()),
        ])
    finally:
        os.chdir(cwd)
    credits = [v.credit for v in visuals if v.credit]
    return RenderResult(out, ffmpeg.duration(out), credits)
