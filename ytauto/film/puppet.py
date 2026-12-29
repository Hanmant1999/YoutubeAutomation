"""Jointed 2D characters drawn with skia. Units: an adult is about 205 tall, feet at (0, 0), y grows downwards.
Characters are drawn facing right; `face=-1` mirrors them.

Angles are in degrees, 0 = hanging down, positive = forward. Arms: shoulder a1, elbow bend a2.
wn / wf bend the wrists. Legs: thigh t, knee bend k. The body is lowered automatically so the lowest foot or knee touches the ground.
"""
import math

import skia

OUT = (46, 30, 34)
UP_ARM, LOW_ARM, THIGH, SHIN = 33, 31, 43, 43

BASE = dict(lean=0, head=0, a1n=6, a2n=10, a1f=-6, a2f=10, wn=0, wf=0, tn=3, kn=2, tf=-4, kf=2, dy=0)
POSES = {
    "idle": {},
    "bag": dict(a1n=18, a2n=70),
    "point": dict(a1n=86, a2n=4, lean=3, head=-2),
    "offer": dict(a1n=58, a2n=26, a1f=48, a2f=34, lean=5),
    "hold": dict(a1n=34, a2n=72, a1f=28, a2f=80, head=8),
    "read": dict(a1n=38, a2n=78, a1f=30, a2f=88, head=6),
    "cry": dict(a1n=58, a2n=112, wn=16, a1f=4, a2f=20, head=16, lean=7),
    "shock": dict(a1n=40, a2n=112, a1f=30, a2f=116, lean=-7, head=-5),
    "plead": dict(a1n=30, a2n=96, wn=34, a1f=55, a2f=57, wf=48, lean=8, head=8),
    "wave": dict(a1n=80, a2n=62, head=-4),
    "think": dict(a1n=44, a2n=116, a1f=18, a2f=74, head=5),
    "comfort": dict(a1n=56, a2n=16, wn=4, a1f=20, a2f=40, lean=10, head=8),
    "bless": dict(a1n=121, a2n=6, wn=-46, a1f=10, a2f=30, lean=6, head=8),
    "cheer": dict(a1n=132, a2n=20, a1f=-130, a2f=-20, head=-6),
    "salute": dict(a1n=100, a2n=93, wn=12),
    "heart": dict(a1n=-56, a2n=164, wn=6, a1f=6, a2f=16, head=7),
    "sit": dict(tn=86, kn=84, tf=80, kf=80, a1n=32, a2n=42, a1f=26, a2f=46),
    "sit_read": dict(tn=86, kn=84, tf=80, kf=80, a1n=38, a2n=78, a1f=30, a2f=88, head=8),
    "sit_cry": dict(tn=86, kn=84, tf=80, kf=80, a1n=54, a2n=112, a1f=26, a2f=46, head=18, lean=10),
    "sit_write": dict(tn=86, kn=84, tf=80, kf=80, a1n=48, a2n=46, a1f=30, a2f=56, head=14, lean=12),
    "sit_offer": dict(tn=86, kn=84, tf=80, kf=80, a1n=60, a2n=26, a1f=26, a2f=46, lean=5),
    "sit_bless": dict(tn=86, kn=84, tf=80, kf=80, a1n=74, a2n=8, a1f=26, a2f=46, lean=14, head=8),
    "sit_heart": dict(tn=86, kn=84, tf=80, kf=80, a1n=-56, a2n=164, wn=6, a1f=26, a2f=46, head=10),
    "kneel": dict(tn=88, kn=90, tf=-4, kf=88, a1n=30, a2n=96, wn=34, a1f=55, a2f=57, wf=48, head=16, lean=10),
    "kneel_cry": dict(tn=88, kn=90, tf=-4, kf=88, a1n=54, a2n=116, a1f=30, a2f=60, head=20, lean=14),
}

# Hands: one row per finger (thumb, index, middle, ring, little) = (direction, bend, length). Direction is in degrees from
# the line of the forearm, positive towards the thumb side; a short length is a finger curled in.
SHAPES = {
    "relax": ((16, 8, .9), (7, 16, .86), (3, 18, .86), (-1, 20, .84), (-5, 22, .82)),
    "open": ((50, -10, 1), (13, 0, 1), (3, 0, 1), (-8, 0, 1), (-21, 0, 1)),
    "soft": ((44, -8, 1), (12, 8, .95), (4, 10, .95), (-5, 12, .92), (-14, 14, .9)),
    "flat": ((18, -6, .95), (2, 0, 1), (0, 0, 1), (-2, 1, 1), (-4, 4, 1)),
    "point": ((-34, -20, .8), (2, 0, 1.08), (0, 0, .34), (0, 0, .32), (0, 0, .3)),
    "fist": ((-48, -14, .9), (0, 0, .36), (0, 0, .36), (0, 0, .34), (0, 0, .3)),
    "pinch": ((20, -14, 1), (14, 14, .84), (8, 10, .66), (2, 6, .5), (0, 4, .4)),
}
HANDS = {"point": ("point", "relax"), "offer": ("soft", "soft"), "hold": ("pinch", "pinch"), "read": ("pinch", "pinch"),
         "cry": ("flat", "relax"), "shock": ("open", "open"), "plead": ("flat", "flat"), "wave": ("open", "relax"),
         "think": ("point", "relax"), "comfort": ("flat", "soft"), "bless": ("flat", "relax"), "cheer": ("open", "open"),
         "salute": ("flat", "relax"), "heart": ("flat", "relax"), "run": ("fist", "fist"), "kneel": ("flat", "flat"),
         "sit_read": ("pinch", "pinch"), "sit_cry": ("flat", "relax"), "sit_write": ("pinch", "flat"),
         "sit_offer": ("soft", "relax"), "sit_heart": ("flat", "relax"), "kneel_cry": ("flat", "soft")}
