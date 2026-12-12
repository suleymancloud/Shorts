"""Edinilen videonun gerçekten o oyunun oyun içi görüntüsü olduğunu doğrular.

Lisans uygun olsa da başlık yanıltıcı olabilir (ör. bir sınıf sunumu, oyunun taklidi). Kaynaktan
birkaç kare alınır ve ücretsiz katmandaki bir görsel model (Gemini) ile kontrol edilir. Gerçek insan
yüzü, oyun dışı görüntü ya da başka oyun görülürse aday reddedilir. Model yoksa ya da cevap
vermezse aday bekletilir; doğrulanmamış video onaya sunulmaz.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .llm import LLMUnavailable, available_clients

log = logging.getLogger(__name__)

SYSTEM = ("You check video frames for a gaming Shorts channel. Answer ONLY with JSON. Be strict and literal; "
          "describe only what is visible, never guess events.")
PROMPT = """These {n} frames come from one video titled "{title}" that claims to show the game "{game}".
Return JSON with keys:
"is_in_game_footage": true only if most frames are actual in-game screen footage of {game} (not a menu-only video,
  not a slideshow, not a classroom/presentation, not a fan-made imitation or a different game),
"game_seen": the game you believe is shown or "unknown",
"real_people_visible": true if real human faces or bodies (camera footage, webcam) appear in any frame,
"overlay_text_or_watermark": true if a channel logo, watermark or large added text covers the picture,
"visible_summary": max 12 words describing only what is visible (characters/mode if clearly readable),
"characters_seen": list of character/hero/brawler names you can clearly read or recognise, else [],
"mode_seen": game mode if clearly readable on screen (e.g. "Duo Showdown"), else "",
"notable_moments": list of short English phrases for moments that are clearly visible
  (e.g. "eliminates an enemy", "final showdown starts", "wins the round"); never guess outcomes you can't see,
"ends_mid_action": true if the last frame is in the middle of a fight/jump and the result is not shown,
"hook_title_tr": a catchy Turkish YouTube Shorts title, max 55 characters, that makes viewers curious
  (a question, a surprise word or one emoji is fine) but states ONLY facts visible in the frames: no invented
  kill counts, ranks, "1v5", wins or records unless clearly visible, and never "part", "bölüm" or episode numbers,
"hook_line_tr": one Turkish sentence (max 100 characters) for the first line of the description, same rules,
"confidence": 0..1"""


@dataclass
class Check:
    ok: bool | None          # None: doğrulanamadı → beklet
    reason: str
    data: dict


def sample_frames(video: Path, start: float, length: float, work: Path, n: int = 6) -> list[Path]:
    paths = []
    for i in range(n):
        t = start + length * (i + 0.5) / n
        p = work / f"check_{i}.jpg"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", "scale=640:-2", "-q:v", "5", str(p)], check=False)
        if p.exists():
            paths.append(p)
    return paths


def _parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        log.warning("Görüntü doğrulaması cevabı JSON değil: %r", (text or "")[:200])
        return {}
    return json.loads(m.group(0))


def check_gameplay(video: Path, start: float, length: float, game_label: str, title: str, work: Path) -> Check:
    clients = [c for c in available_clients() if c.name in ("gemini", "custom")]
    if not clients:
        return Check(None, "görüntü doğrulaması için GEMINI_API_KEY yok", {})
    frames = sample_frames(video, start, length, work)
    if not frames:
        return Check(None, "kare alınamadı", {})
    content: list = [{"type": "text", "text": PROMPT.format(n=len(frames), title=title[:120], game=game_label)}]
    for f in frames:
        b64 = base64.b64encode(f.read_bytes()).decode()
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
    for c in clients:
        try:
            data = _parse(c.chat(SYSTEM, content, temperature=0.0, retries=4) or "")
        except (LLMUnavailable, ValueError) as exc:
            log.warning("Görüntü doğrulaması (%s) cevap vermedi: %s", c.name, exc)
            continue
        if not data:
            log.warning("Görüntü doğrulaması (%s) JSON döndürmedi", c.name)
            continue
        if data.get("real_people_visible"):
            return Check(False, "videoda gerçek insanlar görünüyor", data)
        if not data.get("is_in_game_footage"):
            return Check(False, f"oyun içi görüntü değil (görülen: {data.get('game_seen', '?')})", data)
        if float(data.get("confidence") or 0) < 0.6:
            return Check(None, "model emin değil", data)
        return Check(True, "oyun içi görüntü doğrulandı", data)
    return Check(None, "görüntü doğrulaması yapılamadı", {})
