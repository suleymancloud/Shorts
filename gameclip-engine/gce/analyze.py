"""Candidate moment detection.

What this measures, per window: scene-cut density, frame-to-frame motion, the
spread of motion across the frame, and audio loudness. What it does NOT do is
decide that a window contains a Penta Kill or a 1v5. Those are claims about game
state; nothing here can see game state. The signals are stored verbatim next to
each candidate so the owner can judge, and `gce.metadata` keeps the event
unverified until a human says otherwise.

Selection quality on real footage is unmeasured. Do not present a high score as
"this is the best moment".
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from pathlib import Path

import cv2
import numpy as np

from . import media
from .timeutil import utc_iso

MIN_CLIP_S = 20.0
MAX_CLIP_S = 45.0
DEFAULT_CLIP_S = 30.0
SAMPLE_WIDTH = 160          # motion is sampled small; it is a relative signal


@dataclass
class MotionTrace:
    times: list[float] = field(default_factory=list)
    magnitude: list[float] = field(default_factory=list)   # mean abs frame delta
    centroid_x: list[float] = field(default_factory=list)  # 0..1, where motion sits
    spread: list[float] = field(default_factory=list)      # 0..1, how spread out


@dataclass
class Candidate:
    start_s: float
    end_s: float
    score: float
    signals: dict

    @property
    def duration(self) -> float:
        return self.end_s - self.start_s


def scene_cuts(path: str | Path, threshold: float = 27.0) -> list[float]:
    """Shot boundary times in seconds, via PySceneDetect's content detector."""
    from scenedetect import ContentDetector, SceneManager, open_video

    video = open_video(str(path))
    manager = SceneManager()
    manager.add_detector(ContentDetector(threshold=threshold))
    manager.detect_scenes(video, show_progress=False)
    scenes = manager.get_scene_list()
    return [round(start.get_seconds(), 3) for start, _end in scenes][1:]


def motion_trace(path: str | Path, step_s: float = 0.5) -> MotionTrace:
    """Sample the video and measure how much, and where, the picture changes."""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise media.MediaError(f"OpenCV could not open {path}")
    trace = MotionTrace()
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration = frames / fps if fps else 0.0
        prev = None
        t = 0.0
        while t < duration:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if not ok:
                break
            h, w = frame.shape[:2]
            if w > SAMPLE_WIDTH:
                frame = cv2.resize(frame, (SAMPLE_WIDTH, max(1, int(h * SAMPLE_WIDTH / w))))
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            if prev is not None:
                delta = cv2.absdiff(gray, prev)
                mag = float(delta.mean())
                col = delta.sum(axis=0).astype(np.float64)
                total = col.sum()
                if total > 0:
                    xs = np.arange(col.size, dtype=np.float64)
                    cx = float((col * xs).sum() / total) / max(1, col.size - 1)
                    var = float((col * (xs - cx * (col.size - 1)) ** 2).sum() / total)
                    spread = min(1.0, (var ** 0.5) / max(1.0, col.size / 2))
                else:
                    cx, spread = 0.5, 0.0
                trace.times.append(round(t, 3))
                trace.magnitude.append(round(mag, 4))
                trace.centroid_x.append(round(cx, 4))
                trace.spread.append(round(spread, 4))
            prev = gray
            t += step_s
    finally:
        cap.release()
    return trace


def _window_signals(trace: MotionTrace, cuts: list[float], path: Path,
                    start: float, end: float) -> dict:
    idx = [i for i, t in enumerate(trace.times) if start <= t < end]
    mags = [trace.magnitude[i] for i in idx] or [0.0]
    cxs = [trace.centroid_x[i] for i in idx] or [0.5]
    spreads = [trace.spread[i] for i in idx] or [0.0]
    window_cuts = [c for c in cuts if start <= c < end]
    loudness = media.audio_energy(path, start, min(end - start, 30.0))
    return {
        "motion_mean": round(float(np.mean(mags)), 4),
        "motion_peak": round(float(np.max(mags)), 4),
        "motion_rise": round(float(np.max(mags) - np.mean(mags)), 4),
        "motion_centroid_x_mean": round(float(np.mean(cxs)), 4),
        "motion_spread_mean": round(float(np.mean(spreads)), 4),
        "cut_count": len(window_cuts),
        "cuts_per_10s": round(len(window_cuts) / max(1e-6, (end - start) / 10.0), 3),
        "audio_mean_dbfs": round(loudness, 2),
        "samples": len(idx),
        "measured_only": True,
        "event_detection": "none - no game-state detector exists in this version",
    }