GRIP = {"letter": "pinch", "envelope": "pinch", "pen": "pinch", "plate": "flat", "torch": "fist"}
KNUCKLES = ((4.6, 4.5, 10.5), (4.9, 11.6, 10.5), (1.7, 12.8, 11.8), (-1.6, 12.3, 10.8), (-4.7, 10.8, 8.4))   # x, y, length

# brow: (inner raise, outer raise), eye opening, mouth curve (+ smile), pupil size
EMO = {
    "neutral": (0, 0, 1.0, 0.15), "happy": (1.5, 2, 0.85, 1.0), "sad": (5, -2.5, 0.72, -0.75),
    "cry": (6, -3, 0.35, -0.95), "shock": (6, 6, 1.35, -0.25), "fear": (6, 0, 1.2, -0.5),
    "angry": (-5, 3, 0.8, -0.6), "tender": (3, -0.5, 0.62, 0.65), "worry": (4.5, -1, 0.95, -0.35),
}

CAST = {
    "postman": dict(size=1.0, head=1.0, skin=(196, 138, 98), hair=(238, 238, 236), top=(184, 148, 92), leg=(150, 116, 70),
                    shoe=(70, 46, 36), sleeve="short", cap=(150, 110, 62), glasses=True, moustache=(244, 244, 242), bag=True,
                    old=True, style="cap"),
    "grandma": dict(size=0.93, head=1.0, skin=(204, 150, 112), hair=(226, 226, 230), top=(150, 52, 62), leg=(246, 238, 220),
                    border=(176, 48, 58), shoe=(120, 80, 60), sleeve="short", skirt="sari", old=True, style="pallu"),
    "girl": dict(size=0.66, head=1.34, skin=(206, 148, 104), hair=(38, 26, 30), top=(240, 176, 52), leg=(206, 148, 104),
                 skirt="frock", skirtc=(222, 84, 78), shoe=(150, 40, 50), sleeve="short", ribbon=(226, 58, 72), style="braids"),
    "clerk": dict(size=0.99, head=1.0, skin=(188, 130, 90), hair=(40, 34, 40), top=(236, 236, 240), vest=(88, 108, 96),
                  leg=(72, 78, 98), shoe=(44, 36, 40), sleeve="long", glasses=True, moustache=(48, 38, 42), style="short"),
    "soldier": dict(size=1.04, head=0.97, skin=(190, 132, 92), hair=(36, 28, 30), top=(98, 112, 72), leg=(86, 98, 64),
                    shoe=(40, 34, 32), sleeve="long", cap=(70, 84, 54), style="beret", pack=True),
}

CAST["postman_home"] = {**{k: v for k, v in CAST["postman"].items() if k not in ("cap", "bag")}, "style": "short",
                        "top": (112, 134, 150), "leg": (108, 92, 84)}


# Everyday people for the story Shorts (ytauto/story/actors.py picks one by age and gender, and recolours the clothes)
CAST.update({
    "boy": dict(size=0.68, head=1.32, skin=(200, 142, 100), hair=(36, 26, 28), top=(236, 132, 52), leg=(92, 84, 110),
                shoe=(96, 62, 46), sleeve="short", style="short"),
    "young_man": dict(size=1.0, head=1.02, skin=(194, 136, 96), hair=(34, 26, 30), top=(70, 130, 180), leg=(62, 70, 96),
                      shoe=(52, 40, 40), sleeve="long", style="short"),
    "man": dict(size=1.0, head=1.0, skin=(182, 124, 86), hair=(42, 34, 38), top=(226, 214, 186), leg=(240, 234, 220),
                shoe=(104, 68, 46), sleeve="long", moustache=(44, 34, 38), style="short"),
    "old_man": dict(size=0.95, head=1.0, skin=(192, 136, 98), hair=(236, 236, 236), top=(238, 232, 216), leg=(244, 240, 230),
                    shoe=(104, 68, 46), sleeve="long", moustache=(244, 244, 242), glasses=True, old=True, style="short"),
    "young_woman": dict(size=0.94, head=1.06, skin=(208, 152, 112), hair=(36, 26, 30), top=(196, 62, 104), leg=(246, 214, 120),
                        shoe=(120, 60, 60), sleeve="long", ribbon=(250, 190, 70), style="braids"),
    "woman": dict(size=0.94, head=1.0, skin=(202, 146, 106), hair=(40, 28, 32), top=(120, 48, 96), leg=(226, 120, 64),
                  border=(250, 206, 96), shoe=(120, 80, 60), sleeve="short", skirt="sari", style="pallu"),
})



def _like(base: str, **changes) -> dict:
    return {**CAST[base], **changes}


