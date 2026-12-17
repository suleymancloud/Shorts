"""Dört simülasyon formatı. Her biri gerçek Pymunk fiziğiyle çalışır; sonuç önceden belirlenmez.

A. multiply  Ball Multiplication: kurallara göre çoğalan toplar
B. race      Marble Race: engellerden geçen renkli topların yarışı
C. fit       Perfect Fit: kaba düşen şekillerin hepsi sığacak mı
D. escape    Impossible Escape: dönen halkalardan kaçış

Her format kendi içinde kural, arena/parkur ve davranış çeşitleri taşır (bkz. catalog.py).
"""

from __future__ import annotations

import math
import random

import pymunk

from .canvas import (BLUE, DIM, GREEN, NAMES, PALETTE, PINK, PURPLE, TEAL, WHITE, YELLOW, Canvas, arc_points,
                     gradient, regular_polygon)

FPS = 30
SUB = 6
BALL, WALL, SPLIT, PIECE = 1, 2, 3, 4


def _seg_chain(space, body, pts, radius=4, ctype=WALL, close=False, elasticity=1.0, friction=0.0):
    shapes = []
    pairs = list(zip(pts, pts[1:])) + ([(pts[-1], pts[0])] if close else [])
    for a, b in pairs:
        s = pymunk.Segment(body, a, b, radius)
        s.elasticity, s.friction, s.collision_type = elasticity, friction, ctype
        space.add(s)
        shapes.append(s)
    return shapes


def point_in_poly(x, y, poly) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-12) + x1:
            inside = not inside
    return inside


class Sim:
    kind = ""
    trail_decay, trail_gain = 0.965, 0.55
    end_hold = 3.0

    def __init__(self, spec: dict, seed: int):
        self.spec, self.seed = dict(spec), seed
        self.rng = random.Random(seed)
        self.space = pymunk.Space()
        self.space.iterations = 20
        self.t = 0.0
        self.frame = 0
        self.sounds: list[tuple[float, int, float]] = []
        self.balls: dict[int, dict] = {}
        self._id = 0
        self.result: dict | None = None
        self.done_at: float | None = None
        self.invalid: str | None = None  # simülasyon geçerli bir sonuç üretemedi (video yapılmaz)
        self.errors: list[str] = []      # fizik hatası (QC'de sayılır)
        self.vmax = 900.0
        self.build()

    # ------------------------------------------------------------ alt sınıf
    def build(self): ...
    def rules(self): ...
    def draw(self, cv: Canvas): ...
    def question(self) -> str: ...
    def counter(self) -> tuple[str, str, float]: ...
    def recount(self) -> float: ...
    def result_text(self) -> tuple[str, tuple]: ...
    def max_seconds(self) -> float: return 40.0
    def rules_text(self) -> dict: ...

    # ------------------------------------------------------------ ortak
    def add_ball(self, pos, vel, r, color, *, elasticity=1.0, friction=0.0, ghost=False, mass=1.0, **extra) -> int:
        body = pymunk.Body(mass, pymunk.moment_for_circle(mass, 0, r))
        body.position, body.velocity = pos, vel
        sh = pymunk.Circle(body, r)
        sh.elasticity, sh.friction, sh.collision_type = elasticity, friction, BALL
        if ghost:
            sh.filter = pymunk.ShapeFilter(group=1)
        self.space.add(body, sh)
        bid = self._id
        self._id += 1
        sh.bid = bid
        self.balls[bid] = {"body": body, "shape": sh, "r": r, "color": color, "born": self.t, "cool": 0.0, **extra}
        return bid

    def remove_ball(self, bid):
        b = self.balls.pop(bid, None)
        if b:
            self.space.remove(b["body"], b["shape"])

    def clamp(self):
        for b in self.balls.values():
            v = b["body"].velocity
            sp = v.length
            if sp != sp:  # NaN
                self.errors.append(f"NaN hız t={self.t:.2f}")
                b["body"].velocity = (0, 0)
            elif sp > self.vmax:
                b["body"].velocity = v * (self.vmax / sp)

    def sound(self, note, g=0.6):
        self.sounds.append((self.t, note, g))

    def step(self):
        dt = 1.0 / (FPS * SUB)
        for _ in range(SUB):
            self.space.step(dt)
            self.clamp()
        self.t += 1.0 / FPS
        self.frame += 1
        if self.done_at is None:
            self.rules()
            if self.result is not None:
                self.done_at = self.t
                self.sounds.append((self.t, 99, 1.0))
            elif self.t >= self.max_seconds() and self.result is None:
                self.timeout()
                if self.result is not None:
                    self.done_at = self.t

    def timeout(self):
        self.invalid = "süre doldu, sonuç yok"

    def finished(self) -> bool:
        return self.invalid is not None or (self.done_at is not None and self.t >= self.done_at + self.end_hold)

    def snapshot(self) -> tuple:
        return (round(self.t, 4), self.counter()[1],
                tuple((k, round(b["body"].position.x, 2), round(b["body"].position.y, 2))
                      for k, b in sorted(self.balls.items())))

    def draw_balls(self, cv: Canvas, trail=True, width=3):
        for b in self.balls.values():
            p = b["body"].position
            prev = b.get("prev")
            if trail and prev is not None:
                cv.line(prev, (p.x, p.y), b["color"], width=width, trail=True)
            cv.dot((p.x, p.y), b["r"], b["color"])
            cv.dot((p.x, p.y), b["r"] * 0.45, WHITE)
            b["prev"] = (p.x, p.y)

    def overlay(self, cv: Canvas):
        q = self.question()
        cv.text((540, 250), q, 54, WHITE)
        label, value, _ = self.counter()
        cv.text((540, 1600), label, 30, DIM, bold=False)
        cv.text((540, 1665), value, 78, WHITE)
        if self.done_at is not None:
            txt, col = self.result_text()
            k = min(1.0, (self.t - self.done_at) / 0.4)
            cv.text((540, 360), txt, 70, col, alpha=k)
            if self.t >= self.done_at + 1.2:
                k2 = min(1.0, (self.t - self.done_at - 1.2) / 0.5)
                cv.text((540, 1790), "Follow for more", 46, TEAL, bold=False, alpha=k2)


