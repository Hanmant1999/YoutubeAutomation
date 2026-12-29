"""Locations. Each set is a list of layers (depth, image): depth 0 = infinitely far, 1 = where the characters stand,
above 1 = in front of them. The camera moves each layer by its depth, which gives the 3D (parallax) feel.

World coordinates: the standard frame is x 0..1920, y 0..1080, feet at y = GROUND. Layers are drawn wider
(X0..X1, Y0..Y1) so the camera can pan.
"""
import math
import random
from pathlib import Path

import skia

X0, X1, Y0, Y1 = -700, 2620, -260, 1340
GROUND = 905
W_, H_ = X1 - X0, Y1 - Y0

TINT = {"day": (1, 1, 1), "morning": (1, 0.97, 0.9), "sunset": (1, 0.86, 0.74), "night": (0.62, 0.66, 0.92),
        "storm": (0.5, 0.56, 0.74), "lamp": (0.94, 0.8, 0.66), "snow": (0.84, 0.92, 1.0), "indoor": (0.97, 0.94, 0.9)}
SKY = {"day": ((96, 176, 226), (214, 238, 240)), "morning": ((250, 190, 130), (255, 236, 196)),
       "sunset": ((92, 70, 130), (255, 170, 96)), "night": ((14, 20, 52), (58, 74, 122)),
       "storm": ((20, 24, 44), (72, 84, 108)), "snow": ((150, 176, 206), (226, 236, 244))}


def C(c, a=255, k=1.0):
    return skia.Color(*(max(0, min(255, int(v * k))) for v in c), a)


def fill(c, a=255, k=1.0):
    return skia.Paint(AntiAlias=True, Color=C(c, a, k))


def stroke(c, w, a=255, k=1.0):
    return skia.Paint(AntiAlias=True, Color=C(c, a, k), Style=skia.Paint.kStroke_Style, StrokeWidth=w,
                      StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join)


def poly(pts):
    p = skia.Path()
    p.addPoly([skia.Point(*q) for q in pts], True)
    return p


def rect(cv, x, y, w, h, c, line=(46, 30, 34), lw=4, r=0):
    R = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(x, y, w, h), r, r)
    cv.drawRRect(R, fill(c))
    if lw:
        cv.drawRRect(R, stroke(line, lw))


def vgrad(cv, top, bottom, y0=Y0, y1=Y1):
    cv.drawRect(skia.Rect.MakeLTRB(X0, y0, X1, y1), skia.Paint(Shader=skia.GradientShader.MakeLinear(
        [(0, y0), (0, y1)], [C(top), C(bottom)])))


def glow(cv, x, y, r, c, a):
    cv.drawCircle(x, y, r, skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeRadial((x, y), r, [C(c, a), C(c, 0)])))


class T:
    """Colours under this scene's light."""
    def __init__(self, time):
        self.time, self.k = time, TINT[time]

    def __call__(self, *c):
        return tuple(v * m for v, m in zip(c, self.k))


RES = 1.0                   # pixels per world unit; vertical Shorts show a narrow strip, so they draw the sets larger


def layer(draw, blur=0.0, opaque=False):
    w, h = round(W_ * RES), round(H_ * RES)
    s = skia.Surface(w, h)
    cv = s.getCanvas()
    cv.scale(RES, RES)
    cv.translate(-X0, -Y0)
    draw(cv)
    img = s.makeImageSnapshot()
    if blur:
        s2 = skia.Surface(w, h)
        f = skia.ImageFilters.Blur(blur * RES, blur * RES)
        s2.getCanvas().drawImage(img, 0, 0, skia.SamplingOptions(), skia.Paint(ImageFilter=f))
        img = s2.makeImageSnapshot()
    return img


# ---------- outdoor pieces ----------

def sky(time, seed=1):
    def d(cv):
        a, b = SKY[time]
        vgrad(cv, a, b, Y0, 760)
        cv.drawRect(skia.Rect.MakeLTRB(X0, 760, X1, Y1), fill(b))
        r = random.Random(seed)
        if time == "night":
            for _ in range(170):
                cv.drawCircle(r.uniform(X0, X1), r.uniform(Y0, 480), r.uniform(1, 2.8), fill((255, 255, 240), r.randint(90, 240)))
            glow(cv, 1450, 150, 260, (200, 214, 255), 110)
            cv.drawCircle(1450, 150, 62, fill((246, 244, 226)))
            cv.drawCircle(1428, 138, 12, fill((222, 220, 206)))
            cv.drawCircle(1470, 172, 9, fill((222, 220, 206)))
        if time in ("day", "morning", "sunset"):
            sx, sy = (1480, 150) if time == "day" else (1250, 420)
            glow(cv, sx, sy, 420, (255, 246, 200), 190)
            cv.drawCircle(sx, sy, 64, fill((255, 250, 222)))
        if time != "night":
            cc = {"storm": (44, 50, 72), "sunset": (255, 206, 170), "snow": (236, 242, 248)}.get(time, (255, 255, 255))
            for _ in range(9 if time != "storm" else 26):
                x, y = r.uniform(X0, X1), r.uniform(-120, 330 if time != "storm" else 260)
                shade = r.uniform(0.88, 1)                        # one shape per cloud, no see-through overlaps
                for i in range(6):
                    cv.drawCircle(x + i * 44, y + 14 * math.sin(i * 1.7 + x), r.uniform(26, 58) * (1.7 if time == "storm" else 1),
                                  fill(cc, 255, shade))
    return layer(d)