def _score(signals: dict, all_motion: list[float]) -> float:
    """Relative score inside this one video. Not a quality judgement."""
    ceiling = max(all_motion) if all_motion else 1.0
    motion = min(1.0, signals["motion_mean"] / ceiling) if ceiling else 0.0
    burst = min(1.0, signals["motion_rise"] / ceiling) if ceiling else 0.0
    # a little cutting is a sign of action; a lot is a sign of a montage already
    cuts = signals["cuts_per_10s"]
    cut_fit = 1.0 if 0.5 <= cuts <= 4.0 else (0.5 if cuts <= 8.0 else 0.2)
    db = signals["audio_mean_dbfs"]
    audio = 0.0 if db <= -90 else min(1.0, max(0.0, (db + 45.0) / 30.0))
    return round(0.45 * motion + 0.25 * burst + 0.15 * cut_fit + 0.15 * audio, 4)


def find_candidates(path: str | Path, *, clip_s: float = DEFAULT_CLIP_S,
                    stride_s: float | None = None, limit: int = 5,
                    probe: media.Probe | None = None) -> list[Candidate]:
    """Slide a window over the video and rank it by measured signals."""
    path = Path(path)
    p = probe or media.probe(path)
    clip_s = max(MIN_CLIP_S, min(MAX_CLIP_S, clip_s))
    if p.duration_s < MIN_CLIP_S:
        # Too short to cut from: offer the whole thing and say so.
        signals = {"note": f"source is only {p.duration_s:.2f}s, shorter than the "
                           f"{MIN_CLIP_S:.0f}s minimum; the whole file is the only window",
                   "measured_only": True,
                   "event_detection": "none - no game-state detector exists in this version"}
        return [Candidate(0.0, round(p.duration_s, 3), 0.0, signals)]

    cuts = scene_cuts(path)
    trace = motion_trace(path)
    stride = stride_s if stride_s else max(2.0, clip_s / 3.0)

    out: list[Candidate] = []
    start = 0.0
    while start + clip_s <= p.duration_s + 0.01:
        end = min(p.duration_s, start + clip_s)
        signals = _window_signals(trace, cuts, path, start, end)
        out.append(Candidate(round(start, 3), round(end, 3),
                             _score(signals, trace.magnitude), signals))
        start += stride

    out.sort(key=lambda c: c.score, reverse=True)
    # keep the best windows but avoid handing back five overlapping copies
    chosen: list[Candidate] = []
    for cand in out:
        if all(cand.start_s >= c.end_s or cand.end_s <= c.start_s or
               (min(cand.end_s, c.end_s) - max(cand.start_s, c.start_s)) < clip_s * 0.5
               for c in chosen):
            chosen.append(cand)
        if len(chosen) >= limit:
            break
    return chosen


def store(conn: sqlite3.Connection, asset_id: int,
          candidates: list[Candidate]) -> list[int]:
    ids: list[int] = []
    for c in candidates:
        conn.execute(
            "INSERT INTO clip_candidates(asset_id,start_s,end_s,score,signals) "
            "VALUES(?,?,?,?,?) ON CONFLICT(asset_id,start_s,end_s) DO UPDATE SET "
            "score=excluded.score, signals=excluded.signals",
            (asset_id, c.start_s, c.end_s, c.score,
             json.dumps(c.signals, ensure_ascii=False)))
        row = conn.execute(
            "SELECT id FROM clip_candidates WHERE asset_id=? AND start_s=? AND end_s=?",
            (asset_id, c.start_s, c.end_s)).fetchone()
        ids.append(int(row["id"]))
    conn.execute(
        "UPDATE assets SET processing_state='ANALYZED', processing_detail=? WHERE id=?",
        (f"{len(candidates)} candidate window(s) measured at {utc_iso()}", asset_id))
    return ids