# ============================================================ A. Ball Multiplication
class Multiply(Sim):
    kind = "multiply"
    C, R = (540.0, 1000.0), 400.0

    def build(self):
        sp = self.spec
        self.target = int(sp.get("target", 100))
        self.limit = float(sp.get("limit", 34))
        self.space.gravity = (0, float(sp.get("gravity", 0)))
        self.rule = sp.get("rule", "wall_split")
        self.cooldown = float(sp.get("cooldown", 0.35 if self.rule == "wall_split" else 0.8))
        arena = sp.get("arena", "circle")
        c, r = self.C, self.R
        if arena == "circle":
            pts = arc_points(c, r, 0, 2 * math.pi, 72)[:-1]
        elif arena == "hexagon":
            pts = regular_polygon(c, r, 6, math.pi / 6)
        elif arena == "diamond":
            pts = regular_polygon(c, r, 4, 0)
        elif arena == "triangle":
            pts = regular_polygon(c, r * 1.1, 3, -math.pi / 2)
            pts = [(x, y + 80) for x, y in pts]
        else:
            raise ValueError(arena)
        self.poly = pts
        n = len(pts)
        # bölücü kenarlar: daire için 3 yay, çokgenler için seçilen kenarlar
        if arena == "circle":
            k0 = self.rng.randrange(n)
            arcs = int(sp.get("split_parts", 3))
            split_idx = {(k0 + j * n // arcs + i) % n for j in range(arcs) for i in range(n // 12)}
        else:
            split_idx = set(range(0, n, 2)) if n % 2 == 0 else {0}
        if self.rule != "wall_split":
            split_idx = set()
        self.split_idx = split_idx
        self.walls = []
        for i in range(n):
            a, b = pts[i], pts[(i + 1) % n]
            ct = SPLIT if i in split_idx else WALL
            s = pymunk.Segment(self.space.static_body, a, b, 4)
            s.elasticity, s.friction, s.collision_type = 1.0, 0.0, ct
            self.space.add(s)
            self.walls.append((a, b, ct))
        self.queue: list = []
        ang = self.rng.uniform(0, 2 * math.pi)
        spd = 620
        self.ball_r = 10
        self.add_ball(c, (spd * math.cos(ang), spd * math.sin(ang)), self.ball_r, gradient(0.0), ghost=True)
        self.start = 1
        if self.rule == "meet_split":  # buluşma kuralı iki topla başlar
            ang2 = ang + self.rng.uniform(2.0, 4.2)
            self.add_ball((c[0] + 60 * math.cos(ang2), c[1] + 60 * math.sin(ang2)),
                          (spd * math.cos(ang2), spd * math.sin(ang2)), self.ball_r, gradient(0.0), ghost=True)
            self.start = 2
        self.space.on_collision(BALL, SPLIT, begin=self._hit_split)
        self.space.on_collision(BALL, WALL, begin=self._hit_wall)
        self.vmax = 900
        self.errors_out = 0

    def _hit_wall(self, arb, space, data):
        self.sound(2, 0.3)

    def _hit_split(self, arb, space, data):
        sh = arb.shapes[0]
        b = self.balls.get(getattr(sh, "bid", -1))
        if b and self.t >= b["cool"] and len(self.balls) + len(self.queue) < self.target:
            b["cool"] = self.t + self.cooldown
            self.queue.append(sh.bid)
        self.sound(5, 0.6)

    def rules(self):
        if self.rule == "meet_split":
            self._meet()
        for bid in self.queue:
            b = self.balls.get(bid)
            if not b or len(self.balls) >= self.target:
                continue
            body = b["body"]
            v = body.velocity
            a = self.rng.uniform(0.25, 0.6)
            body.velocity = v.rotated(-a)
            nb = self.add_ball((body.position.x, body.position.y), v.rotated(a), self.ball_r,
                               gradient(min(1.0, len(self.balls) / self.target)), ghost=True)
            self.balls[nb]["cool"] = self.t + self.cooldown
            self.balls[nb]["prev"] = (body.position.x, body.position.y)
        self.queue.clear()
        # arenadan kaçan top = fizik hatası
        for bid, b in list(self.balls.items()):
            p = b["body"].position
            if not point_in_poly(p.x, p.y, self.poly):
                self.errors.append(f"top arenadan çıktı t={self.t:.2f}")
                self.remove_ball(bid)
        if len(self.balls) >= self.target:
            self.result = {"reached": True, "count": len(self.balls), "time": round(self.t, 1)}

    def _meet(self):
        items = list(self.balls.items())
        d2 = (2.2 * self.ball_r) ** 2
        for i in range(len(items)):
            k1, b1 = items[i]
            if self.t < b1["cool"]:
                continue
            p1 = b1["body"].position
            for k2, b2 in items[i + 1:]:
                if self.t < b2["cool"]:
                    continue
                p2 = b2["body"].position
                if (p1.x - p2.x) ** 2 + (p1.y - p2.y) ** 2 < d2:
                    b1["cool"] = b2["cool"] = self.t + self.cooldown
                    self.queue.append(k1)
                    self.sound(7, 0.7)
                    break

    def timeout(self):
        self.result = {"reached": False, "count": len(self.balls), "time": round(self.t, 1)}

    def max_seconds(self):
        return self.limit

    def question(self):
        return f"Can {self.start} ball{'s' if self.start > 1 else ''} become {self.target}?"

    def counter(self):
        n = len(self.balls) if self.result is None else self.result["count"]
        return "BALLS", str(n), float(n)

    def recount(self):
        return float(len(self.balls)) if self.result is None else float(self.result["count"])

    def result_text(self):
        r = self.result
        if r["reached"]:
            return f"{self.target} IN {r['time']:.0f} SECONDS", GREEN
        return f"STOPPED AT {r['count']}", PINK

    def draw(self, cv):
        for a, b, ct in self.walls:
            cv.line(a, b, GREEN if ct == SPLIT else PURPLE, width=6 if ct == SPLIT else 5)
        self.draw_balls(cv)

    def rules_text(self):
        cd = f"{self.cooldown:.1f}".replace(".", ",")
        rule = {"wall_split": f"Yeşil kenara çarpan top ikiye bölünür (aynı top {cd} sn sonra tekrar bölünebilir).",
                "meet_split": f"İki top birbirine değince yeni bir top doğar ({cd} sn bekleme). İki topla başlar."}[self.rule]
        return {"tr": f"{rule} Hedef {self.target} top, süre {self.limit:.0f} sn. Arena: {self.spec['arena']}, "
                      f"yerçekimi {self.spec.get('gravity', 0)}. Toplar birbirinin içinden geçer, duvardan esnek seker.",
                "en": ("every ball that hits a green edge splits in two" if self.rule == "wall_split"
                       else "whenever two balls meet, a new ball is born")}


# ============================================================ B. Marble Race
class Race(Sim):
    kind = "race"
    trail_decay, trail_gain = 0.93, 0.5
    X0, X1, TOP, FINISH, FLOOR = 130.0, 950.0, 330.0, 1480.0, 1545.0

    def build(self):
        """Zikzak rampalardan oluşan uzun bir parkur. Çeşit, rampalar arasına konan engeli belirler:
        pegs = düşme bölgesinde saptırıcı çiviler, spinners = rampa üstünde dönen kürekler,
        ramps = yalnız rampalar ve rampa üstü tümsek yok, mixed = karışık."""
        sp = self.spec
        self.space.gravity = (0, float(sp.get("gravity", 900)))
        self.n = int(sp.get("balls", 5))
        self.layout = sp.get("layout", "pegs")
        self.statics: list = []
        self.spinners: list = []
        sb = self.space.static_body
        frame = [(self.X0, self.TOP), (self.X0, self.FLOOR), (self.X1, self.FLOOR), (self.X1, self.TOP)]
        _seg_chain(self.space, sb, frame, radius=5, elasticity=0.5, friction=0.4)
        self.statics += list(zip(frame, frame[1:]))
        k = int(sp.get("levels", self.rng.choice([5, 6])))
        y0, y1 = 470.0, self.FINISH - 60
        h = (y1 - y0) / k
        kinds = {"pegs": ["pegs"] * k, "spinners": ["spinners"] * k, "ramps": ["plain"] * k,
                 "mixed": [self.rng.choice(["pegs", "spinners", "plain"]) for _ in range(k)]}[self.layout]
        for i in range(k):
            ya = y0 + i * h
            drop = h * self.rng.uniform(0.5, 0.68)
            gap = self.rng.uniform(120, 150)
            right = i % 2 == 0  # top sağa doğru yuvarlanır, sağ uçtaki boşluktan düşer
            a, b = ((self.X0, ya), (self.X1 - gap, ya + drop)) if right else ((self.X1, ya), (self.X0 + gap, ya + drop))
            s_ = pymunk.Segment(sb, a, b, 5)
            s_.elasticity, s_.friction, s_.collision_type = 0.35, 0.6, WALL
            self.space.add(s_)
            self.statics.append((a, b))
            if i == k - 1:
                continue
            kind = kinds[i]
            if kind == "pegs":  # düşme bölgesinde saptırıcı çivi
                gx = (self.X1 - gap / 2) if right else (self.X0 + gap / 2)
                gy = ya + drop + (h - drop) * 0.55
                c = pymunk.Circle(sb, 7, (gx + self.rng.uniform(-12, 12), gy))
                c.elasticity, c.friction, c.collision_type = 0.7, 0.2, WALL
                self.space.add(c)
                self.statics.append(("peg", (c.offset.x, c.offset.y), 7))
            elif kind == "spinners":  # rampanın ortasında, ucu top boyunda yüzeyi süpüren kürek
                t = self.rng.uniform(0.35, 0.65)
                px, py = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
                L = 52
                body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
                body.position = (px, py - L - 22)
                body.angle = self.rng.uniform(0, math.pi)
                # alt uç yokuş aşağı gidecek yönde döner (topu ileri fırlatır, geri yollamaz)
                sign = -1 if right else 1
                body.angular_velocity = sign * self.rng.uniform(2.0, 3.4)
                shapes = []
                for j in range(2):
                    ang = j * math.pi / 2
                    seg = pymunk.Segment(body, (-L * math.cos(ang), -L * math.sin(ang)),
                                         (L * math.cos(ang), L * math.sin(ang)), 5)
                    seg.elasticity, seg.friction, seg.collision_type = 0.6, 0.3, WALL
                    shapes.append(seg)
                self.space.add(body, *shapes)
                self.spinners.append((body, shapes))
        cols = self.rng.sample(PALETTE, self.n)
        xs = [self.X0 + 70 + i * 46 for i in range(self.n)]
        self.rng.shuffle(cols)
        self.order: list = []
        for x, col in zip(xs, cols):
            self.add_ball((x, 400 - self.rng.uniform(0, 30)), (self.rng.uniform(-20, 60), 0), 17, col,
                          elasticity=0.4, friction=0.5)
        self.space.on_collision(BALL, WALL, begin=lambda a, s, d: self._clack(a))
        self.space.on_collision(BALL, BALL, begin=lambda a, s, d: self._clack(a))
        self.vmax = 1100
        self.first_t = None
        self.last_move = 0.0
        self._prev = {}

    def _clack(self, arb):
        if arb.is_first_contact and arb.total_ke > 4e4:
            self.sound(self.rng.randrange(8), min(1.0, arb.total_ke / 4e5))

    def rules(self):
        moved = 0.0
        for bid, b in self.balls.items():
            p = b["body"].position
            q = self._prev.get(bid)
            if q:
                moved = max(moved, abs(p.x - q[0]) + abs(p.y - q[1]))
            self._prev[bid] = (p.x, p.y)
            if bid not in self.order and p.y > self.FINISH:
                self.order.append(bid)
                self.sound(9 if len(self.order) == 1 else 6, 1.0)
            if not (self.X0 - 30 < p.x < self.X1 + 30) or p.y > self.FLOOR + 40:
                self.errors.append(f"top parkurdan çıktı t={self.t:.2f}")
        if moved > 1.5:
            self.last_move = self.t
        if self.t - self.last_move > 4.0 and len(self.order) < self.n:
            self.invalid = "toplar takıldı"
            return
        if self.order and self.first_t is None:
            self.first_t = self.t
        if len(self.order) == self.n or (self.order and self.t - self.first_t > 5.0):
            self.result = {"winner": NAMES[self.balls[self.order[0]]["color"]], "order":
                           [NAMES[self.balls[k]["color"]] for k in self.order], "time": round(self.first_t, 1)}

    def max_seconds(self):
        return 42.0

    def question(self):
        return "Which ball wins?"

    def counter(self):
        k = len(self.order) if self.result is None else len(self.result["order"])
        return "FINISHED", f"{k} / {self.n}", float(k)

    def recount(self):
        return float(sum(1 for b in self.balls.values() if b["body"].position.y > self.FINISH)
                     if self.result is None else len(self.result["order"]))

    def result_text(self):
        w = self.result["winner"]
        col = next(c for c, n in NAMES.items() if n == w)
        return f"{w} WINS!", col

    def draw(self, cv):
        cv.line((self.X0 + 5, self.FINISH), (self.X1 - 5, self.FINISH), GREEN, width=3)
        for s in self.statics:
            if s[0] == "peg":
                cv.ring(s[1], s[2], PURPLE, width=3)
            else:
                cv.line(s[0], s[1], PURPLE, width=6)
        for body, shapes in self.spinners:
            for sh in shapes:
                a = body.local_to_world(sh.a)
                b = body.local_to_world(sh.b)
                cv.line((a.x, a.y), (b.x, b.y), TEAL, width=8)
        self.draw_balls(cv, width=4)
        if self.t < 2.5:  # başlangıçta renkler
            for b in self.balls.values():
                p = b["body"].position
                cv.text((p.x, p.y - 42), NAMES[b["color"]][0], 26, b["color"])

    def rules_text(self):
        return {"tr": f"{self.n} renkli top aynı anda bırakılır, zikzak rampalı {self.spec['layout']} parkurundan yerçekimiyle iner. "
                      "Bitiş çizgisini ilk geçen kazanır. Başlangıç konumları seed'e göre karışık.",
                "en": f"{self.n} marbles drop through a {self.spec['layout']} course; first across the line wins"}


# ============================================================ C. Perfect Fit
class Fit(Sim):
    kind = "fit"
    trail_decay, trail_gain = 0.8, 0.15
    end_hold = 3.2

    def build(self):
        sp = self.spec
        self.space.gravity = (0, 980)
        self.space.iterations = 30
        kind = sp.get("container", "box")
        sb = self.space.static_body
        rim = 960.0
        if kind == "box":
            pts = [(300, rim), (300, 1440), (780, 1440), (780, rim)]
        elif kind == "funnel":
            pts = [(220, rim), (470, 1440), (610, 1440), (860, rim)]
        elif kind == "bowl":
            pts = [(x, rim + (y - rim) * 1.45) for x, y in arc_points((540, rim), 330, math.pi, 0, 36)]
        elif kind == "steps":
            pts = [(260, rim), (260, 1200), (400, 1200), (400, 1440), (680, 1440), (680, 1200), (820, 1200), (820, rim)]
        else:
            raise ValueError(kind)
        self.container = pts
        _seg_chain(self.space, sb, pts, radius=6, elasticity=0.1, friction=0.7)
        self.rim = rim
        self.inside_poly = pts + [pts[0]]
        self.shapes_mix = sp.get("pieces", ["square", "triangle", "pentagon", "circle"])
        self.dropper = sp.get("dropper", "center")
        area = abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))) / 2
        packing = float(sp.get("packing", 0.6))
        cap = float(sp.get("capacity", 50))  # kabın yaklaşık alacağı şekil sayısı; parça boyu buna göre
        size = float(sp.get("size") or math.sqrt(area * packing / (cap * 0.8)))
        self.size = size
        cap = area * packing / (size * size * 0.8)
        self.N = int(sp.get("count") or max(20, round(cap * self.rng.uniform(0.88, 1.15))))
        self.interval = float(sp.get("interval", 0.42))
        self.dropped = 0
        self.pieces: dict[int, dict] = {}
        self.missed = 0
        self.calm_since = None
        self.space.on_collision(PIECE, WALL, begin=lambda a, s, d: self._clack(a))
        self.space.on_collision(PIECE, PIECE, begin=lambda a, s, d: self._clack(a))
        self.vmax = 1400

    def _clack(self, arb):
        if arb.is_first_contact and arb.total_ke > 2e5:
            self.sound(self.rng.randrange(10), min(1.0, arb.total_ke / 3e6))

    def _new_piece(self):
        kind = self.rng.choice(self.shapes_mix)
        s = self.size * self.rng.uniform(0.75, 1.25)
        if self.dropper == "center":
            x = 540 + self.rng.uniform(-30, 30)
        elif self.dropper == "sweep":
            x = 540 + 220 * math.sin(self.t * 1.7)
        else:
            x = 540 + (180 if self.dropped % 2 else -180) + self.rng.uniform(-20, 20)
        y = 470
        mass = s * s / 1000
        if kind == "circle":
            body = pymunk.Body(mass, pymunk.moment_for_circle(mass, 0, s / 2))
            sh = pymunk.Circle(body, s / 2)
            verts = None
        else:
            n = {"square": 4, "triangle": 3, "pentagon": 5, "bar": 4}[kind]
            if kind == "bar":
                verts = [(-s, -s / 4), (s, -s / 4), (s, s / 4), (-s, s / 4)]
            else:
                verts = regular_polygon((0, 0), s / 1.6, n, self.rng.uniform(0, math.pi))
            body = pymunk.Body(mass, pymunk.moment_for_poly(mass, verts))
            sh = pymunk.Poly(body, verts, radius=1)
        body.position = (x, y)
        body.angle = self.rng.uniform(0, math.pi)
        body.velocity = (0, 120)
        sh.elasticity, sh.friction, sh.collision_type = 0.1, 0.7, PIECE
        self.space.add(body, sh)
        col = {"square": TEAL, "triangle": PINK, "pentagon": PURPLE, "circle": GREEN, "bar": YELLOW}[kind]
        self.pieces[self.dropped] = {"body": body, "shape": sh, "kind": kind, "color": col, "verts": verts,
                                     "r": s / 2}
        self.dropped += 1
        self.sound(4, 0.25)

    def is_inside(self, p) -> bool:
        x, y = p.body.position if hasattr(p, "body") else p
        return y > self.rim + 4 and point_in_poly(x, y, self.inside_poly)

    def inside_count(self) -> int:
        return sum(1 for p in self.pieces.values() if self.is_inside(p["body"].position))

    def rules(self):
        if self.dropped < self.N and self.t >= self.dropped * self.interval + 0.3:
            self._new_piece()
        for k, p in list(self.pieces.items()):
            y = p["body"].position.y
            if y > 2050:
                self.space.remove(p["body"], p["shape"])
                del self.pieces[k]
                self.missed += 1
        if self.dropped >= self.N:
            vmax = max((p["body"].velocity.length for p in self.pieces.values()), default=0)
            if vmax < 25:
                self.calm_since = self.calm_since or self.t
            else:
                self.calm_since = None
            last = self.N * self.interval
            if (self.calm_since and self.t - self.calm_since > 0.8) or self.t > last + 6:
                k = self.inside_count()
                self.result = {"inside": k, "total": self.N, "all": k == self.N, "missed": self.missed}

    def snapshot(self):
        return (round(self.t, 4), self.counter()[1],
                tuple((k, round(p["body"].position.x, 2), round(p["body"].position.y, 2), round(p["body"].angle, 3))
                      for k, p in sorted(self.pieces.items())))

    def max_seconds(self):
        return self.N * self.interval + 10

    def question(self):
        return f"Will all {self.N} shapes fit?"

    def counter(self):
        k = self.inside_count() if self.result is None else self.result["inside"]
        return "INSIDE", f"{k} / {self.N}", float(k)

    def recount(self):
        return float(sum(1 for p in self.pieces.values() if self.is_inside(p["body"].position))
                     if self.result is None else self.result["inside"])

    def result_text(self):
        r = self.result
        return ("ALL OF THEM FIT!", GREEN) if r["all"] else (f"ONLY {r['inside']} FIT", PINK)

    def draw(self, cv):
        cv.poly(self.container, TEAL, width=7, close=False)
        # ağız çizgisi (kesik)
        x0, x1 = self.container[0][0], self.container[-1][0]
        x = x0
        while x < x1:
            cv.line((x, self.rim), (min(x + 18, x1), self.rim), DIM, width=2)
            x += 34
        for p in self.pieces.values():
            b = p["body"]
            if p["verts"] is None:
                cv.ring((b.position.x, b.position.y), p["r"], p["color"], width=4)
            else:
                pts = [(v.rotated(b.angle) + b.position) for v in map(pymunk.Vec2d, *zip(*p["verts"]))]
                cv.poly([(q.x, q.y) for q in pts], p["color"], width=4)
            # iz yerine hafif hareket izi
            cv.dot((b.position.x, b.position.y), 3, p["color"], trail=True)

    def rules_text(self):
        return {"tr": f"{self.N} şekil ({', '.join(self.shapes_mix)}) {self.interval:.2f} sn arayla "
                      f"{self.dropper} düşürücüden {self.spec['container']} kabına düşer. Ağız çizgisinin altında ve "
                      "kabın içinde duran şekil sayılır. Sayı kap alanından tahminle seçilir, sonuç simülasyonla belli olur.",
                "en": f"{self.N} shapes drop into a {self.spec['container']} container; only shapes resting below "
                      "the rim count"}


