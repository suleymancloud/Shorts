"""ffmpeg/ffprobe yardımcıları."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from pathlib import Path
from typing import Sequence

log = logging.getLogger(__name__)


class FFmpegError(RuntimeError):
    pass


def require() -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise FFmpegError(f"{tool} bulunamadı. Kurulum: sudo apt-get install ffmpeg")


def run(args: Sequence[str | Path], *, quiet: bool = True) -> None:
    cmd = ["ffmpeg", "-hide_banner", "-y", "-loglevel", "error" if quiet else "info", *map(str, args)]
    log.debug("ffmpeg %s", " ".join(map(str, args)))
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise FFmpegError(f"ffmpeg başarısız ({proc.returncode}):\n{proc.stderr[-2000:]}")


def probe(path: str | Path) -> dict:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise FFmpegError(f"ffprobe başarısız: {proc.stderr[-500:]}")
    return json.loads(proc.stdout)


def duration(path: str | Path) -> float:
    return float(probe(path)["format"]["duration"])