def ridge(cv, base, amp, c, seed, step=90, snow=None):
    r = random.Random(seed)
    xs = list(range(X0 - 100, X1 + 200, step))
    ys = [base - amp * (0.5 + 0.5 * math.sin(x * 0.0031 + seed) * math.cos(x * 0.0013 + seed * 2)) - r.uniform(0, amp * 0.35)
          for x in xs]
    cv.drawPath(poly([(X0 - 200, Y1), *zip(xs, ys), (X1 + 200, Y1)]), fill(c))
    if snow:
        for i in range(1, len(xs) - 1):
            if ys[i] < ys[i - 1] and ys[i] < ys[i + 1]:
                h = 84
                lx, rx = (xs[i - 1] - xs[i]) * h / max(ys[i - 1] - ys[i], 60), (xs[i + 1] - xs[i]) * h / max(ys[i + 1] - ys[i], 60)
                lx, rx = max(lx, -step), min(rx, step)
                cv.drawPath(poly([(xs[i], ys[i] - 1), (xs[i] + rx, ys[i] + h), (xs[i] + rx * 0.4, ys[i] + h * 0.7),
                                  (xs[i], ys[i] + h * 1.1), (xs[i] + lx * 0.45, ys[i] + h * 0.7), (xs[i] + lx, ys[i] + h)]), fill(snow))


def pine(cv, x, y, h, c, k=1.0):
    cv.drawRect(skia.Rect.MakeXYWH(x - h * 0.03, y - h * 0.2, h * 0.06, h * 0.2), fill((84, 58, 44), 255, k))
    for i in range(4):
        w, top = h * (0.30 - i * 0.055), y - h * (0.36 + i * 0.17)
        cv.drawPath(poly([(x - w, top + h * 0.24), (x, top - h * 0.1), (x + w, top + h * 0.24)]), fill(c, 255, k * (0.86 + i * 0.07)))


def mountains(t):
    snowy = t(246, 250, 255)
    return [(0.10, layer(lambda cv: ridge(cv, 600, 330, t(134, 160, 190), 3, 150, snowy))),
            (0.22, layer(lambda cv: ridge(cv, 690, 250, t(104, 140, 150), 8, 120)))]


def hills(t, seed=5):
    def d(cv):
        ridge(cv, 790, 170, t(88, 138, 96), seed, 100)
        r = random.Random(seed)
        for _ in range(46):
            x = r.uniform(X0, X1)
            pine(cv, x, r.uniform(740, 830), r.uniform(90, 160), t(52, 104, 78))
        for hx in (180, 420, 1620, 2050):                       # far-off village roofs
            cv.drawRect(skia.Rect.MakeXYWH(hx, 742, 60, 40), fill(t(232, 214, 186)))
            cv.drawPath(poly([(hx - 10, 744), (hx + 30, 712), (hx + 70, 744)]), fill(t(170, 84, 66)))
            if t.time in ("night", "storm", "sunset"):
                cv.drawRect(skia.Rect.MakeXYWH(hx + 22, 754, 14, 14), fill((255, 214, 110)))
    return layer(d)


def ground(t, path=True, c=(112, 164, 88)):
    def d(cv):
        cv.drawPath(poly([(X0, 815), (200, 800), (1000, 812), (1900, 796), (X1, 812), (X1, Y1), (X0, Y1)]), fill(t(*c)))
        if path:
            cv.drawPath(poly([(X0, 862), (600, 850), (1400, 858), (X1, 846), (X1, 985), (1300, 1000), (500, 990), (X0, 1002)]),
                        fill(t(206, 172, 124)))
        r = random.Random(4)
        for _ in range(260):
            x, y = r.uniform(X0, X1), r.choice([r.uniform(818, 846), r.uniform(1006, 1180)])
            cv.drawLine(x, y, x + r.uniform(-5, 5), y - r.uniform(10, 24), stroke(t(*c), 3, 255, r.uniform(0.72, 1.16)))
        if path:
            for _ in range(60):
                x, y = r.uniform(X0, X1), r.uniform(870, 980)
                cv.drawOval(skia.Rect.MakeXYWH(x, y, r.uniform(8, 26), r.uniform(4, 9)), fill(t(176, 142, 100)))
    return layer(d)


def grass_front(t, flowers=True):
    def d(cv):
        r = random.Random(9)
        cv.drawRect(skia.Rect.MakeLTRB(X0, 1128, X1, Y1 + 40), fill(t(58, 108, 60)))
        for _ in range(420):
            x = r.uniform(X0, X1)
            h = r.uniform(50, 130)
            cv.drawPath(poly([(x - 7, 1150), (x + r.uniform(-26, 26), 1120 - h), (x + 7, 1150)]), fill(t(64, 118, 66), 255, r.uniform(0.8, 1.2)))
        if flowers:
            for _ in range(46):
                x, y = r.uniform(X0, X1), r.uniform(1015, 1080)
                cc = r.choice([(250, 190, 60), (240, 110, 90), (250, 240, 230)])
                for i in range(5):
                    cv.drawCircle(x + 8 * math.cos(i * 1.256), y + 8 * math.sin(i * 1.256), 7, fill(t(*cc)))
                cv.drawCircle(x, y, 5, fill(t(160, 90, 40)))
    return layer(d, blur=5)


def big_tree(cv, x, t):
    cv.drawPath(poly([(x - 38, 880), (x - 22, 420), (x + 22, 420), (x + 44, 880)]), fill(t(106, 74, 56)))
    r = random.Random(int(x))
    for _ in range(26):
        cv.drawCircle(x + r.uniform(-210, 210), 330 + r.uniform(-170, 130), r.uniform(70, 120), fill(t(74, 134, 84), 255, r.uniform(0.82, 1.14)))


# ---------- the sets ----------

def hill_path(time):
    t = T(time)

    def trees(cv):
        for x in (-420, 2180):
            big_tree(cv, x, t)
        rect(cv, 1500, 700, 26, 190, t(120, 84, 60))             # milestone post with a red letter box
        rect(cv, 1466, 640, 94, 120, t(200, 46, 46), r=16)
        rect(cv, 1484, 676, 58, 10, t(70, 20, 24), lw=0)
        cv.drawPath(poly([(1456, 644), (1513, 608), (1570, 644)]), fill(t(160, 32, 36)))
    return [(0, sky(time)), *mountains(t), (0.5, hills(t)), (0.97, ground(t)), (1, layer(trees)), (1.35, grass_front(t))]