# ============================================================ D. Impossible Escape
class Escape(Sim):
    kind = "escape"
    C = (540.0, 1000.0)
    trail_decay, trail_gain = 0.95, 0.5

    def build(self):
        sp = self.spec
        self.rule = sp.get("rule", "gaps")
        self.space.gravity = (0, float(sp.get("gravity", 500)))
        K = int(sp.get("rings", 3))
        shape = sp.get("shape", "circle")
        self.limit = float(sp.get("limit", 32))
        r_out = 420.0
        r_in = 150.0 if K > 1 else r_out
        self.rings = []
        for i in range(K):
            r = r_in + i * (r_out - r_in) / (K - 1) if K > 1 else r_out
            gap = math.radians(self.rng.uniform(26, 42))
            n = {"circle": 64, "hexagon": 6, "square": 4, "octagon": 8}[shape]
            pts = self._ring_pts(r, n, gap)
            body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
            body.position = self.C
            body.angle = self.rng.uniform(0, 2 * math.pi)
            body.angular_velocity = (1 if i % 2 == 0 else -1) * self.rng.uniform(0.5, 1.5)
            shapes = []
            for a, b in zip(pts, pts[1:]):
                s = pymunk.Segment(body, a, b, 5)
                s.elasticity, s.friction, s.collision_type = 1.0, 0.0, WALL
                shapes.append(s)
            self.space.add(body, *shapes)
            self.rings.append({"r": r, "body": body, "shapes": shapes, "alive": True, "fade": 1.0,
                               "color": gradient(i / max(1, K - 1))})
        M = int(sp.get("balls", 6)) if self.rule == "gaps" else int(sp.get("balls", 1))
        self.M = M
        ghost = not sp.get("collide", False)
        for j in range(M):
            a = self.rng.uniform(0, 2 * math.pi)
            self.add_ball((self.C[0] + self.rng.uniform(-30, 30), self.C[1] + self.rng.uniform(-30, 30)),
                          (420 * math.cos(a), 420 * math.sin(a)), 11, PALETTE[j % len(PALETTE)], ghost=ghost)
        self.escaped: set = set()
        self.broken = 0
        self.space.on_collision(BALL, WALL, begin=lambda a, s, d: self.sound(self.rng.randrange(6), 0.3))
        self.vmax = 850

    def _ring_pts(self, r, n, gap):
        if n == 64:
            return arc_points((0, 0), r, gap / 2, 2 * math.pi - gap / 2, 60)
        # çokgen: köşeleri dolaşıp boşluğu açı aralığından çıkar
        out = []
        steps = 120
        corners = regular_polygon((0, 0), r, n, 0)
        for i in range(steps + 1):
            a = gap / 2 + (2 * math.pi - gap) * i / steps
            # çokgen kenarı üzerinde a açısındaki nokta
            k = int((a % (2 * math.pi)) / (2 * math.pi / n))
            p1, p2 = corners[k % n], corners[(k + 1) % n]
            dx, dy = math.cos(a), math.sin(a)
            ex, ey = p2[0] - p1[0], p2[1] - p1[1]
            den = dx * ey - dy * ex
            t = (p1[0] * ey - p1[1] * ex) / den if den else r
            out.append((dx * t, dy * t))
        return out

    def rules(self):
        cx, cy = self.C
        outer = max(r["r"] for r in self.rings if r["alive"]) if any(r["alive"] for r in self.rings) else 0
        for bid, b in list(self.balls.items()):
            p = b["body"].position
            d = math.hypot(p.x - cx, p.y - cy)
            if self.rule == "shatter":
                for ring in self.rings:
                    if ring["alive"] and d > ring["r"] + 14:
                        ring["alive"] = False
                        self.space.remove(*ring["shapes"])
                        self.broken += 1
                        self.sound(9, 1.0)
            if bid not in self.escaped and d > (self.rings[-1]["r"] + 25):
                self.escaped.add(bid)
                self.sound(8, 0.9)
            if not (-60 < p.x < 1140 and -60 < p.y < 1980):
                if bid not in self.escaped:
                    self.errors.append(f"kaçmadan kadraj dışı t={self.t:.2f}")
                self.remove_ball(bid)
        for ring in self.rings:
            if not ring["alive"]:
                ring["fade"] = max(0.0, ring["fade"] - 0.06)
        if self.rule == "gaps" and len(self.escaped) == self.M:
            self.result = {"escaped": self.M, "total": self.M, "all": True, "time": round(self.t, 1)}
        if self.rule == "shatter" and self.broken == len(self.rings):
            self.result = {"broken": self.broken, "total": len(self.rings), "all": True, "time": round(self.t, 1)}

    def timeout(self):
        if self.rule == "gaps":
            self.result = {"escaped": len(self.escaped), "total": self.M, "all": False, "time": round(self.t, 1)}
        else:
            self.result = {"broken": self.broken, "total": len(self.rings), "all": False, "time": round(self.t, 1)}

    def max_seconds(self):
        return self.limit

    def question(self):
        if self.rule == "gaps":
            return f"Will all {self.M} balls escape?" if self.M > 1 else "Can it escape?"
        return f"Can it break all {len(self.rings)} rings?"

    def counter(self):
        if self.rule == "gaps":
            k = len(self.escaped) if self.result is None else self.result["escaped"]
            return "ESCAPED", f"{k} / {self.M}", float(k)
        k = self.broken if self.result is None else self.result["broken"]
        return "RINGS BROKEN", f"{k} / {len(self.rings)}", float(k)

    def recount(self):
        if self.result is not None:
            return float(self.result.get("escaped", self.result.get("broken")))
        if self.rule == "gaps":
            return float(len(self.escaped))
        return float(sum(1 for r in self.rings if not r["alive"]))

    def result_text(self):
        r = self.result
        if self.rule == "gaps":
            if r["all"]:
                return ("ALL ESCAPED!" if self.M > 1 else "IT ESCAPED!"), GREEN
            return f"{r['escaped']} OF {r['total']} ESCAPED", PINK
        return ("ALL RINGS BROKEN!", GREEN) if r["all"] else (f"{r['broken']} OF {r['total']} BROKEN", PINK)

    def draw(self, cv):
        for ring in self.rings:
            if ring["fade"] <= 0:
                continue
            body = ring["body"]
            col = tuple(int(c * ring["fade"]) for c in ring["color"])
            pts = [body.local_to_world(s.a) for s in ring["shapes"]] + [body.local_to_world(ring["shapes"][-1].b)]
            cv.poly([(q.x, q.y) for q in pts], col, width=6, close=False)
        self.draw_balls(cv)

    def rules_text(self):
        base = (f"{len(self.rings)} {self.spec.get('shape', 'circle')} halka, her biri bir boşlukla zıt yönlerde döner; "
                f"yerçekimi {self.spec.get('gravity', 500)}, toplar esnek seker, süre {self.limit:.0f} sn. ")
        if self.rule == "gaps":
            return {"tr": base + f"{self.M} top merkezde başlar; en dış halkanın dışına çıkan kaçmış sayılır.",
                    "en": f"{self.M} balls start inside {len(self.rings)} spinning rings with gaps"}
        return {"tr": base + "Bir top bir halkanın dışına çıktığında o halka kırılır.",
                "en": f"a ball inside {len(self.rings)} spinning rings; each ring breaks when the ball gets past it"}


FORMATS = {"multiply": Multiply, "race": Race, "fit": Fit, "escape": Escape}
