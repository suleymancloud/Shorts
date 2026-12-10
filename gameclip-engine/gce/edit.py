"""Rendering a 9:16 short from a chosen window.

Layout rules, in order of preference:

* `fit_blur` - the DEFAULT for horizontal footage. The whole source frame is
  scaled to the full 1080 width and centred; the rest of the 1920 height is
  filled with a blurred, darkened copy of the same frame. Nothing is cropped,
  so no character, enemy, objective, HUD or score can leave the frame.
* `fit_pad` - the same geometry with flat black bars. Cheaper to encode.
* `crop_safe` - a real crop, offered only when the source is already vertical or
  near-square, or when the caller asks for it explicitly. The crop window is
  placed on the measured motion centroid and clamped inside the frame.

A blind centre crop of 16:9 gameplay is never performed.

No voiceover, no subtitles, no caption burn-in, no explanatory text layer. The
source's own HUD and on-screen text simply stay where they were. Original game
audio is kept when it is present.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import media
from .timeutil import utc_iso

OUT_W, OUT_H = 1080, 1920
LAYOUTS = ("fit_blur", "fit_pad", "crop_safe")
# A source wider than this is never cropped automatically.
CROP_MAX_ASPECT = 1.2


class RenderError(RuntimeError):
    pass


@dataclass
class EditPlan:
    source_path: str
    source_sha256: str
    start_s: float
    end_s: float
    layout: str
    out_width: int = OUT_W
    out_height: int = OUT_H
    video_codec: str = "libx264"
    audio_codec: str | None = "aac"
    fps: float | None = None
    crop_x: int | None = None
    keep_original_audio: bool = True
    voiceover: bool = False
    subtitles: bool = False
    on_video_text: bool = False
    filtergraph: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def duration_s(self) -> float:
        return round(self.end_s - self.start_s, 3)

    def to_json(self) -> str:
        d = asdict(self)
        d["duration_s"] = self.duration_s
        return json.dumps(d, ensure_ascii=False, indent=2)


def choose_layout(probe: media.Probe, requested: str | None = None) -> tuple[str, list[str]]:
    notes: list[str] = []
    aspect = (probe.width / probe.height) if probe.height else 1.0
    if requested:
        if requested not in LAYOUTS:
            raise ValueError(f"layout must be one of {LAYOUTS}")
        if requested == "crop_safe" and aspect > CROP_MAX_ASPECT:
            notes.append(
                f"crop_safe was asked for, but the source aspect is {aspect:.2f}; cropping "
                f"it would push part of the playfield out of frame, so fit_blur is used")
            return "fit_blur", notes
        return requested, notes
    if aspect <= CROP_MAX_ASPECT:
        notes.append(f"source aspect {aspect:.2f} is near vertical, so a safe crop is used")
        return "crop_safe", notes
    notes.append(
        f"source aspect {aspect:.2f} is horizontal; the whole frame is kept at full width "
        f"with a blurred background rather than cropped")
    return "fit_blur", notes


def build_filtergraph(layout: str, probe: media.Probe,
                      crop_x: int | None = None) -> tuple[str, int | None]:
    if layout == "fit_blur":
        return (
            f"[0:v]scale={OUT_W}:-2:flags=lanczos,setsar=1[fg];"
            f"[0:v]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,"
            f"crop={OUT_W}:{OUT_H},gblur=sigma=28,eq=brightness=-0.12[bg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p[v]"
        ), None
    if layout == "fit_pad":
        return (
            f"[0:v]scale={OUT_W}:-2:flags=lanczos,setsar=1,"
            f"pad={OUT_W}:{OUT_H}:(ow-iw)/2:(oh-ih)/2:black,format=yuv420p[v]"
        ), None
    # crop_safe: take a 9:16 slice, placed on the motion centroid, clamped in frame
    slice_w = int(round(probe.height * OUT_W / OUT_H))
    slice_w = min(slice_w, probe.width)
    if crop_x is None:
        crop_x = (probe.width - slice_w) // 2
    crop_x = max(0, min(crop_x, probe.width - slice_w))
    return (
        f"[0:v]crop={slice_w}:{probe.height}:{crop_x}:0,"
        f"scale={OUT_W}:{OUT_H}:flags=lanczos,setsar=1,format=yuv420p[v]"
    ), crop_x


def plan(src: Path, src_sha256: str, start_s: float, end_s: float, *,
         probe: media.Probe | None = None, layout: str | None = None,
         motion_centroid_x: float | None = None) -> EditPlan:
    p = probe or media.probe(src)
    chosen, notes = choose_layout(p, layout)

    crop_x = None
    if chosen == "crop_safe" and motion_centroid_x is not None:
        slice_w = min(int(round(p.height * OUT_W / OUT_H)), p.width)
        crop_x = int(round(motion_centroid_x * p.width - slice_w / 2))
        notes.append(f"crop placed on the measured motion centroid at x={motion_centroid_x:.2f}")

    graph, crop_x = build_filtergraph(chosen, p, crop_x)

    if p.height < OUT_H:
        notes.append(
            f"source is {p.width}x{p.height}; the output is upscaled to {OUT_W}x{OUT_H}. "
            f"Upscaling adds pixels, not detail - no real detail is gained.")
    if not p.has_audio:
        notes.append("source has no audio stream; the render is silent (no voiceover is added)")

    return EditPlan(
        source_path=str(src), source_sha256=src_sha256,
        start_s=round(start_s, 3), end_s=round(end_s, 3), layout=chosen,
        fps=p.fps or None, crop_x=crop_x,
        audio_codec="aac" if p.has_audio else None,
        keep_original_audio=p.has_audio, filtergraph=graph, notes=notes)


def render(plan_: EditPlan, out_path: Path, *, timeout: int = 1800) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        media.FFMPEG, "-y", "-v", "error",
        "-ss", f"{plan_.start_s:.3f}", "-t", f"{plan_.duration_s:.3f}",
        "-i", plan_.source_path,
        "-filter_complex", plan_.filtergraph,
        "-map", "[v]",
    ]
    if plan_.keep_original_audio:
        cmd += ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "128k", "-ac", "2"]
    else:
        cmd += ["-an"]
    cmd += [
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0 or not out_path.is_file():
        raise RenderError(f"ffmpeg failed: {(proc.stderr or '').strip()[:500]}")
    return out_path


def qa_report(plan_: EditPlan, out_path: Path, source_probe: media.Probe) -> dict:
    """Check the render against the targets. Every check is pass/fail with a value."""
    p = media.probe(out_path)
    checks: list[dict] = []

    def check(name: str, ok: bool, value, expected):
        checks.append({"check": name, "ok": bool(ok), "value": value,
                       "expected": expected})

    check("resolution", (p.width, p.height) == (OUT_W, OUT_H),
          f"{p.width}x{p.height}", f"{OUT_W}x{OUT_H}")
    check("aspect_9_16", abs((p.width / p.height) - (9 / 16)) < 0.001,
          round(p.width / p.height, 5), round(9 / 16, 5))
    check("video_codec", p.video_codec == "h264", p.video_codec, "h264")
    check("duration_in_20_45s", 20.0 <= p.duration_s <= 45.0,
          round(p.duration_s, 2), "20.0 - 45.0")
    check("duration_matches_plan", abs(p.duration_s - plan_.duration_s) <= 0.75,
          round(p.duration_s, 2), plan_.duration_s)
    if plan_.keep_original_audio:
        check("audio_codec", p.audio_codec == "aac", p.audio_codec, "aac")
    else:
        check("intentionally_silent", not p.has_audio, p.has_audio, False)
    check("no_blind_crop_of_horizontal",
          not (source_probe.width > source_probe.height * CROP_MAX_ASPECT
               and plan_.layout == "crop_safe"),
          plan_.layout, "fit_blur or fit_pad for horizontal sources")
    check("no_voiceover", plan_.voiceover is False, plan_.voiceover, False)
    check("no_subtitles", plan_.subtitles is False, plan_.subtitles, False)
    check("no_on_video_text", plan_.on_video_text is False, plan_.on_video_text, False)

    upscaled = source_probe.height < OUT_H
    return {
        "generated_at": utc_iso(),
        "output": str(out_path),
        "output_bytes": out_path.stat().st_size,
        "source": {"width": source_probe.width, "height": source_probe.height,
                   "duration_s": round(source_probe.duration_s, 3),
                   "has_audio": source_probe.has_audio},
        "layout": plan_.layout,
        "upscaled_from_source": upscaled,
        "upscale_note": ("output is larger than the source; this adds pixels, not detail"
                         if upscaled else "no upscaling"),
        "event_detection": "none - no automatic Penta Kill / 1v5 detection exists",
        "checks": checks,
        "all_passed": all(c["ok"] for c in checks),
        "failed": [c["check"] for c in checks if not c["ok"]],
    }


def make_preview_frame(out_video: Path, dest: Path, at: float | None = None) -> Path:
    p = media.probe(out_video)
    return media.extract_frame(out_video, at if at is not None else p.duration_s / 2,
                               dest, width=540)


def write_sidecars(out_dir: Path, plan_: EditPlan, qa: dict,
                   metadata_json: str | None = None) -> dict[str, str]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, str] = {}
    (out_dir / "edit_plan.json").write_text(plan_.to_json(), encoding="utf-8")
    written["edit_plan"] = str(out_dir / "edit_plan.json")
    (out_dir / "qa_report.json").write_text(
        json.dumps(qa, ensure_ascii=False, indent=2), encoding="utf-8")
    written["qa_report"] = str(out_dir / "qa_report.json")
    if metadata_json is not None:
        (out_dir / "metadata.json").write_text(metadata_json, encoding="utf-8")
        written["metadata"] = str(out_dir / "metadata.json")
    return written
