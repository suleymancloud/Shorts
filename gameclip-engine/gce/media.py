"""ffprobe / ffmpeg wrappers. Measurement only, no conclusions."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"

VIDEO_SUFFIXES = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi"}


class MediaError(RuntimeError):
    pass


@dataclass
class Probe:
    duration_s: float
    width: int
    height: int
    fps: float
    has_audio: bool
    container: str
    video_codec: str
    audio_codec: str | None
    bitrate: int | None

    @property
    def is_vertical(self) -> bool:
        return self.height >= self.width


def _run(cmd: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def sha256_file(path: str | Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def probe(path: str | Path) -> Probe:
    p = _run([FFPROBE, "-v", "error", "-print_format", "json",
              "-show_format", "-show_streams", str(path)])
    if p.returncode != 0:
        raise MediaError(f"ffprobe failed: {p.stderr.strip()[:300]}")
    data = json.loads(p.stdout or "{}")
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise MediaError("no video stream in file")
    fmt = data.get("format") or {}

    def _fps(raw: str | None) -> float:
        if not raw or "/" not in raw:
            return 0.0
        num, den = raw.split("/", 1)
        try:
            return round(float(num) / float(den), 3) if float(den) else 0.0
        except ValueError:
            return 0.0

    duration = float(fmt.get("duration") or video.get("duration") or 0.0)
    return Probe(
        duration_s=duration,
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        fps=_fps(video.get("avg_frame_rate") or video.get("r_frame_rate")),
        has_audio=audio is not None,
        container=(fmt.get("format_name") or "").split(",")[0],
        video_codec=video.get("codec_name") or "",
        audio_codec=(audio or {}).get("codec_name"),
        bitrate=int(fmt["bit_rate"]) if fmt.get("bit_rate") else None,
    )


def decode_check(path: str | Path, seconds: float = 8.0) -> tuple[bool, str]:
    """Actually decode a slice. A file that probes but will not decode is broken."""
    p = _run([FFMPEG, "-v", "error", "-xerror", "-t", str(seconds),
              "-i", str(path), "-f", "null", "-"], timeout=180)
    if p.returncode != 0:
        return False, (p.stderr or "decode failed").strip()[:300]
    return True, "decoded first %.0fs without error" % seconds


def audio_energy(path: str | Path, start: float, duration: float) -> float:
    """Mean volume in dBFS for a window; -91 when silent. A signal, not a verdict."""
    p = _run([FFMPEG, "-v", "info", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}",
              "-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"],
             timeout=120)
    for line in (p.stderr or "").splitlines():
        if "mean_volume:" in line:
            try:
                return float(line.split("mean_volume:")[1].split("dB")[0].strip())
            except (IndexError, ValueError):
                break
    return -91.0


def extract_frame(src: str | Path, at: float, dest: str | Path,
                  width: int | None = None) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    scale = ["-vf", f"scale={width}:-2"] if width else []
    p = _run([FFMPEG, "-y", "-v", "error", "-ss", f"{at:.3f}", "-i", str(src),
              "-frames:v", "1", *scale, str(dest)], timeout=120)
    if p.returncode != 0 or not dest.is_file():
        raise MediaError(f"frame extraction failed at {at}s: {p.stderr.strip()[:200]}")
    return dest