def porch(time):
    t = T(time)

    def house(cv):
        # wall, roof, door, window
        rect(cv, 560, 360, 1180, 490, t(238, 206, 158), lw=5)
        cv.drawRect(skia.Rect.MakeLTRB(563, 742, 1737, 848), fill(t(186, 106, 78)))
        r = random.Random(2)
        for _ in range(40):
            cv.drawLine(x := r.uniform(590, 1680), y := r.uniform(390, 730), x + r.uniform(16, 46), y, stroke(t(218, 184, 136), 3))
        cv.drawPath(poly([(470, 384), (640, 176), (1670, 176), (1840, 384)]), fill(t(122, 92, 96)))
        for i in range(5):
            yy = 208 + i * 38
            cv.drawLine(614 - i * 31, yy, 1696 + i * 31, yy, stroke(t(88, 64, 72), 4))
            for j in range(26):
                xx = 620 - i * 31 + j * (1076 + i * 62) / 25
                cv.drawLine(xx, yy, xx - 4, yy + 36, stroke(t(98, 72, 78), 3))
        cv.drawPath(poly([(470, 384), (640, 176), (1670, 176), (1840, 384)]), stroke((46, 30, 34), 5))
        rect(cv, 1330, 470, 200, 380, t(52, 116, 148), lw=6)      # blue door
        cv.drawLine(1430, 474, 1430, 848, stroke((46, 30, 34), 4))
        for dx in (1346, 1446):
            for dy in (490, 620, 740):
                rect(cv, dx, dy, 68, 100 if dy < 740 else 88, t(70, 142, 172), lw=3)
        cv.drawCircle(1416, 668, 7, fill(t(230, 190, 90)))
        rect(cv, 900, 490, 190, 170, (255, 214, 128) if time in ("night", "sunset", "storm") else t(120, 170, 190), lw=6)
        cv.drawLine(995, 492, 995, 658, stroke(t(96, 62, 46), 7))
        cv.drawLine(902, 574, 1088, 574, stroke(t(96, 62, 46), 7))
        for k in range(34):                                      # marigold garland above the door
            x = 1306 + k * 7.6
            y = 462 + 26 * math.sin((k / 33) * math.pi * 3) ** 2
            cv.drawCircle(x, y, 9, fill(t(*((250, 158, 40) if k % 2 else (252, 200, 60)))))
        cv.drawRect(skia.Rect.MakeLTRB(500, 846, 1800, 884), fill(t(170, 140, 116)))   # plinth
        cv.drawRect(skia.Rect.MakeLTRB(500, 846, 1800, 856), fill(t(204, 174, 144)))

    def props(cv):
        # cot (charpai)
        for lx in (640, 1010):
            rect(cv, lx, 770, 20, 128, t(120, 76, 50), r=6)
        rect(cv, 628, 790, 414, 26, t(150, 98, 62), r=10)
        for i in range(20):
            cv.drawLine(640 + i * 20, 792, 650 + i * 20, 814, stroke(t(240, 220, 180), 4))
        # tulsi planter
        cv.drawPath(poly([(1586, 898), (1598, 786), (1700, 786), (1712, 898)]), fill(t(206, 110, 76)))
        cv.drawPath(poly([(1586, 898), (1598, 786), (1700, 786), (1712, 898)]), stroke((46, 30, 34), 4))
        r = random.Random(3)
        for _ in range(60):
            cv.drawCircle(1649 + r.uniform(-58, 58), 728 + r.uniform(-62, 58), r.uniform(10, 18), fill(t(66, 140, 76), 255, r.uniform(0.8, 1.2)))
    return [(0, sky(time)), *mountains(t), (0.5, hills(t)), (0.95, ground(t, False)), (0.98, layer(house)),
            (1, layer(props)), (1.35, grass_front(t))]


def room_shell(t, wall, floor, seed=1):
    def d(cv):
        vgrad(cv, tuple(v * 0.8 for v in t(*wall)), t(*wall), Y0, 820)
        r = random.Random(seed)
        for _ in range(60):
            x, y = r.uniform(X0, X1), r.uniform(0, 760)
            cv.drawLine(x, y, x + r.uniform(20, 70), y + r.uniform(-3, 3), stroke(t(*wall), 3, 255, 0.9))
        cv.drawRect(skia.Rect.MakeLTRB(X0, 808, X1, Y1), fill(t(*floor)))
        cv.drawRect(skia.Rect.MakeLTRB(X0, 800, X1, 822), fill(t(*floor), 255, 0.62))
        for i in range(7):
            cv.drawLine(X0, 850 + i * i * 9, X1, 850 + i * i * 9, stroke(t(*floor), 3, 255, 0.84))
    return layer(d)


def window(cv, x, y, w, h, time, t):
    a, b = SKY[time]
    cv.drawRect(skia.Rect.MakeXYWH(x, y, w, h), skia.Paint(Shader=skia.GradientShader.MakeLinear([(0, y), (0, y + h)], [C(a), C(b)])))
    cv.save()
    cv.clipRect(skia.Rect.MakeXYWH(x, y, w, h))
    ridge(cv, y + h * 0.95, h * 0.5, tuple(v * m for v, m in zip((90, 124, 130), TINT[time])), 6, 60)
    if time == "night":
        cv.drawCircle(x + w * 0.7, y + h * 0.25, 22, fill((246, 244, 226)))
    cv.restore()
    cv.drawRect(skia.Rect.MakeXYWH(x, y, w, h), stroke(t(112, 72, 50), 16))
    cv.drawLine(x + w / 2, y, x + w / 2, y + h, stroke(t(112, 72, 50), 9))
    cv.drawLine(x, y + h / 2, x + w, y + h / 2, stroke(t(112, 72, 50), 9))
    cv.drawRect(skia.Rect.MakeXYWH(x - 22, y + h + 4, w + 44, 18), fill(t(136, 90, 62)))


