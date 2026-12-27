"""Simülasyonu çalıştır, çiz, sesi üret, kalite kontrolünü yap, kayda geçir.

Her video için seed, kurallar, parametreler, simülasyon hash'i, kare hash'i ve MP4 sha256'sı saklanır.
Aynı seed ve parametrelerle tekrar çalıştırınca simülasyon hash'i aynı çıkmalı (kontrol edilir).
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from ..config import ROOT
from . import audio
from .canvas import Canvas
from .sims import FPS, FORMATS, Sim

SAME_SCENE, ANY_SCENE = 0.07, 0.03
REGISTRY = ROOT / "data" / "procedural" / "registry.json"
CATEGORY = "Procedural / Satisfying"


# ------------------------------------------------------------ çeşitler
VARIANTS = {
    "multiply": {"arena": ["circle", "hexagon", "diamond", "triangle"], "rule": ["wall_split", "meet_split"],
                 "gravity": [0, 600]},
    "race": {"layout": ["pegs", "ramps", "spinners", "mixed"], "balls": [4, 5, 6]},
    "fit": {"container": ["box", "funnel", "bowl", "steps"], "dropper": ["center", "sweep", "alternate"]},
    "escape": {"rule": ["gaps", "shatter"], "shape": ["circle", "hexagon", "square", "octagon"],
               "gravity": [0, 500]},
}


CORE = {"multiply": ["arena", "rule"], "race": ["layout"], "fit": ["container"], "escape": ["rule", "shape"]}


def core_key(spec: dict) -> str:
    """Görsel olarak ana sahneyi belirleyen parçalar (arena, parkur, kap, kural)."""
    return spec["format"] + ":" + ",".join(f"{k}={spec.get(k)}" for k in CORE[spec["format"]])


def variant_key(spec: dict) -> str:
    keys = VARIANTS[spec["format"]]
    return spec["format"] + ":" + ",".join(f"{k}={spec.get(k)}" for k in keys)


def sample_spec(fmt: str, rng: random.Random) -> dict:
    sp = {"format": fmt}
    for k, opts in VARIANTS[fmt].items():
        sp[k] = rng.choice(opts)
    if fmt == "race":  # 4 seviye ve güçlü yerçekimi: ilk bitiş 12-20 sn (5 seviyede ~30 sn sürüyordu)
        sp["levels"] = 4
        sp["gravity"] = rng.choice([900, 1100])
    if fmt == "multiply":
        sp["target"] = rng.choice([100, 150, 200, 300])
        sp["limit"] = rng.choice([28, 32, 36])
        sp["split_parts"] = rng.choice([2, 3, 4])
        sp["cooldown"] = rng.choice([1.4, 1.8, 2.4]) if sp["rule"] == "wall_split" else rng.choice([0.5, 0.8, 1.2])
    elif fmt == "fit":
        pool = ["square", "triangle", "pentagon", "circle", "bar"]
        sp["pieces"] = sorted(rng.sample(pool, rng.choice([2, 3, 4])))
        sp["capacity"] = rng.choice([40, 50, 60])
        sp["interval"] = rng.choice([0.34, 0.4, 0.46])
    elif fmt == "escape":
        sp["rings"] = rng.choice([2, 3, 4, 5])
        sp["balls"] = rng.choice([4, 6, 10]) if sp["rule"] == "gaps" else rng.choice([1, 2])
        sp["limit"] = rng.choice([28, 32, 36])
        sp["collide"] = rng.random() < 0.5
    return sp


# ------------------------------------------------------------ simülasyon
def _positions(sim: Sim) -> dict:
    if hasattr(sim, "pieces"):
        return {k: (p["body"].position.x, p["body"].position.y) for k, p in sim.pieces.items()}
    return {k: (b["body"].position.x, b["body"].position.y) for k, b in sim.balls.items()}


def progress_value(sim: Sim) -> float:
    if sim.kind == "race":
        return max((b["body"].position.y for b in sim.balls.values()), default=0)
    if sim.kind == "fit":
        return float(sim.dropped)
    if sim.kind == "escape":
        cx, cy = sim.C
        d = max((math.hypot(b["body"].position.x - cx, b["body"].position.y - cy) for b in sim.balls.values()),
                default=0)
        return float(sum(1 for r in sim.rings if r["r"] < d))
    return sim.counter()[2]


def simulate(spec: dict, seed: int, canvas: Canvas | None = None, sink=None, frames_at: set | None = None):
    sim = FORMATS[spec["format"]](spec, seed)
    if canvas is not None:
        canvas.decay, canvas.gain = sim.trail_decay, sim.trail_gain
    h = hashlib.sha256()
    track = []
    prev = {}
    grabs = {}
    cap = sim.max_seconds() + sim.end_hold + 2
    while not sim.finished() and sim.t < cap:
        sim.step()
        h.update(repr(sim.snapshot()).encode())
        pos = _positions(sim)
        disp = [math.hypot(x - prev[k][0], y - prev[k][1]) for k, (x, y) in pos.items() if k in prev]
        prev = pos
        track.append({"t": round(sim.t, 3), "shown": sim.counter()[2], "recount": sim.recount(),
                      "motion": sum(disp) / len(disp) if disp else 0.0, "max_disp": max(disp, default=0.0),
                      "progress": progress_value(sim), "done": sim.done_at is not None,
                      "followed": sim.done_at is not None and sim.t >= sim.done_at + 1.7})
        if canvas is not None:
            canvas.begin()
            sim.draw(canvas)
            sim.overlay(canvas)
            data = canvas.end()
            if sink:
                sink(data)
            if frames_at is not None and sim.frame in frames_at:
                grabs[sim.frame] = canvas.last.copy()
    return sim, h.hexdigest(), track, grabs


# ------------------------------------------------------------ kalite
def ahash(img: Image.Image) -> str:
    g = img.convert("L").resize((16, 16), Image.BILINEAR)
    px = list(g.tobytes())
    m = sum(px) / len(px)
    bits = "".join("1" if p > m else "0" for p in px)
    return f"{int(bits, 2):064x}"


def sig_distance(a: list[str], b: list[str]) -> float:
    if not a or not b:
        return 1.0
    n = min(len(a), len(b))
    tot = 0
    for i in range(n):
        tot += bin(int(a[i], 16) ^ int(b[i], 16)).count("1")
    return tot / (256 * n)


def qc(sim: Sim, track: list, sim_hash: str, rerun_hash: str | None, signature: list[str], registry: list,
       spec: dict) -> dict:
    dur = len(track) / FPS
    first = [t["motion"] for t in track[: 2 * FPS]]
    before = [t for t in track if not t["done"]] or track
    moving = sum(1 for t in before if t["motion"] > 0.3) / max(1, len(before))
    max_disp = max((t["max_disp"] for t in track), default=0)
    counter_bad = [t["t"] for t in track if abs(t["shown"] - t["recount"]) > 1e-6]
    thirds = [before[i * len(before) // 3:(i + 1) * len(before) // 3] for i in range(3)]
    prog = []
    for part in thirds:
        if not part:
            prog.append(False)
            continue
        changed = part[-1]["shown"] != part[0]["shown"] or abs(part[-1]["progress"] - part[0]["progress"]) > 1e-6
        prog.append(changed)
    # Yakın kopya: aynı ana sahne (arena/parkur/kap/kural) ve görsel imza mesafesi 0,07'den az,
    # ya da sahne farklı olsa bile imza neredeyse aynı (0,03'ten az).
    ck = core_key(spec)
    nearest, near_id, dup = 1.0, None, False
    for r in registry:
        d = sig_distance(signature, r.get("signature", []))
        same = r.get("core") == ck or (r.get("core") is None and r.get("spec") and core_key(r["spec"]) == ck)
        if (same and d < SAME_SCENE) or d < ANY_SCENE:
            dup = True
        if d < nearest:
            nearest, near_id = d, r.get("id")
    eventful = True
    if sim.kind == "multiply" and sim.result:
        eventful = sim.result["count"] >= 0.25 * sim.target
    checks = {
        "hook_first_2s": {"pass": bool(first) and sum(first) / len(first) > 1.5 and bool(sim.question()),
                          "value": round(sum(first) / max(1, len(first)), 2), "why": "ilk 2 sn ortalama hareket (px/kare) ve soru"},
        "moving": {"pass": moving >= 0.85, "value": round(moving, 3), "why": "sonuçtan önce hareketli kare oranı"},
        "smooth": {"pass": max_disp < 45, "value": round(max_disp, 1), "why": "bir karede en büyük sıçrama (px, 1080p)"},
        "physics_errors": {"pass": not sim.errors, "value": len(sim.errors), "why": "; ".join(sim.errors[:3])},
        "counter": {"pass": not counter_bad, "value": len(counter_bad), "why": "gösterilen sayaç = durumdan yeniden sayım"},
        "progress": {"pass": sum(prog) >= 2, "value": prog, "why": "üç bölümün en az ikisinde ilerleme"},
        "answered": {"pass": sim.result is not None and sim.invalid is None, "value": sim.result,
                     "why": sim.invalid or "soru videoda cevaplandı"},
        "final_frame": {"pass": bool(track) and track[-1]["followed"], "value": track[-1]["t"] if track else 0,
                        "why": "sonuç ve 'Follow for more' son karede görünüyor"},
        "duration": {"pass": 15 <= dur <= 45, "value": round(dur, 1), "why": "15-45 sn"},
        "not_similar": {"pass": not dup, "value": round(nearest, 3), "why": f"en yakın kayıt {near_id}"},
        "eventful": {"pass": eventful, "value": sim.counter()[1], "why": "çoğaltmada hedefin en az dörtte biri"},
        "deterministic": {"pass": rerun_hash is None or rerun_hash == sim_hash,
                          "value": (rerun_hash or "")[:12], "why": "aynı seed ile simülasyon hash'i aynı"},
    }
    return checks


# ------------------------------------------------------------ başlıklar
def texts(sim: Sim) -> dict:
    r, k = sim.result or {}, sim.kind
    if k == "multiply":
        t = sim.target
        n0 = sim.start
        word = "Ball" if n0 == 1 else "Balls"
        titles = {"question": f"Can {n0} {word} Become {t}?",
                  "hook": "This Gets Out of Control" if r.get("reached") else f"{n0} {word} vs {sim.limit:.0f} Seconds",
                  "plain": f"{n0} {word}, One Rule, {t} Balls?"}
    elif k == "race":
        titles = {"question": "Which Ball Will Win?", "hook": "Pick a Color Before It Starts",
                  "plain": f"{sim.n} Marbles, One {dict(pegs='Peg Forest', ramps='Zigzag Track', spinners='Spinner Maze', mixed='Mixed Course')[sim.layout]}"}
    elif k == "fit":
        titles = {"question": f"Will All {sim.N} Shapes Fit?", "hook": "Perfect Fit or Overflow?",
                  "plain": f"{sim.N} Shapes, One Container"}
    else:
        if sim.rule == "gaps":
            titles = {"question": f"Will All {sim.M} Balls Escape?" if sim.M > 1 else "Can It Escape?",
                      "hook": "Can They Escape the Spinning Rings?",
                      "plain": f"{len(sim.rings)} Spinning Rings, {sim.M} Balls"}
        else:
            titles = {"question": f"Can It Break All {len(sim.rings)} Rings?", "hook": "One Ball vs Spinning Rings",
                      "plain": f"{len(sim.rings)} Rings, One Rule"}
    rule_en = sim.rules_text()["en"]
    desc = (f"Original physics simulation: {rule_en}. The result at the end is what the simulation produced.\n\n"
            "#satisfying #physics #simulation #shorts")
    return {"titles": titles, "description": desc}


# ------------------------------------------------------------ üretim
def load_registry(path: Path = REGISTRY) -> list:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def save_registry(reg: list, path: Path = REGISTRY) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")


def make(spec: dict, seed: int, out_dir: Path, *, scale: float = 0.5, registry: list | None = None,
         verify: bool = True) -> dict:
    """Bir video üretir. scale 0.5 = 540x960 önizleme, 1.0 = 1080x1920 yüksek çözünürlük."""
    registry = registry if registry is not None else load_registry()
    vid_id = f"{spec['format']}-{seed}"
    target = Path(out_dir) / vid_id
    target.mkdir(parents=True, exist_ok=True)
    cv = Canvas(scale)
    t0 = time.monotonic()
    raw = target / "video_noaudio.mp4"
    crf, preset = ("22", "veryfast") if scale < 1 else ("18", "medium")
    proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                             "-s", f"{cv.w}x{cv.h}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", preset,
                             "-crf", crf, "-pix_fmt", "yuv420p", str(raw)], stdin=subprocess.PIPE)
    fh = hashlib.sha256()

    def sink(b):
        fh.update(b)
        proc.stdin.write(b)
    # benzerlik imzası için 12 kare
    est = int((FORMATS[spec["format"]](spec, seed).max_seconds()) * FPS)
    grab_at = {max(1, int(est * (i + 0.5) / 12)) for i in range(12)}
    sim, sim_hash, track, grabs = simulate(spec, seed, cv, sink, grab_at)
    proc.stdin.close()
    proc.wait()
    sim_s = time.monotonic() - t0
    total = len(track) / FPS
    wav = audio.render([e for e in sim.sounds if e[1] != 99], total, target / "audio.wav", end_at=sim.done_at, fps=FPS)
    t1 = time.monotonic()
    video = target / "video.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(raw), "-i", str(wav), "-c:v", "copy", "-c:a", "aac",
                    "-b:a", "128k", "-shortest", "-movflags", "+faststart", str(video)], check=True)
    raw.unlink(missing_ok=True)
    wav.unlink(missing_ok=True)
    mux_s = time.monotonic() - t1
    signature = [ahash(grabs[k]) for k in sorted(grabs)]
    cv.last.save(target / "final.jpg", quality=88)
    poster = grabs[sorted(grabs)[len(grabs) // 2]] if grabs else cv.last
    poster.save(target / "poster.jpg", quality=88)
    t2 = time.monotonic()
    rerun = simulate(spec, seed)[1] if verify else None
    verify_s = time.monotonic() - t2
    checks = qc(sim, track, sim_hash, rerun, signature, registry, spec)
    ok = all(c["pass"] for c in checks.values())
    tx = texts(sim)
    rep = {
        "id": vid_id, "category": CATEGORY, "format": spec["format"], "variant": variant_key(spec),
        "seed": seed, "spec": spec, "rules": sim.rules_text(), "question": sim.question(),
        "result": sim.result, "result_text": sim.result_text()[0] if sim.result else None, "invalid": sim.invalid,
        "duration": round(total, 2), "resolution": f"{cv.w}x{cv.h}", "fps": FPS,
        "timings": {"simulation_and_render": round(sim_s, 1), "audio_mux": round(mux_s, 1),
                    "verify_rerun": round(verify_s, 1)},
        "sim_hash": sim_hash, "frames_sha256": fh.hexdigest(),
        "sha256": hashlib.sha256(video.read_bytes()).hexdigest(),
        "signature": signature, "qc": checks, "qc_pass": ok,
        "status": "onay bekliyor" if ok else "kalite kontrolünden geçmedi",
        "titles": tx["titles"], "description": tx["description"],
        "sources": "Tamamı kendi kodumuz: Pymunk (MIT), Pillow (HPND), NumPy (BSD), FFmpeg (LGPL/GPL), "
                   "Inter yazı tipi (SIL OFL 1.1). Ses efektleri kodla üretildi; müzik yok.",
        "video": str(video), "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (target / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    return rep


def batch(count: int, out_dir: Path, *, formats: list[str] | None = None, seed: int | None = None,
          scale: float = 0.5, max_attempts: int | None = None, registry_path: Path = REGISTRY) -> list[dict]:
    """Birbirinden farklı `count` video. Kalite kontrolü veya benzerlik engeline takılan atılır,
    yerine başka çeşit/seed denenir. Geçenler kayda eklenir."""
    rng = random.Random(seed if seed is not None else time.time_ns())
    reg = load_registry(registry_path)
    formats = formats or list(VARIANTS)
    used_keys = {r.get("core") or core_key(r["spec"]) for r in reg}
    out, tried = [], 0
    max_attempts = max_attempts or count * 4
    while len([r for r in out if r["qc_pass"]]) < count and tried < max_attempts:
        fmt = formats[tried % len(formats)]
        for _ in range(30):  # önce hiç denenmemiş kural/arena çeşidi
            sp = sample_spec(fmt, rng)
            if core_key(sp) not in used_keys:
                break
        s = rng.randrange(1, 10**6)
        tried += 1
        rep = make(sp, s, out_dir, scale=scale, registry=reg)
        out.append(rep)
        if rep["qc_pass"]:
            used_keys.add(core_key(rep["spec"]))
            reg.append({k: rep[k] for k in ("id", "format", "variant", "seed", "spec", "sim_hash", "sha256",
                                             "signature", "titles", "result", "at")} | {"status": rep["status"], "core": core_key(rep["spec"])})
            save_registry(reg, registry_path)
    return out


def hd(vid_id: str, out_dir: Path, registry_path: Path = REGISTRY) -> dict:
    """Onaya seçilen videoyu 1080x1920 yeniden üretir. Simülasyon hash'i önizlemeyle aynı olmalı."""
    reg = load_registry(registry_path)
    rec = next((r for r in reg if r["id"] == vid_id), None)
    if rec is None:
        raise KeyError(vid_id)
    others = [r for r in reg if r["id"] != vid_id]
    rep = make(rec["spec"], rec["seed"], out_dir, scale=1.0, registry=others)
    if rep["sim_hash"] != rec["sim_hash"]:
        raise RuntimeError(f"{vid_id}: yüksek çözünürlükte simülasyon farklı çıktı")
    return rep


def approval_md(reports: list[dict]) -> str:
    lines = [f"# Onay listesi: {CATEGORY}", "",
             "Hiçbiri yüklenmedi. Yayın için her video tek tek onay ister.", ""]
    for r in reports:
        mark = "geçti" if r["qc_pass"] else "kaldı: " + ", ".join(k for k, c in r["qc"].items() if not c["pass"])
        lines += [f"## {r['id']} ({r['format']}, {r['duration']} sn)",
                  f"- Soru: {r['question']}  Sonuç: {r['result_text']}",
                  f"- Kural: {r['rules']['tr']}",
                  f"- Başlıklar: " + " | ".join(r["titles"].values()),
                  f"- Kalite kontrolü: {mark}",
                  f"- Render: {r['timings']['simulation_and_render']} sn, seed {r['seed']}, sim {r['sim_hash'][:12]}",
                  ""]
    return "\n".join(lines)