# Cast of stories/babuji-ka-jhooth.film.txt, usable in any film
_GREY = (150, 146, 148)
CAST.update({
    "student": _like("young_woman", top=(74, 128, 190), leg=(240, 236, 226), ribbon=(200, 60, 70)),
    "roommate": _like("young_woman", top=(38, 150, 140), leg=(60, 66, 96), ribbon=(240, 180, 60), skin=(222, 172, 134)),
    "officer": _like("young_woman", top=(246, 244, 238), leg=(44, 58, 100), ribbon=(44, 58, 100), glasses=True),
    "coolie": _like("man", top=(200, 44, 44), leg=(236, 230, 214), hair=_GREY, moustache=_GREY, sleeve="short", old=True),
    "coolie_load": _like("man", top=(200, 44, 44), leg=(236, 230, 214), hair=_GREY, moustache=_GREY, sleeve="short", old=True, load=True),
    "coolie_friend": _like("man", top=(200, 44, 44), leg=(120, 130, 150), hair=(60, 50, 52), moustache=(60, 50, 52), sleeve="short",
                           size=1.05, skin=(168, 112, 78)),
    "father_old": _like("old_man", glasses=False),
    "teacher": _like("old_man", vest=(116, 84, 60)),
    "moneylender": _like("man", size=1.05, top=(140, 40, 60), vest=(214, 164, 60), leg=(244, 238, 222), skin=(204, 150, 110)),
    "clerk_old": _like("clerk", hair=_GREY, moustache=_GREY, old=True),
    "guard": {k: v for k, v in CAST["postman"].items() if k != "bag"},
    "doctor": _like("young_man", top=(244, 246, 248), glasses=True),
    "panel_man": _like("clerk", vest=(50, 54, 70), hair=(230, 230, 230), moustache=(230, 230, 230), old=True),
    "panel_woman": _like("woman", top=(60, 70, 110), leg=(110, 130, 180), border=(230, 230, 240)),
    "girl_blue": _like("girl", top=(90, 150, 210), skirtc=(60, 80, 140), ribbon=(250, 200, 60)),
})


def mul(c, tint):
    return tuple(int(a * b) for a, b in zip(c, tint))


def col(c, a=255):
    return skia.Color(int(c[0]), int(c[1]), int(c[2]), a)


def lerp_pose(a: dict, b: dict, k: float) -> dict:
    return {**{n: a[n] + (b[n] - a[n]) * k for n in BASE}, **{h: lerp_hand(a[h], b[h], k) for h in ("hn", "hf")}}


def lerp_hand(a: tuple, b: tuple, k: float) -> tuple:
    return tuple(tuple(x + (y - x) * k for x, y in zip(p, q)) for p, q in zip(a, b))


def pose(name: str, t: float = 0.0, phase: float | None = None) -> dict:
    """Pose at time t, with its own small motion. phase (radians) = walking/running cycle."""
    p = {**BASE, **POSES.get(name, {})}
    p["hn"], p["hf"] = (SHAPES[h] for h in HANDS.get(name, ("relax", "relax")))
    if name in ("walk", "run") and phase is not None:
        s, amp = math.sin(phase), (27 if name == "walk" else 44)
        p.update(tn=amp * s, tf=-amp * s, kn=8 + (46 if name == "walk" else 80) * max(0, math.cos(phase)),
                 kf=8 + (46 if name == "walk" else 80) * max(0, -math.cos(phase)),
                 a1n=-amp * 0.8 * s, a1f=amp * 0.8 * s, a2n=20 - 12 * s if name == "walk" else 80,
                 a2f=20 + 12 * s if name == "walk" else 80, wn=8 * math.cos(phase), wf=-8 * math.cos(phase),
                 lean=4 if name == "walk" else 14, dy=-(0 if name == "walk" else 7 * abs(math.cos(phase))))
        return p
    p["lean"] += 0.7 * math.sin(t * 1.5)                         # breathing
    p["a1n"] += 1.6 * math.sin(t * 1.5 + 1)
    if name == "wave":
        k = 0.45 + 0.55 * min(max(0.8 + 1.5 * math.sin(t * 1.3), 0), 1)        # a few waves, then a short rest
        p["a1n"] += 4 * k * math.sin(t * 7.5 + 0.5)
        p["a2n"] += 20 * k * math.sin(t * 7.5)
        p["wn"] += 19 * k * math.sin(t * 7.5 - 0.8)                           # the wrist follows the forearm
        p["head"] += 2 * math.sin(t * 3.75)
    elif name in ("cry", "sit_cry", "kneel_cry"):                # sobbing
        p["lean"] += 1.6 * abs(math.sin(t * 5))
        p["head"] += 2.2 * math.sin(t * 5)
    elif name == "sit_write":
        p["a1n"] += 2.2 * math.sin(t * 8)
        p["a2n"] += 3 * math.sin(t * 11 + 1)
    elif name == "cheer":
        p["dy"] = -26 * abs(math.sin(t * 5.5))
        p["tn"], p["tf"] = 14, -14
        p["a2n"] += 12 * math.sin(t * 11)
        p["a2f"] -= 12 * math.sin(t * 11)
    elif name == "bless":
        p["a2n"] += 4 * math.sin(t * 2.5)
    return p


def _pt(x, y, ang, ln):
    r = math.radians(ang)
    return x + math.sin(r) * ln, y + math.cos(r) * ln