def photo(cv, x, y, t, soldier=True):
    rect(cv, x, y, 110, 136, t(140, 92, 50), r=4)
    rect(cv, x + 12, y + 12, 86, 112, t(214, 222, 206), lw=2)
    if soldier:
        cv.save()
        cv.clipRect(skia.Rect.MakeXYWH(x + 13, y + 13, 84, 110))
        cv.drawOval(skia.Rect.MakeXYWH(x + 26, y + 88, 58, 60), fill(t(98, 112, 72)))
        cv.drawCircle(x + 55, y + 66, 20, fill(t(190, 132, 92)))
        cv.drawPath(poly([(x + 33, y + 58), (x + 38, y + 38), (x + 66, y + 34), (x + 78, y + 56)]), fill(t(70, 84, 54)))
        cv.drawCircle(x + 48, y + 66, 2.4, fill((30, 20, 20)))
        cv.drawCircle(x + 62, y + 66, 2.4, fill((30, 20, 20)))
        cv.drawArc(skia.Rect.MakeXYWH(x + 47, y + 66, 16, 12), 20, 140, False, stroke((80, 40, 30), 2.4))
        cv.restore()


def kaka_room(time):
    """Postman's lonely room: one cot, one stool, a desk with a lamp."""
    night = time in ("night", "lamp")
    t = T("lamp" if night else "morning")

    def back(cv):
        window(cv, 330, 300, 230, 250, "night" if night else "morning", t)
        rect(cv, 1240, 350, 300, 16, t(120, 76, 50))             # shelf
        for i, c in enumerate([(176, 72, 60), (70, 110, 130), (206, 160, 70), (90, 120, 80)]):
            rect(cv, 1262 + i * 30, 268 + (i % 2) * 12, 24, 82 - (i % 2) * 12, t(*c), lw=3)
        rect(cv, 1440, 292, 56, 58, t(196, 190, 186), r=10)
        rect(cv, 980, 300, 130, 160, t(244, 236, 214))           # calendar
        rect(cv, 980, 300, 130, 34, t(196, 60, 54))
        for i in range(20):
            cv.drawRect(skia.Rect.MakeXYWH(992 + (i % 5) * 22, 348 + (i // 5) * 26, 13, 13), fill(t(150, 140, 140)))
        cv.drawLine(700, 330, 700, 350, stroke(t(90, 60, 50), 6))  # uniform coat on a peg
        cv.drawPath(poly([(650, 372), (700, 346), (750, 372), (764, 540), (636, 540)]), fill(t(166, 132, 80)))
        cv.drawPath(poly([(650, 372), (700, 346), (750, 372), (764, 540), (636, 540)]), stroke((46, 30, 34), 4))
        rect(cv, 1640, 430, 190, 380, t(124, 80, 54), lw=6)        # door
        cv.drawCircle(1662, 630, 8, fill(t(230, 190, 90)))

    def desk(cv):
        rect(cv, 900, 705, 360, 24, t(146, 94, 60), r=4)
        for lx in (920, 1220):
            rect(cv, lx, 728, 20, 172, t(116, 72, 48))
        rect(cv, 1150, 640, 46, 62, (255, 226, 150) if night else t(210, 214, 214), r=8)   # lamp
        rect(cv, 1142, 694, 62, 13, t(96, 66, 50), r=4)
        rect(cv, 1150, 626, 46, 14, t(96, 66, 50), r=4)
        cv.drawPath(poly([(985, 706), (1010, 692), (1085, 692), (1100, 706)]), fill(t(252, 244, 220)))
        rect(cv, 716, 792, 130, 18, t(150, 98, 62), r=5)           # stool
        rect(cv, 728, 808, 14, 92, t(120, 76, 50))
        rect(cv, 818, 808, 14, 92, t(120, 76, 50))
    return [(0.82, room_shell(t, (196, 176, 150), (130, 98, 78))), (0.88, layer(back)), (1, layer(desk))]


def post_office(time, sign=True):
    t = T("indoor")

    def back(cv):
        rect(cv, 420, 210, 1080, 420, t(142, 96, 62), lw=6)          # pigeonholes full of letters
        r = random.Random(7)
        for i in range(12):
            for j in range(5):
                x, y = 436 + i * 88, 226 + j * 80
                rect(cv, x, y, 76, 68, t(92, 60, 44), lw=3)
                for k in range(r.randint(0, 4)):
                    h = r.uniform(34, 56)
                    cv.drawPath(poly([(x + 8 + k * 14, y + 66), (x + 12 + k * 14, y + 66 - h), (x + 22 + k * 14, y + 66 - h + 3),
                                      (x + 18 + k * 14, y + 66)]), fill(t(*r.choice([(250, 242, 220), (232, 214, 180), (220, 232, 240)]))))
        if sign:
            rect(cv, 720, 92, 480, 88, t(196, 48, 46), r=8, lw=6)
            f = skia.Font(skia.Typeface("Arial", skia.FontStyle.Bold()), 54)
            cv.drawString("POST OFFICE", 790, 155, f, fill((255, 238, 200)))
        cv.drawCircle(1640, 250, 74, fill((46, 30, 34)))
        cv.drawCircle(1640, 250, 66, fill(t(250, 246, 234)))
        for i in range(12):
            a = i * math.pi / 6
            cv.drawLine(1640 + 54 * math.sin(a), 250 - 54 * math.cos(a), 1640 + 60 * math.sin(a), 250 - 60 * math.cos(a), stroke((60, 40, 40), 4))
        cv.drawLine(1640, 250, 1640, 206, stroke((46, 30, 34), 5))
        cv.drawLine(1640, 250, 1672, 268, stroke((46, 30, 34), 6))
        window(cv, 60, 260, 240, 290, "day", t)

    def counter(cv):
        rect(cv, 1010, 690, 880, 30, t(168, 112, 70), r=5, lw=5)
        rect(cv, 1030, 720, 840, 200, t(132, 84, 56), lw=5)
        for i in range(5):
            rect(cv, 1050 + i * 164, 742, 146, 150, t(148, 96, 64), lw=3)
        for i in range(4):
            rect(cv, 1660 - i * 3, 676 - i * 13, 120, 13, t(*[(250, 242, 220), (232, 214, 180)][i % 2]), lw=3)
        rect(cv, 1250, 656, 44, 34, t(60, 60, 80), r=6, lw=3)
    # the counter is in front of the clerk, level with the postman
    return [(0.82, room_shell(t, (222, 214, 190), (150, 118, 92))), (0.88, layer(back)), (1.0, "ACTORS_BACK"), (1.0, layer(counter))]


def amma_room(time, memorial=True):
    """memorial: the garlanded photo of the soldier son, which belongs to one story only."""
    day = not memorial and time in ("day", "morning")
    t = T("morning" if day else "lamp")

    def back(cv):
        window(cv, 1080, 290, 230, 240, "storm" if time == "storm" else time if not memorial else "night", t)
        if memorial:
            photo(cv, 800, 310, t)
        for k in range(17 if memorial else 0):                                          # garland on the photo
            a = math.pi * k / 16
            cv.drawCircle(855 - 62 * math.cos(a), 312 + 96 * math.sin(a), 8, fill(t(*((250, 158, 40) if k % 2 else (252, 200, 60)))))
        rect(cv, 180, 400, 210, 410, t(52, 116, 148), lw=6)           # door
        cv.drawLine(285, 404, 285, 808, stroke((46, 30, 34), 4))
        rect(cv, 1420, 380, 300, 16, t(120, 76, 50))                  # shelf with brass pots
        for i in range(4):
            x = 1460 + i * 68
            cv.drawOval(skia.Rect.MakeXYWH(x - 26, 330, 52, 50), fill(t(216, 160, 76)))
            cv.drawOval(skia.Rect.MakeXYWH(x - 26, 330, 52, 50), stroke((46, 30, 34), 3))
            cv.drawOval(skia.Rect.MakeXYWH(x - 17, 322, 34, 12), fill(t(176, 120, 50)))

    def props(cv):
        for lx in (960, 1370):
            rect(cv, lx, 775, 20, 125, t(120, 76, 50), r=6)
        rect(cv, 948, 790, 454, 26, t(150, 98, 62), r=10)
        rect(cv, 956, 764, 438, 30, t(186, 70, 74), r=12)             # quilt
        for i in range(9):
            cv.drawCircle(984 + i * 48, 779, 6, fill(t(250, 210, 120)))
        rect(cv, 1500, 792, 210, 108, t(78, 108, 124), r=8, lw=5)       # tin trunk
        cv.drawLine(1502, 828, 1708, 828, stroke((46, 30, 34), 4))
        rect(cv, 1592, 818, 26, 24, t(220, 180, 90), lw=3)
        rect(cv, 1560, 700, 46, 62, (255, 226, 150), r=8)              # lantern on the trunk
        rect(cv, 1552, 760, 62, 32, t(96, 66, 50), r=4)
        rect(cv, 1560, 688, 46, 14, t(96, 66, 50), r=4)
    return [(0.82, room_shell(t, (206, 156, 112), (136, 92, 66))), (0.88, layer(back)), (1, layer(props))]


def snowfield(time):
    t = T("snow")

    def g(cv):
        cv.drawPath(poly([(X0, 800), (300, 770), (1000, 812), (1700, 776), (X1, 800), (X1, Y1), (X0, Y1)]), fill((236, 243, 250)))
        r = random.Random(5)
        for _ in range(50):
            x, y = r.uniform(X0, X1), r.uniform(840, 1080)
            cv.drawLine(x, y, x + r.uniform(40, 160), y + 4, stroke((206, 220, 236), 5))
    peaks = [(0.10, layer(lambda cv: ridge(cv, 640, 470, (150, 172, 200), 3, 170, (250, 252, 255)))),
             (0.25, layer(lambda cv: ridge(cv, 760, 330, (178, 196, 218), 11, 140, (252, 254, 255))))]
    return [(0, sky("snow")), *peaks, (0.97, layer(g))]


def village_well(time):
    t = T(time)

    def props(cv):
        big_tree(cv, 700, t)
        for hx in (1230, 1500):                                   # mud huts
            rect(cv, hx, 650, 210, 190, t(222, 180, 130))
            cv.drawPath(poly([(hx - 30, 656), (hx + 105, 540), (hx + 240, 656)]), fill(t(176, 132, 74)))
            cv.drawPath(poly([(hx - 30, 656), (hx + 105, 540), (hx + 240, 656)]), stroke((46, 30, 34), 4))
            rect(cv, hx + 76, 730, 58, 110, t(108, 70, 48))
        for px in (900, 1090):                                    # the well: posts, beam, rope, stone ring
            rect(cv, px, 560, 18, 260, t(112, 76, 52))
        rect(cv, 880, 548, 248, 20, t(132, 90, 60), r=6)
        cv.drawLine(1004, 568, 1004, 730, stroke(t(214, 190, 140), 5))
        rect(cv, 984, 700, 40, 44, t(150, 150, 160), r=6)
        rect(cv, 872, 742, 264, 118, t(150, 146, 144), r=14)
        for r_ in range(3):
            for i in range(5):
                rect(cv, 878 + i * 52 + (r_ % 2) * 10, 750 + r_ * 36, 44, 30, t(172, 168, 162), line=t(110, 104, 104), lw=3, r=6)
    return [(0, sky(time)), *mountains(t), (0.5, hills(t)), (0.97, ground(t)), (1, layer(props))]


def forest(time):
    t = T(time)

    def far(cv):
        cv.drawRect(skia.Rect.MakeLTRB(X0, 420, X1, 840), fill(t(70, 118, 92)))
        r = random.Random(12)
        for _ in range(70):
            pine(cv, r.uniform(X0, X1), r.uniform(800, 840), r.uniform(330, 560), t(58, 108, 82), r.uniform(0.85, 1.1))

    def near(cv):
        r = random.Random(5)
        for x in (-520, -130, 320, 640, 1290, 1610, 2010, 2400):
            w, k = r.uniform(26, 42), r.uniform(0.85, 1.1)
            cv.drawPath(poly([(x - w * 1.5, 872), (x - w, 560), (x - w * 0.8, Y0), (x + w * 0.8, Y0), (x + w, 560), (x + w * 1.6, 872)]),
                        fill(t(96, 68, 54), 255, k))
            for _ in range(12):
                cv.drawCircle(x + r.uniform(-190, 190), r.uniform(-240, 130), r.uniform(70, 120), fill(t(52, 112, 70), 255, r.uniform(0.8, 1.15)))
    return [(0, sky(time)), (0.4, layer(far)), (0.97, ground(t, c=(84, 134, 78))), (1, layer(near))]


def river(time):
    t = T(time)

    def water(cv):
        cv.drawRect(skia.Rect.MakeLTRB(X0, 735, X1, 860), fill(t(84, 156, 196)))
        r = random.Random(8)
        for _ in range(90):
            x, y = r.uniform(X0, X1), r.uniform(745, 850)
            cv.drawLine(x, y, x + r.uniform(24, 90), y, stroke(t(178, 218, 234), 3, 190))
        if time == "storm":                                       # no boat to be found in a storm
            return
        cv.drawPath(poly([(1010, 772), (1250, 772), (1210, 812), (1050, 812)]), fill(t(134, 84, 52)))      # a small boat
        cv.drawPath(poly([(1010, 772), (1250, 772), (1210, 812), (1050, 812)]), stroke((46, 30, 34), 4))

    def bank(cv):
        cv.drawPath(poly([(X0, 850), (300, 838), (1100, 852), (1900, 836), (X1, 850), (X1, Y1), (X0, Y1)]), fill(t(212, 182, 132)))
        r = random.Random(3)
        for _ in range(80):
            cv.drawOval(skia.Rect.MakeXYWH(r.uniform(X0, X1), r.uniform(880, 1200), r.uniform(8, 30), r.uniform(4, 10)), fill(t(186, 154, 108)))
    return [(0, sky(time)), *mountains(t), (0.5, hills(t)), (0.8, layer(water)), (1, layer(bank))]


def city_street(time):
    t, lit = T(time), time in ("night", "storm", "sunset")

    def block(cv, base, seed, k, top):
        r, x = random.Random(seed), X0
        while x < X1:
            w, h = r.uniform(170, 260), r.uniform(*top)
            c = r.choice([(214, 170, 140), (176, 188, 200), (226, 206, 160), (190, 150, 160), (160, 184, 170)])
            rect(cv, x, base - h, w, h, tuple(v * k for v in t(*c)))
            for wy in range(int(base - h + 26), int(base - 120), 74):
                for wx in range(int(x + 22), int(x + w - 40), 58):
                    on = lit and r.random() < 0.55
                    rect(cv, wx, wy, 34, 42, (255, 216, 124) if on else t(104, 140, 164), lw=3)
            if base > 830:                                        # shops with striped awnings
                rect(cv, x + 18, base - 100, w - 36, 100, t(96, 74, 70))
                for i in range(6):
                    q = (w - 20) / 6
                    cv.drawPath(poly([(x + 14 + i * q, base - 122), (x + 14 + (i + 1) * q, base - 122), (x + 8 + (i + 1) * q, base - 82),
                                      (x + 8 + i * q, base - 82)]), fill(t(*((206, 70, 62) if i % 2 else (246, 236, 220)))))
            x += w

    def road(cv):
        cv.drawRect(skia.Rect.MakeLTRB(X0, 845, X1, Y1), fill(t(122, 122, 132)))
        cv.drawRect(skia.Rect.MakeLTRB(X0, 845, X1, 935), fill(t(196, 188, 178)))
        cv.drawRect(skia.Rect.MakeLTRB(X0, 928, X1, 940), fill(t(150, 142, 136)))
        for x in range(X0, X1, 220):
            cv.drawRect(skia.Rect.MakeXYWH(x, 1030, 120, 12), fill(t(236, 230, 210)))
    return [(0, sky(time)), (0.4, layer(lambda cv: block(cv, 800, 3, 0.86, (460, 760)))), (0.97, layer(road)),
            (1, layer(lambda cv: block(cv, 850, 7, 1.0, (300, 470))))]


def station(time):
    """Railway platform: a train behind it, roof, clock, bench and lamp."""
    t, dark = T(time), time in ("night", "storm")

    def train(cv):
        for k in range(4):
            x = -620 + k * 830
            rect(cv, x, 380, 800, 400, t(52, 92, 150), lw=5, r=18)
            cv.drawRect(skia.Rect.MakeLTRB(x + 4, 640, x + 796, 668), fill(t(232, 226, 206)))
            for i in range(7):
                rect(cv, x + 62 + i * 98, 450, 70, 110, (255, 220, 140) if dark else t(196, 220, 232), lw=4, r=6)
                for j in range(1, 4):
                    cv.drawLine(x + 62 + i * 98, 450 + j * 27, x + 132 + i * 98, 450 + j * 27, stroke(t(60, 60, 70), 3))
            rect(cv, x + 12, 440, 38, 330, t(36, 66, 112), lw=3)

    def platform(cv):
        cv.drawRect(skia.Rect.MakeLTRB(X0, 780, X1, Y1), fill(t(176, 168, 160)))
        cv.drawRect(skia.Rect.MakeLTRB(X0, 780, X1, 800), fill(t(236, 200, 70)))
        for x in range(X0, X1, 150):
            cv.drawLine(x, 800, x - 90, Y1, stroke(t(150, 142, 136), 3))
        for y in (850, 950, 1080):
            cv.drawLine(X0, y, X1, y, stroke(t(150, 142, 136), 3))

    def front(cv):
        rect(cv, X0, 60, X1 - X0, 60, t(150, 74, 56), lw=5)
        for i in range(56):
            cv.drawPath(poly([(X0 + i * 60, 120), (X0 + 60 + i * 60, 120), (X0 + 30 + i * 60, 156)]), fill(t(*((250, 240, 216) if i % 2 else (196, 88, 66)))))
        for x in (-300, 330, 1600, 2240):
            rect(cv, x, 120, 34, 740, t(112, 116, 128), lw=4)
        cv.drawLine(960, 120, 960, 190, stroke((46, 30, 34), 6))
        cv.drawCircle(960, 246, 60, fill((46, 30, 34)))
        cv.drawCircle(960, 246, 52, fill(t(250, 246, 234)))
        cv.drawLine(960, 246, 960, 210, stroke((46, 30, 34), 5))
        cv.drawLine(960, 246, 986, 262, stroke((46, 30, 34), 6))
        rect(cv, 1660, 740, 330, 24, t(146, 96, 60), r=6)            # bench
        rect(cv, 1660, 660, 330, 22, t(146, 96, 60), r=6)
        for x in (1680, 1950):
            rect(cv, x, 660, 14, 210, t(70, 74, 84), lw=3)
        if dark:
            for x in (330, 1600):
                glow(cv, x + 17, 210, 330, (255, 214, 140), 120)
                cv.drawCircle(x + 17, 190, 20, fill((255, 240, 200)))
    return [(0, sky(time)), (0.5, hills(t)), (0.9, layer(train)), (0.97, layer(platform)), (1, layer(front))]


def farm(time):
    """A farmer's field gone dry: cracked soil, stubble, a bare tree."""
    t = T(time)

    def soil(cv):
        cv.drawPath(poly([(X0, 800), (400, 790), (1300, 806), (X1, 792), (X1, Y1), (X0, Y1)]), fill(t(198, 158, 106)))
        r = random.Random(6)
        for _ in range(150):
            x, y = r.uniform(X0, X1), r.uniform(830, 1240)
            for _ in range(3):
                x2, y2 = x + r.uniform(-70, 70), y + r.uniform(-16, 24)
                cv.drawLine(x, y, x2, y2, stroke(t(142, 104, 66), 3))
                x, y = x2, y2
        for _ in range(120):
            x, y = r.uniform(X0, X1), r.uniform(806, 850)
            cv.drawLine(x, y, x + r.uniform(-10, 10), y - r.uniform(16, 44), stroke(t(212, 180, 96), 4))

    def tree(cv):
        r = random.Random(2)

        def limb(x, y, a, ln, w):
            x2, y2 = x + ln * math.sin(a), y - ln * math.cos(a)
            cv.drawLine(x, y, x2, y2, stroke(t(98, 72, 56), w))
            if w > 5:
                for d in (-0.5, 0.42):
                    limb(x2, y2, a + d + r.uniform(-0.15, 0.15), ln * 0.72, w * 0.62)
        limb(1560, 860, 0.05, 210, 40)
    return [(0, sky(time)), *mountains(t), (0.5, hills(t)), (0.97, layer(soil)), (1, layer(tree))]


def hospital(time):
    night = time in ("night", "storm")
    t = T("indoor")

    def back(cv):
        cv.drawRect(skia.Rect.MakeLTRB(X0, 560, X1, 818), fill(t(150, 200, 196)))
        window(cv, 360, 250, 240, 240, "night" if night else "morning", t)
        rect(cv, 880, 250, 120, 120, t(250, 250, 248), r=10)
        rect(cv, 926, 266, 28, 88, t(206, 52, 52), lw=0)
        rect(cv, 896, 296, 88, 28, t(206, 52, 52), lw=0)
        rect(cv, 1620, 340, 220, 470, t(226, 232, 232), lw=6)

    def bed(cv):
        for x in (980, 1430):
            rect(cv, x, 680 if x == 980 else 740, 18, 220, t(190, 196, 204), r=5)
        rect(cv, 984, 776, 460, 44, t(246, 248, 250), r=12)
        rect(cv, 990, 744, 110, 40, t(214, 232, 244), r=16)
        rect(cv, 1480, 480, 10, 420, t(160, 166, 176), lw=3)           # drip
        rect(cv, 1462, 470, 46, 74, t(206, 230, 240), r=10, lw=3)
    return [(0.82, room_shell(t, (232, 240, 236), (176, 186, 190))), (0.88, layer(back)), (1, layer(bed))]


SETS = {"station": station, "farm": farm, "hospital": hospital, "hill_path": hill_path, "porch": porch, "kaka_room": kaka_room, "post_office": post_office, "amma_room": amma_room,
        "snowfield": snowfield, "village_well": village_well, "forest": forest, "river": river, "city_street": city_street,
        "office": lambda time: post_office(time, sign=False), "home": lambda time: amma_room(time, memorial=False)}
BACKDROPS = Path(__file__).parent / "backdrops"         # <set>.webp|png: a whole location as one 16:9 picture


def picture_set(path):
    """A location that is one picture (its light is already painted in): the standard frame shows it whole, and the sides,
    top and bottom continue as mirror images so the camera can pan. The floor must fill the lowest fifth."""
    def build(time):
        im = skia.Image.open(str(path))
        w = 2040
        h = w * im.height() / im.width()
        m = skia.Matrix.Scale(w / im.width(), h / im.height()).postTranslate(960 - w / 2, 1064 - h)
        shader = im.makeShader(skia.TileMode.kMirror, skia.TileMode.kMirror, skia.SamplingOptions(skia.CubicResampler.Mitchell()), m)
        return [(1, layer(lambda cv: cv.drawRect(skia.Rect.MakeLTRB(X0, Y0, X1, Y1), skia.Paint(Shader=shader)), opaque=True))]
    return build


TINT["picture_dark"] = (0.8, 0.84, 0.98)               # characters in front of a painted night picture
# actor light per set (indoor sets decide their own)
LIGHT = {"kaka_room": {"night": "lamp", "lamp": "lamp", "morning": "morning"}, "post_office": {}, "amma_room": {}, "snowfield": {},
         "home": {k: "lamp" for k in ("night", "storm", "sunset")}}
DEFAULT_LIGHT = {"office": "indoor", "hospital": "indoor", "post_office": "indoor", "amma_room": "lamp", "snowfield": "snow"}
for _p in sorted([*BACKDROPS.glob("*.webp"), *BACKDROPS.glob("*.png")]):
    SETS[_p.stem], LIGHT[_p.stem] = picture_set(_p), {"night": "picture_dark", "storm": "picture_dark"}
LAMPS = {"kaka_room": (1173, 670), "amma_room": (1583, 730), "home": (1583, 730)}        # flickering light sources


def light(name, time):
    return TINT[LIGHT.get(name, {}).get(time) or DEFAULT_LIGHT.get(name) or time]


def letter_insert(cv, t, bird: bool, official=False, progress=1.0, shaky=False):
    """Close-up of a letter lying on wood; the writing appears as it is read. Drawn in 1920x1080 coordinates."""
    cv.drawRect(skia.Rect.MakeWH(1920, 1080), fill((112, 70, 46)))
    r = random.Random(1)
    for i in range(9):
        cv.drawLine(0, i * 130 + 20, 1920, i * 130 + r.uniform(0, 40), stroke((86, 52, 36), 6))
    for _ in range(50):
        x, y = r.uniform(0, 1920), r.uniform(0, 1080)
        cv.drawLine(x, y, x + r.uniform(60, 240), y + 3, stroke((128, 82, 54), 3))
    cv.save()
    cv.translate(960, 500)
    cv.rotate(-3 + 0.5 * math.sin(t))
    cv.drawRect(skia.Rect.MakeLTRB(-470, -380, 494, 420), fill((30, 16, 10), 90))
    cv.drawRect(skia.Rect.MakeLTRB(-480, -400, 480, 400), fill((250, 240, 214) if not official else (236, 232, 222)))
    cv.drawLine(-480, 0, 480, 4, stroke((226, 212, 180), 4))
    cv.drawLine(0, -400, 3, 400, stroke((226, 212, 180), 4))
    ink = (44, 56, 120) if not official else (50, 46, 50)
    if official:
        rect(cv, -110, -360, 220, 22, (60, 56, 60), lw=0)
        cv.drawCircle(0, -286, 34, stroke((60, 56, 60), 6))
        cv.drawCircle(300, 270, 72, stroke((176, 40, 44), 9, 190))
        cv.drawCircle(300, 270, 54, stroke((176, 40, 44), 4, 190))
    rows, y0 = 7, -220 if official else -290
    total = rows * progress
    wob = 7 if shaky else 2.2
    for i in range(rows):
        k = min(max(total - i, 0), 1)
        if k <= 0:
            break
        y, length = y0 + i * 76, (780 if i not in (0, rows - 1) else 380)
        x, end = -390, -390 + length * k
        rr = random.Random(i + (50 if shaky else 0))
        while x < end:                                           # words: a headline bar with loops below, like Devanagari
            w = rr.uniform(50, 130) * (1.25 if shaky else 1)
            w = min(w, max(end - x, 8))
            yy = y + rr.uniform(-wob, wob)
            cv.drawLine(x, yy, x + w, yy + rr.uniform(-wob, wob), stroke(ink, 5))
            lx = x + 12
            while lx < x + w - 6:
                kind = rr.randint(0, 3)
                h = rr.uniform(20, 32)
                cv.drawLine(lx + 8, yy, lx + 8 + rr.uniform(-wob, wob) / 2, yy + h, stroke(ink, 4.4))
                if kind < 2:
                    cv.drawArc(skia.Rect.MakeXYWH(lx - 10, yy + h * 0.35, 18, 16), 40, 250, False, stroke(ink, 4))
                elif kind == 2:
                    cv.drawArc(skia.Rect.MakeXYWH(lx - 2, yy - 18, 20, 18), 180, 150, False, stroke(ink, 4))
                lx += rr.uniform(22, 32)
            x += w + 26
    if bird:
        k = min(max((progress - 0.75) / 0.25, 0), 1)
        if k > 0:
            cv.save()
            cv.translate(330, 270)
            s = 1.35 * (0.6 + 0.4 * k)
            cv.scale(s, s)
            b = skia.Path()
            b.moveTo(-58, 6)
            b.cubicTo(-30, 44, 34, 40, 44, -8)
            b.cubicTo(50, -34, 14, -42, 4, -20)
            b.cubicTo(-12, -2, -34, 0, -58, 6)
            b.close()
            cv.drawPath(b, fill((226, 92, 70), int(255 * k)))
            cv.drawPath(b, stroke(ink, 5, int(255 * k)))
            cv.drawPath(poly([(46, -20), (64, -13), (45, -6)]), fill((246, 180, 60), int(255 * k)))
            cv.drawCircle(28, -17, 4, fill((30, 20, 30), int(255 * k)))
            cv.drawArc(skia.Rect.MakeXYWH(-30, -14, 46, 34), 10, 150, False, stroke(ink, 5, int(255 * k)))
            cv.drawLine(-6, 32, -10, 50, stroke(ink, 4, int(255 * k)))
            cv.drawLine(10, 30, 10, 49, stroke(ink, 4, int(255 * k)))
            cv.restore()
    cv.restore()