def _hull(circles):
    """Smooth outline around circles [(x, y, r)] (used for cloth)."""
    pts = sorted({(round(x + r * math.cos(a * math.pi / 10), 2), round(y + r * math.sin(a * math.pi / 10), 2))
                  for x, y, r in circles for a in range(20)})

    def half(it):
        h = []
        for p in it:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(p)
        return h[:-1]
    path = skia.Path()
    path.addPoly([skia.Point(*p) for p in half(pts) + half(reversed(pts))], True)
    return path


class Puppet:
    def __init__(self, kind: str, tint=(1, 1, 1)):
        self.kind, self.s = kind, CAST[kind]
        self.c = {k: mul(v, tint) for k, v in self.s.items() if isinstance(v, tuple)}
        self.out, self.tint = mul(OUT, tint), tint
        self.white = mul((250, 248, 244), tint)

    # -- drawing helpers
    def _fill(self, cv, path, c, outline=3.0):
        cv.drawPath(path, skia.Paint(AntiAlias=True, Color=col(c)))
        if outline:
            cv.drawPath(path, skia.Paint(AntiAlias=True, Color=col(self.out), Style=skia.Paint.kStroke_Style,
                                         StrokeWidth=outline, StrokeJoin=skia.Paint.kRound_Join))

    def _limb(self, cv, pts, w, c, outline=True, w2=None):
        path = skia.Path()
        path.moveTo(*pts[0])
        for p in pts[1:]:
            path.lineTo(*p)
        for width, color in (((w + 5.5, self.out), (w, c)) if outline else ((w, c),)):
            cv.drawPath(path, skia.Paint(AntiAlias=True, Color=col(color), Style=skia.Paint.kStroke_Style, StrokeWidth=width,
                                         StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join))

    def _shade(self, c, k=0.84):
        return tuple(v * k for v in c)

    def _taper(self, cv, a, b, ra, rb, c):
        """A limb segment that narrows from radius ra to rb."""
        d = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
        nx, ny = (b[1] - a[1]) / d, (a[0] - b[0]) / d
        p = skia.Path()
        p.addPoly([skia.Point(a[0] + nx * ra, a[1] + ny * ra), skia.Point(b[0] + nx * rb, b[1] + ny * rb),
                   skia.Point(b[0] - nx * rb, b[1] - ny * rb), skia.Point(a[0] - nx * ra, a[1] - ny * ra)], True)
        paint = skia.Paint(AntiAlias=True, Color=col(c))
        cv.drawPath(p, paint)
        cv.drawCircle(*a, ra, paint)
        cv.drawCircle(*b, rb, paint)

    def _hand(self, cv, x, y, ang, shape, skin, item=None):
        """Palm, thumb and four jointed fingers; (x, y) = wrist, ang = where the fingers point. item() is drawn between
        the fingers and the thumb, so that the hand really holds it."""
        cv.save()
        cv.translate(x, y)
        cv.rotate(-ang)
        cv.scale(1.12, 1.12)
        line = self._shade(skin, 0.34)
        palm = skia.Path()
        palm.moveTo(-4, -1)
        palm.cubicTo(-6.6, 3, -7.2, 8, -6, 12)
        palm.cubicTo(-3, 14.6, 3, 15, 6, 12.4)
        palm.cubicTo(7.4, 8, 6.6, 3, 4, -1)
        palm.close()

        def stroke(c, w):
            return skia.Paint(AntiAlias=True, Color=col(c), Style=skia.Paint.kStroke_Style, StrokeWidth=w,
                              StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join)

        def finger(i):
            (bx, by, ln), (d, bend, k) = KNUCKLES[i], shape[i]
            mid = _pt(bx, by, d, ln * k * 0.52)
            tip = _pt(*mid, d + bend, ln * k * 0.48)
            p = skia.Path()
            p.moveTo(bx, by)
            p.quadTo(*mid, *tip)
            w = 4.5 if i == 0 else 3.5 if i == 4 else 4.0
            cv.drawPath(p, stroke(line, w + 2.4))
            cv.drawPath(p, stroke(skin, w))
        cv.drawPath(palm, stroke(line, 2.6))
        for i in (4, 3, 2, 1):
            finger(i)
        if item:
            cv.restore()
            item()
            cv.save()
            cv.translate(x, y)
            cv.rotate(-ang)
            cv.scale(1.12, 1.12)
            cv.drawPath(palm, stroke(line, 2.6))
        fill = skia.Paint(AntiAlias=True, Color=col(skin))
        cv.drawPath(palm, fill)
        cv.drawLine(0, -1.5, 0, 3, stroke(skin, 8.4))               # joins the wrist to the forearm
        finger(0)
        cv.drawCircle(3.4, 4.6, 2.9, fill)                        # ball of the thumb
        if shape[0][0] > 30:                                      # open palm: two soft creases
            for a, b, c in (((4.2, 10), (0.5, 8.5), (0.2, 3)), ((-4.8, 9.6), (-1, 11.4), (3, 11.2))):
                q = skia.Path()
                q.moveTo(*a)
                q.quadTo(*b, *c)
                cv.drawPath(q, stroke(self._shade(skin, 0.78), 1))
        cv.restore()

    def _arm(self, cv, sx, sy, a1, a2, far, hold=None, wrist=0.0, shape=SHAPES["relax"]):
        s, c = self.s, self.c
        k = 0.82 if far else 1
        ex, ey = _pt(sx, sy, a1, UP_ARM)
        hx, hy = _pt(ex, ey, a1 + a2, LOW_ARM)                # middle of the palm
        wr = _pt(ex, ey, a1 + a2, LOW_ARM - 5)
        skin, top = self._shade(c["skin"], k), self._shade(c["top"], k)
        for grow, c_ in ((2.6, self.out), (0, skin)):
            self._taper(cv, (sx, sy), (ex, ey), 6.8 + grow, 6 + grow, c_)
            self._taper(cv, (ex, ey), wr, 6.2 + grow, 4.3 + grow, c_)
        item = None
        if hold and not far:
            shape = SHAPES[GRIP[hold]]
            gx, gy = _pt(*wr, a1 + a2 + wrist, 12)
            item = lambda: self._item(cv, hold, gx, gy, a1 + a2)  # noqa: E731
        self._hand(cv, *wr, a1 + a2 + wrist, shape, skin, item)
        if s["sleeve"] == "long":
            wx, wy = _pt(ex, ey, a1 + a2, LOW_ARM - 14)
            self._limb(cv, [(sx, sy), (ex, ey), (wx, wy)], 15, top)
        else:
            mx, my = _pt(sx, sy, a1, UP_ARM * 0.62)
            self._limb(cv, [(sx, sy), (mx, my)], 17, top)
        return hx, hy

    def _item(self, cv, kind, x, y, ang):
        cv.save()
        cv.translate(x, y)
        if kind in ("letter", "envelope"):
            cv.rotate(-12)
            r = skia.Path()
            r.addRect(skia.Rect.MakeXYWH(-6, -30, 40, 30 if kind == "envelope" else 46))
            self._fill(cv, r, mul((252, 244, 220), self.tint), 2.2)
            ln = skia.Paint(AntiAlias=True, Color=col(mul((120, 110, 130), self.tint)), StrokeWidth=1.6)
            if kind == "letter":
                for i in range(5):
                    cv.drawLine(0, -22 + i * 7, 26 - (i % 2) * 6, -22 + i * 7, ln)
            else:
                cv.drawLine(-6, -30, 14, -12, ln)
                cv.drawLine(34, -30, 14, -12, ln)
        elif kind == "pen":
            cv.rotate(28)
            cv.drawLine(0, -16, 0, 12, skia.Paint(AntiAlias=True, Color=col(mul((40, 60, 140), self.tint)), StrokeWidth=4,
                                                  StrokeCap=skia.Paint.kRound_Cap))
        elif kind == "plate":
            p = skia.Path()
            p.addOval(skia.Rect.MakeXYWH(-14, -9, 54, 14))
            self._fill(cv, p, mul((190, 196, 204), self.tint), 2.4)
            p = skia.Path()
            p.addOval(skia.Rect.MakeXYWH(-4, -13, 34, 13))
            self._fill(cv, p, mul((226, 182, 112), self.tint), 2)
        elif kind == "torch":
            cv.drawCircle(4, 10, 46, skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeRadial(
                (4, 10), 46, [col((255, 214, 120), 190), col((255, 190, 80), 0)])))
            p = skia.Path()
            p.addRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(-7, 0, 22, 26), 5, 5))
            self._fill(cv, p, (255, 224, 140), 3)
            cv.drawLine(-4, 0, 12, 0, skia.Paint(AntiAlias=True, Color=col(self.out), StrokeWidth=5))
        cv.restore()

    def _leg(self, cv, hip, foot, knee, far):
        s, c = self.s, self.c
        k = 0.8 if far else 1
        shoe, legc = self._shade(c["shoe"], k), self._shade(c["leg"], k)
        p = skia.Path()
        p.addOval(skia.Rect.MakeXYWH(foot[0] - 8, foot[1] - 7, 27, 13))
        self._fill(cv, p, shoe)
        if s.get("skirt") != "sari":
            self._limb(cv, [hip, knee, (foot[0], foot[1] - 5)], 11 if s.get("skirt") else 18, legc)

    # -- the whole character
    def draw(self, cv, x, y, scale, face, p, emo="neutral", mouth=0.0, t=0.0, hold=None, look=0.0, nod=0.0, seat=None):
        s, c = self.s, self.c
        cv.save()
        cv.translate(x, y)
        cv.scale(scale * s["size"] * face, scale * s["size"])
        # legs relative to the hip, then lower the hip so the lowest point touches the ground
        kn, kf = _pt(5, 0, p["tn"], THIGH), _pt(-6, 0, p["tf"], THIGH)
        fn, ff = _pt(*kn, p["tn"] - p["kn"], SHIN), _pt(*kf, p["tf"] - p["kf"], SHIN)
        low = max(fn[1], ff[1], kn[1] + 6, kf[1] + 6)
        hy = -low + p["dy"]
        cv.translate(0, hy)
        hipn, hipf = (5, 0), (-6, 0)

        sh = _pt(0, -2, 180 - p["lean"], 60)          # shoulder centre
        a = math.radians(p["lean"])

        def torso(px, py):                            # local torso coordinates -> body
            return px * math.cos(a) - py * math.sin(a), px * math.sin(a) + py * math.cos(a)

        if s.get("pack"):
            pk = skia.Path()
            pk.addRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(-42, -62, 32, 50), 9, 9))
            self._fill(cv, pk, mul((92, 84, 54), self.tint))
        sf, sn = torso(-9, -54), torso(8, -54)
        if s["style"] == "pallu":                      # cloth falling behind the head and back
            b = _hull([(sh[0] - 4, sh[1] - 30, 25), (*torso(-12, -20), 16), (*torso(-12, 2), 13)])
            self._fill(cv, b, self._shade(c["leg"], 0.86))
        self._arm(cv, *sf, p["a1f"], p["a2f"], True, None, p["wf"], p["hf"])
        self._leg(cv, hipf, ff, kf, True)
        self._leg(cv, hipn, fn, kn, False)
        if s.get("skirt") == "sari":
            lo = skia.Op(_hull([(*hipn, 19), (*hipf, 19), (*kn, 17), (*kf, 17)]),
                         _hull([(*kn, 17), (*kf, 17), (fn[0] - 2, fn[1] - 13, 15), (ff[0] - 4, ff[1] - 13, 15)]),
                         skia.PathOp.kUnion_PathOp)
            self._fill(cv, lo, c["leg"])
            self._limb(cv, [(ff[0] - 14, ff[1] - 4), (fn[0] + 8, fn[1] - 4)], 6, c["border"], False)
            for i in range(3):                         # pleats
                q = 0.25 + i * 0.22
                cv.drawLine(kn[0] - 14 + 12 * i, kn[1] + 4, ff[0] + (fn[0] - ff[0]) * q + 4 * i - 6, fn[1] - 10,
                            skia.Paint(AntiAlias=True, Color=col(self._shade(c["leg"], 0.8)), StrokeWidth=2))
        elif s.get("skirt") == "frock":
            m = [(kn[0] * 0.9 + 6, kn[1] * 0.8 + 4, 16), (kf[0] * 0.9 - 7, kf[1] * 0.8 + 4, 16)]
            self._fill(cv, _hull([(0, -8, 16), *m]), c["skirtc"])

        body = skia.Path()
        pts = [(-19, 5), (-21, -24), (-22, -52), (-12, -64), (12, -64), (22, -52), (20, -24), (19, 5)]
        q = [torso(*pt) for pt in pts]
        body.moveTo(*q[0])
        for i in range(1, len(q)):
            body.lineTo(*q[i])
        body.close()
        self._limb(cv, [torso(0, -58), torso(0, -76)], 14, self._shade(c["skin"], 0.9))     # neck
        self._fill(cv, body, c["top"], 4)
        thin = skia.Paint(AntiAlias=True, Color=col(self._shade(c["top"], 0.7)), StrokeWidth=2.2)
        if s.get("vest"):
            v = skia.Path()
            for i, pt in enumerate([(-19, 4), (-21, -30), (-18, -60), (-4, -36), (6, -34), (16, -60), (20, -30), (19, 4)]):
                (v.moveTo if i == 0 else v.lineTo)(*torso(*pt))
            v.close()
            self._fill(cv, v, c["vest"], 2.6)
        elif s["style"] == "pallu":
            d = skia.Path()
            for i, pt in enumerate([(-20, 6), (-22, -50), (-10, -66), (4, -64), (21, -8), (19, 6)]):
                (d.moveTo if i == 0 else d.lineTo)(*torso(*pt))
            d.close()
            self._fill(cv, d, c["leg"], 2.6)
            self._limb(cv, [torso(6, -62), torso(20, -10)], 5, c["border"], False)
        elif s.get("skirt") == "frock":
            self._limb(cv, [torso(-17, 2), torso(17, 2)], 6, c["ribbon"], False)
        else:                                          # shirt: placket, belt, pocket
            cv.drawLine(*torso(7, -60), *torso(7, 0), thin)
            for i in range(4):
                cv.drawCircle(*torso(7, -50 + i * 14), 1.7, skia.Paint(AntiAlias=True, Color=col(self.out)))
            self._limb(cv, [torso(-17, 3), torso(17, 3)], 6, self._shade(c["shoe"], 0.9), False)
        if s.get("bag"):
            self._limb(cv, [torso(14, -60), torso(-20, -6)], 5, mul((104, 62, 36), self.tint), False)
            bg = skia.Path()
            bx, by = torso(-24, -10)
            bg.addRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(bx - 15, by - 2, 34, 30), 5, 5))
            self._fill(cv, bg, mul((136, 84, 48), self.tint))
            cv.drawLine(bx - 14, by + 9, bx + 18, by + 9, skia.Paint(AntiAlias=True, Color=col(self.out), StrokeWidth=2.4))

        hcx, hcy = torso(2, -88)
        raised = p["a1n"] > 125                        # a raised arm goes behind the face, never across it
        if raised:
            self._arm(cv, *sn, p["a1n"], p["a2n"], False, hold, p["wn"], p["hn"])
        self._head(cv, hcx, hcy, p["head"] + p["lean"] * 0.4 + nod, emo, mouth, t, look)
        if not raised:
            self._arm(cv, *sn, p["a1n"], p["a2n"], False, hold, p["wn"], p["hn"])
        cv.restore()

    def _head(self, cv, x, y, tilt, emo, mouth, t, look):
        s, c = self.s, self.c
        cv.save()
        cv.translate(x, y + 12)
        cv.rotate(tilt)
        cv.scale(s["head"], s["head"])
        cv.translate(0, -12)
        skin, hair = c["skin"], c["hair"]
        fp = lambda color, a=255: skia.Paint(AntiAlias=True, Color=col(color, a))  # noqa: E731
        st = lambda color, w: skia.Paint(AntiAlias=True, Color=col(color), Style=skia.Paint.kStroke_Style,  # noqa: E731
                                         StrokeWidth=w, StrokeCap=skia.Paint.kRound_Cap)
        sway = 2.2 * math.sin(t * 2.1)
        if s["style"] == "braids":
            for bx, lag in ((-24, 0), (15, 1)):
                for i in range(4):
                    cv.drawCircle(bx - i * 1.5 + sway * i * 0.5 * (1 - lag * 0.4), 12 + i * 10, 8.6 - i * 0.7, fp(self.out))
                    cv.drawCircle(bx - i * 1.5 + sway * i * 0.5 * (1 - lag * 0.4), 12 + i * 10, 6.6 - i * 0.7, fp(hair))
                cv.drawCircle(bx - 5 + sway * 1.6, 49, 6.2, fp(c["ribbon"]))
            h = skia.Path()
            h.addOval(skia.Rect.MakeXYWH(-31, -33, 60, 58))
            self._fill(cv, h, hair)
        elif s["style"] == "pallu":
            h = skia.Path()
            h.addOval(skia.Rect.MakeXYWH(-33, -37, 62, 70))
            self._fill(cv, h, c["leg"])
        else:
            h = skia.Path()
            h.addOval(skia.Rect.MakeXYWH(-30, -30, 46, 48))
            self._fill(cv, h, hair)
        # face: rounder cheeks, a jaw that drops a little with speech
        jaw = mouth * 2.5
        f = skia.Path()
        f.moveTo(-23, -8)
        f.cubicTo(-24, -33, 25, -34, 25, -6)
        f.cubicTo(26, 10, 18, 26 + jaw, 4, 28 + jaw)
        f.cubicTo(-12, 28 + jaw, -23, 12, -23, -8)
        f.close()
        self._fill(cv, f, skin)
        if s["style"] != "pallu":
            e = skia.Path()
            e.addOval(skia.Rect.MakeXYWH(-27, -6, 10, 14))
            self._fill(cv, e, self._shade(skin, 0.93), 2.6)
        cv.drawOval(skia.Rect.MakeXYWH(-15, 6, 11, 7), fp(mul((226, 104, 90), self.tint), 70))
        cv.drawOval(skia.Rect.MakeXYWH(14, 6, 9, 7), fp(mul((226, 104, 90), self.tint), 70))

        inner, outer, opening, curve = EMO.get(emo, EMO["neutral"])
        blink = (t * 0.9 + (hash_kind(self.kind) % 7) * 0.37) % 3.1
        if blink < 0.13:
            opening = 0.0
        for ex, w, side in ((-5, 6.0, -1), (14.5, 5.2, 1)):
            hgt = 6.6 * opening
            if hgt < 1.6:                                # closed eye
                p = skia.Path()
                p.moveTo(ex - w, -3)
                p.quadTo(ex, 1 if emo != "happy" else -7, ex + w, -3)
                cv.drawPath(p, st(self.out, 2.6))
            else:
                r = skia.Rect.MakeXYWH(ex - w, -4 - hgt, 2 * w, 2 * hgt)
                cv.drawOval(r, fp(self.white))
                cv.save()
                clip = skia.Path()
                clip.addOval(r)
                cv.clipPath(clip, skia.ClipOp.kIntersect, True)
                px = ex + 1.6 + look * 2
                cv.drawCircle(px, -3.4, 4.1 if emo != "shock" else 3.0, fp(mul((52, 32, 28), self.tint)))
                cv.drawCircle(px + 1.4, -5.2, 1.4, fp(self.white))
                cv.restore()
                cv.drawArc(r, 185, 170, False, st(self.out, 2.6))
            by = -15 - (2 if opening > 1.1 else 0)
            x_in, x_out = (ex + 6, ex - 7) if side < 0 else (ex - 5, ex + 6)
            cv.drawLine(x_out, by - outer * 0.8, x_in, by - inner * 0.8,
                        st(hair if s.get("old") else self.out, 3.6))
        if s.get("old"):
            w = st(self._shade(skin, 0.8), 1.5)
            cv.drawLine(-12, 5, -6, 6.5, w)
            cv.drawLine(-19, -4, -15, -2, w)
            cv.drawLine(-6, -23, 12, -23, w)
            cv.drawLine(-4, -27, 9, -27, w)
        n = skia.Path()
        n.moveTo(7, -3)
        n.quadTo(14, 6, 6.5, 7)
        cv.drawPath(n, st(self._shade(skin, 0.66), 2.4))
        # mouth
        mx, my = 5, 16
        if mouth > 0.1:
            w, hgt = 6.5 + 2.5 * (1 - mouth), 2 + 8 * mouth
            m = skia.Path()
            m.moveTo(mx - w, my - 1 - curve)
            m.quadTo(mx, my - 3, mx + w, my - 1 - curve)
            m.quadTo(mx + w * 0.8, my + hgt, mx, my + hgt)
            m.quadTo(mx - w * 0.8, my + hgt, mx - w, my - 1 - curve)
            m.close()
            self._fill(cv, m, mul((110, 30, 38), self.tint), 2)
            if mouth > 0.4:
                cv.drawOval(skia.Rect.MakeXYWH(mx - 4, my + hgt - 4.5, 8, 4), fp(mul((222, 104, 104), self.tint)))
        else:
            m = skia.Path()
            m.moveTo(mx - 7, my - curve * 2)
            m.quadTo(mx, my + curve * 5, mx + 7, my - curve * 2)
            cv.drawPath(m, st(self._shade(skin, 0.45), 2.6))
        if s.get("moustache"):
            m = skia.Path()
            m.moveTo(6, 8)
            m.cubicTo(14, 7, 20, 11, 20, 15)
            m.cubicTo(14, 15, 9, 14, 6, 13)
            m.cubicTo(1, 15, -6, 16, -10, 14)
            m.cubicTo(-7, 8, 0, 7, 6, 8)
            m.close()
            self._fill(cv, m, c["moustache"], 2)
        if s.get("glasses"):
            g = st(self._shade(self.out, 1.3), 2)
            cv.drawCircle(-5, -3, 9.6, g)
            cv.drawCircle(15, -3, 8.6, g)
            cv.drawLine(4.5, -4, 6.5, -4, g)
            cv.drawLine(-14, -4, -22, -5, g)
        if emo == "cry":                                  # running tears
            for ex in (-8, 17):
                for j in range(2):
                    k = (t * 0.75 + j * 0.5 + ex * 0.01) % 1
                    cv.drawCircle(ex, 3 + k * 21, 2.6 * (1 - 0.3 * k), fp((170, 216, 250), int(235 * (1 - k * 0.6))))
                cv.drawLine(ex, 2, ex, 18, skia.Paint(AntiAlias=True, Color=col((190, 226, 250), 90), StrokeWidth=3))
        # hair and headwear in front
        if s["style"] == "braids":
            b = skia.Path()
            b.moveTo(-25, -6)
            b.cubicTo(-29, -38, 29, -40, 26, -8)
            b.cubicTo(20, -19, 12, -23, 3, -23)
            b.cubicTo(-8, -22, -18, -16, -25, -6)
            b.close()
            self._fill(cv, b, hair, 2.6)
        elif s["style"] == "pallu":
            b = skia.Path()
            b.moveTo(-23, 2)
            b.cubicTo(-25, -34, 26, -36, 25, -9)
            b.cubicTo(17, -25, 2, -25, -8, -21)
            b.cubicTo(-16, -17, -20, -8, -23, 2)
            b.close()
            self._fill(cv, b, hair, 2)
            b = skia.Path()
            b.moveTo(-25, 24)
            b.cubicTo(-34, -42, 24, -46, 28, -16)
            b.cubicTo(12, -37, -22, -32, -20, 22)
            b.close()
            self._fill(cv, b, c["leg"], 2.6)
            e = skia.Path()
            e.moveTo(-20, 22)
            e.cubicTo(-22, -31, 12, -37, 28, -16)
            cv.drawPath(e, st(c["border"], 3.6))
        elif s["style"] == "short":
            b = skia.Path()
            b.moveTo(-26, 0)
            b.cubicTo(-32, -40, 30, -42, 26, -12)
            b.cubicTo(18, -22, 4, -18, -8, -22)
            b.cubicTo(-15, -20, -19, -12, -20, 0)
            b.close()
            self._fill(cv, b, hair, 2.6)
        elif s["style"] in ("cap", "beret"):
            b = skia.Path()
            if s["style"] == "cap":
                b.moveTo(-28, -13)
                b.cubicTo(-32, -42, 26, -46, 27, -17)
                b.cubicTo(10, -22, -10, -21, -28, -13)
            else:
                b.moveTo(-29, -12)
                b.cubicTo(-40, -34, 8, -50, 27, -18)
                b.cubicTo(8, -24, -10, -22, -29, -12)
            b.close()
            self._fill(cv, b, c["cap"])
            if s["style"] == "cap":
                v = skia.Path()
                v.moveTo(4, -22)
                v.cubicTo(20, -25, 36, -20, 40, -13)
                v.cubicTo(28, -16, 16, -17, 4, -16)
                v.close()
                self._fill(cv, v, self._shade(c["cap"], 0.75), 2.6)
                self._limb(cv, [(-25, -16), (2, -21), (24, -19)], 3.5, mul((176, 40, 44), self.tint), False)
                cv.drawCircle(9, -31, 4, fp(mul((232, 196, 90), self.tint)))
        if s.get("load"):                                 # a porter's luggage: cloth ring, trunk and bag on the head
            for x0, y0, w, h, c_ in ((-20, -44, 44, 10, (236, 226, 200)), (-46, -78, 96, 36, (70, 96, 140)), (-34, -104, 70, 27, (150, 90, 54))):
                b = skia.Path()
                b.addRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(x0, y0, w, h), 5, 5))
                self._fill(cv, b, mul(c_, self.tint))
            cv.drawLine(-46, -62, 50, -62, st(self.out, 2.2))
        cv.restore()


def hash_kind(k: str) -> int:
    return sum(map(ord, k))
