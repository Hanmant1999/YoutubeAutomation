"""Draws one frame of a film: actors, camera, parallax layers, weather, light and scene transitions."""
import math
import random
from functools import lru_cache

import skia

from ytauto.film import cutout, sets
from ytauto.film.puppet import CAST, SHAPES, Puppet, lerp_hand, lerp_pose, pose

W, H, FPS = 1920, 1080, 24
SCALE, TRANS = 2.6, 0.8
SPEED = {"slow": 105, "walk": 215, "run": 430}
LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)


def ease(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def current(sc: dict, t: float) -> int:
    return max((k for k, b in enumerate(sc["beats"]) if b["t0"] <= t), default=0)


# ---------- actors ----------

def actor_state(sc: dict, name: str, kind: str, t: float) -> dict:
    """Where an actor is and what they do at scene time t, from the script's events."""
    still = bool(CAST[kind].get("picture"))               # drawn characters do not walk or bend: they change place between two shots
    s = {"x": 960.0, "pose": "idle", "prev": "idle", "pt": -9.0, "emo": "neutral", "face": 1, "pface": 1, "ft": -9.0,
         "hold": None, "move": None}

    def x_at(tt):
        m = s["move"]
        if not m:
            return s["x"]
        return m["x0"] + (m["x1"] - m["x0"]) * min((tt - m["t0"]) / max(m["t1"] - m["t0"], 1e-3), 1)
    for at, ch in sc["events"][name]:
        if at > t:
            break
        if "x" in ch:
            s["x"], s["move"] = float(ch["x"]), None
        if "pose" in ch and not still and ch["pose"] != s["pose"]:
            s["prev"], s["pose"], s["pt"] = s["pose"], ch["pose"], at
        s["emo"] = ch.get("emo", s["emo"])
        if "hold" in ch:
            s["hold"] = None if ch["hold"] in (None, "none") else ch["hold"]
        want = ch.get("face")
        if "to" in ch and still:
            s["x"], s["move"], want = float(ch["to"]), None, ch.get("face")
        elif "to" in ch:
            x0, x1, gait = x_at(at), float(ch["to"]), ch.get("gait", "walk")
            s["x"] = x1
            s["move"] = dict(x0=x0, x1=x1, t0=at, t1=at + abs(x1 - x0) / SPEED[gait], gait="run" if gait == "run" else "walk",
                             end_face=ch.get("face"))
            want = 1 if x1 > x0 else -1
        if want and want != s["face"]:
            s["pface"], s["face"], s["ft"] = s["face"], want, at if at > 0 else -9.0
    m = s["move"]
    s["cx"] = x_at(t)
    if m and t < m["t1"]:
        ph = abs(s["cx"] - m["x0"]) / stride(kind, m["gait"]) * math.pi
        idle = pose(s["pose"], t)
        p = lerp_pose(pose("idle", t), pose(m["gait"], t, ph), max(0, min((t - m["t0"]) / 0.25, (m["t1"] - t) / 0.25, 1)))
        s["p"] = {**p, **({k: idle[k] for k in ("a1n", "a2n", "wn")} if s["hold"] else {})}
        s["step"] = int(ph / math.pi)
    else:
        if m and m["end_face"] and m["end_face"] != s["face"]:
            s["pface"], s["face"], s["ft"] = s["face"], m["end_face"], m["t1"]
        walked = m and m["t1"] > s["pt"]
        since = t - (m["t1"] if walked else s["pt"])
        s["p"] = lerp_pose(pose("idle" if walked else s["prev"], t), pose(s["pose"], t), ease(since / 0.45))
    f = s["face"] if still else s["pface"] + (s["face"] - s["pface"]) * ease((t - s["ft"]) / 0.28)   # turning: the figure narrows and opens again
    s["flip"] = math.copysign(max(abs(f), 0.12), f or 1)
    return s


def stride(kind: str, gait: str) -> float:
    leg = cutout.leg_units(kind) if CAST[kind].get("picture") else 86
    return 2 * leg * math.sin(math.radians(27 if gait == "walk" else 44)) * SCALE * CAST[kind]["size"]


def head_y(kind: str, pose_name: str) -> float:
    low = 42 if pose_name.startswith(("sit", "kneel")) else 0
    return sets.GROUND - SCALE * CAST[kind]["size"] * (178 - low)


# ---------- camera ----------

def shot(sc: dict, film: dict, b: dict, t: float) -> tuple:
    kind, _, arg = b["cam"].partition(":")
    if kind == "wide":
        return float(arg) if arg else 960.0, b.get("cy", 540.0), b.get("zoom", 1.0)
    who = arg.split(",")
    st = [actor_state(sc, a, film["cast"][a]["kind"], t) for a in who]
    hy = [head_y(film["cast"][a]["kind"], s["pose"]) for a, s in zip(who, st)]
    if kind == "two":
        xs = [s["cx"] for s in st]
        z = min(max(1920 / (max(xs) - min(xs) + 760), 1.0), 1.75)
        return (min(xs) + max(xs)) / 2, min(hy) - 125 + 540 / z, z
    z = b.get("zoom", 2.35 if kind == "close" else 1.75 if CAST[film["cast"][who[0]]["kind"]].get("picture") else 1.5)
    return st[0]["cx"] + (36 if kind == "close" else 90) * st[0]["face"], min(hy[0] + (62 if kind == "close" else 165), 1110 - 540 / z), z


def camera(sc: dict, film: dict, t: float) -> tuple:
    beats, i = sc["beats"], current(sc, t)
    b, j = beats[i], i
    cur = shot(sc, film, b, t)
    while j and beats[j - 1]["cam"] == b["cam"]:          # the same framing on consecutive beats is one shot
        j -= 1
    first = beats[j]
    since = t - (first["t0"] if j else 0.0)
    z = cur[2] * (1 + first.get("push", 0.035) * min(since / 6, 1.6))
    if first.get("move") and j:
        k, old = ease(since / first.get("move_s", 1.3)), shot(sc, film, beats[j - 1], t)
        cur = tuple(a + (c - a) * k for a, c in zip(old, cur))
        z = old[2] + (z - old[2]) * k
    cx = cur[0] + 5 * math.sin(t * 0.7) + 3 * math.sin(t * 1.3 + 1)      # hand-held drift
    cy = cur[1] + 4 * math.sin(t * 0.9 + 2)
    for f in b.get("shake", []):
        d = t - b["t0"] - f
        if 0 <= d < 0.6:
            cx += 26 * (1 - d / 0.6) * math.sin(d * 70)
            cy += 18 * (1 - d / 0.6) * math.cos(d * 83)
    z = max(z, 1.0)
    return min(max(cx, 300), 1620), min(cy, 1300 - 540 / z), z


# ---------- weather and light ----------

@lru_cache(maxsize=8)
def soft(color: tuple, r: int) -> skia.Image:
    s = skia.Surface(2 * r, 2 * r)
    sets.glow(s.getCanvas(), r, r, r, color, 255)
    return s.makeImageSnapshot()


@lru_cache(maxsize=4)
def vignette(strength: int) -> skia.Image:
    s = skia.Surface(W, H)
    c = s.getCanvas()
    c.scale(1, H / W)
    c.drawRect(skia.Rect.MakeWH(W, W), skia.Paint(Shader=skia.GradientShader.MakeRadial(
        (W / 2, W / 2), W * 0.72, [skia.Color(10, 6, 20, 0), skia.Color(10, 6, 20, 0), skia.Color(10, 6, 20, strength)], [0, 0.52, 1])))
    return s.makeImageSnapshot()


def alpha(a: float) -> skia.Paint:
    return skia.Paint(Alphaf=min(max(a, 0), 1))


def weather(cv, kind: str, t: float, cam, seed: int) -> None:
    r, px = random.Random(seed), cam[0] - 960
    if kind == "rain":
        for near, (n, ln, w, a, sp) in enumerate([(150, 34, 2, 90, 1500), (110, 62, 3, 130, 2100)]):
            p = sets.stroke((190, 208, 236), w, a)
            for _ in range(n):
                x, y, v = r.uniform(0, 2400), r.uniform(0, 1300), sp * r.uniform(0.85, 1.15)
                yy = (y + v * t) % 1300 - 110
                xx = (x - yy * 0.24 - px * (0.8 + near * 0.5)) % 2300 - 190
                cv.drawLine(xx, yy, xx - ln * 0.24, yy + ln, p)
    elif kind == "snow":
        p = sets.fill((255, 255, 255), 215)
        for _ in range(230):
            x, y, v, s = r.uniform(0, 2100), r.uniform(0, 1200), r.uniform(120, 300), r.uniform(2.5, 8)
            cv.drawCircle((x - 32 * t * s + 34 * math.sin(t * 1.4 + x) - px) % 2100 - 90, (y + v * t) % 1200 - 60, s, p)
    elif kind == "fog":
        im = soft((206, 214, 230), 420)
        for i in range(7):
            x = (r.uniform(0, 2900) + 34 * t * (1 + i % 3) - px) % 3200 - 1260
            cv.save()
            cv.translate(x, 560 + 60 * (i % 4))
            cv.scale(1.5, 0.5)
            cv.drawImage(im, 0, 0, LINEAR, alpha(0.30))
            cv.restore()
    elif kind == "dust":
        im = soft((255, 238, 190), 16)
        for _ in range(46):
            x, y, a = r.uniform(0, 2000), r.uniform(120, 1000), r.uniform(0, 6.28)
            cv.drawImage(im, (x + 26 * math.sin(t * 0.5 + a) + 12 * t - px * 1.1) % 2000 - 40, y + 24 * math.cos(t * 0.42 + a), LINEAR,
                         alpha(0.25 + 0.4 * max(0, math.sin(t * 1.4 + a * 3))))
    elif kind == "petals":
        for _ in range(40):
            x, y, a, v = r.uniform(0, 2100), r.uniform(0, 1200), r.uniform(0, 6.28), r.uniform(50, 110)
            cv.save()
            cv.translate((x + 70 * math.sin(t * 0.8 + a) + 30 * t - px) % 2100 - 90, (y + v * t) % 1200 - 60)
            cv.rotate(math.degrees(t * 1.6 + a))
            cv.scale(1, 0.4 + 0.5 * abs(math.sin(t * 2 + a)))
            cv.drawOval(skia.Rect.MakeXYWH(-9, -6, 18, 12), sets.fill(r.choice([(255, 178, 60), (250, 140, 60), (255, 214, 110)]), 230))
            cv.restore()


def birds(cv, t: float, color, n=7):
    for i in range(n):
        x, y = (150 * t + i * 62 + (i % 3) * 30) % 3000 - 300, 250 + 34 * (i % 4) + 16 * math.sin(t + i) - 10 * t
        f = 13 * math.sin(t * 9 + i * 1.3)
        p = skia.Path()
        p.moveTo(x - 24, y - f)
        p.quadTo(x - 9, y - 9, x, y)
        p.quadTo(x + 9, y - 9, x + 24, y - f)
        cv.drawPath(p, sets.stroke(color, 4.4))


def flash_at(sc: dict, t: float) -> tuple[float, int]:
    """(brightness 0..1, which flash) of the lightning at scene time t."""
    best, n, which = 0.0, 0, 0
    for b in sc["beats"]:
        for f in b.get("flash", []):
            n += 1
            d = t - b["t0"] - f
            if 0 <= d < 0.55:
                best, which = (1 - d / 0.55) * (0.5 if 0.08 < d < 0.15 else 1), n
    return best, which


def bolt(cv, strength: float, which: int) -> None:
    r = random.Random(which * 7)
    x, y, pts = r.uniform(760, 1500), -60, []
    while y < 560:
        pts.append(skia.Point(x, y))
        x, y = x + r.uniform(-60, 60), y + r.uniform(30, 70)
    p = skia.Path()
    p.addPoly(pts, False)
    cv.drawPath(p, sets.stroke((170, 190, 255), 18, int(110 * strength)))
    cv.drawPath(p, sets.stroke((255, 255, 255), 6, int(255 * strength)))


# ---------- one frame ----------

_sets: dict = {}
_puppets: dict = {}


def _blur(im):
    s = skia.Surface(im.width(), im.height())
    s.getCanvas().drawImage(im, 0, 0, skia.SamplingOptions(), skia.Paint(ImageFilter=skia.ImageFilters.Blur(4.5, 4.5)))
    return s.makeImageSnapshot()


def set_layers(name: str, time: str):
    """(layers, the same layers with a blurred background for close-ups). Two sets are kept in memory."""
    key = (name, time)
    if key not in _sets:
        while len(_sets) > 1:
            _sets.pop(next(iter(_sets)))
        layers = sets.SETS[name](time)
        _sets[key] = (layers, [(d, im if isinstance(im, str) or d > 0.96 else _blur(im)) for d, im in layers])
    return _sets[key]


def draw_insert(cv, b: dict, t: float) -> None:
    """Close-up of a letter; the camera drifts towards the little bird if there is one."""
    o, k = b["insert"], (t - b["t0"]) / max(b["t1"] - b["t0"], 0.1)
    m = ease((k - 0.5) / 0.4) if o.get("bird") else 0.0
    z = (1.04 + 0.10 * k) * (1 + 0.45 * m)
    cv.save()
    cv.translate(960, 540)
    cv.scale(z, z)
    cv.translate(-960 - 260 * m, -540 - 150 * m)
    sets.letter_insert(cv, t, o.get("bird", False), o.get("official", False), 1.0 if o.get("full") else min(1.0, 0.1 + k * 1.5),
                       o.get("shaky", False))
    cv.restore()
    cv.drawImage(vignette(170), 0, 0)


ART_FADE = 0.45


@lru_cache(maxsize=4)
def _picture(file: str) -> skia.Image:
    return skia.Image.open(file)


def draw_art(cv, file: str, k: float, n: int) -> None:
    """A drawn picture of what is being told, filling the screen; the camera drifts slowly over it (k = 0..1 of its time)."""
    im = _picture(file)
    z = max(W / im.width(), H / im.height()) * (1.04 + 0.09 * (k if n % 2 else 1 - k))
    dx = (im.width() * z - W) / 2 * (0.8 if n % 3 else -0.8) * (2 * k - 1)
    cv.save()
    cv.translate(W / 2 + dx, H / 2)
    cv.scale(z, z)
    cv.drawImage(im, -im.width() / 2, -im.height() / 2, skia.SamplingOptions(skia.CubicResampler.Mitchell()))
    cv.restore()
    cv.drawImage(vignette(90), 0, 0)


def art_level(sc: dict, t: float) -> tuple[dict | None, float]:
    """(the line whose picture is on screen, how visible it is). A speaker is seen first, then what they talk about."""
    i = current(sc, t)
    b = sc["beats"][i]
    if b.get("art_file") and t >= b["art_at"]:
        return b, min((t - b["art_at"]) / ART_FADE, 1.0)
    if i and sc["beats"][i - 1].get("art_file") and t - b["t0"] < ART_FADE:
        return sc["beats"][i - 1], 1 - (t - b["t0"]) / ART_FADE
    return None, 0.0


def draw_scene(cv, film: dict, sc: dict, t: float) -> None:
    b, a = art_level(sc, t)
    if a < 1:
        draw_stage(cv, film, sc, t)
    if b:
        cv.saveLayerAlpha(None, int(255 * ease(a)))
        draw_art(cv, b["art_file"], min((t - b["art_at"]) / max(b["t1"] - b["art_at"] + ART_FADE, 0.1), 1.0), b["art_n"])
        cv.restore()


def draw_stage(cv, film: dict, sc: dict, t: float) -> None:
    b = sc["beats"][current(sc, t)]
    if b.get("insert") is not None:
        return draw_insert(cv, b, t)
    time, name, fx = sc["time"], sc["set"], sc.get("fx", [])
    cam = camera(sc, film, t)
    fl, which = flash_at(sc, t)
    actors = {a: (sc["actors"][a] or {}).get("back", False) for a in sc["events"]}

    def world(d):
        z = 1 + (cam[2] - 1) * d
        cv.translate(W / 2, H / 2)
        cv.scale(z, z)
        cv.translate(-(960 + (cam[0] - 960) * d), -(540 + (cam[1] - 540) * d))

    def put(back):
        for a in (a for a, bk in actors.items() if bk == back):
            kind = film["cast"][a]["kind"]
            s = actor_state(sc, a, kind, t)
            key = (kind, name, time)
            if key not in _puppets:
                _puppets[key] = (cutout.StillPuppet if CAST[kind].get("picture") else Puppet)(kind, sets.light(name, time))
            f, p, mouth = int((t - b["t0"]) * FPS), dict(s["p"]), 0.0
            if b.get("who") == a and 0 <= f < len(b.get("mouth", [])):
                mouth = b["mouth"][f]
                if s["pose"] in ("idle", "sit") and not s["hold"]:                 # hands talk too
                    k = min(f / 8, (len(b["mouth"]) - f) / 8, 1)
                    p["a1n"] += k * (14 + 12 * math.sin(t * 2.6))
                    p["a2n"] += k * (34 + 20 * math.sin(t * 3.4 + 1))
                    p["wn"] += k * 14 * math.sin(t * 3.4)
                    p["hn"] = lerp_hand(p["hn"], SHAPES["soft"], k)
            shake = 2.2 * math.sin(t * 46) if a in b.get("tremble", []) else 0
            w = 92 * CAST[kind]["size"]
            focus = b["cam"].partition(":")[2].split(",") if b["cam"][:3] in ("mid", "clo") else []
            more = {"dim": bool(focus) and a not in focus} if CAST[kind].get("picture") else {}      # the others step back into shade
            cv.save()
            world(1)
            cv.drawOval(skia.Rect.MakeXYWH(s["cx"] - w, sets.GROUND - 13, 2 * w, 28), sets.fill((20, 12, 24), 70))
            _puppets[key].draw(cv, s["cx"] + shake, sets.GROUND, SCALE, s["flip"], p, s["emo"], mouth, t, s["hold"],
                               nod=3.2 * mouth * math.sin(t * 5), **more)
            cv.restore()

    def lamp(strength):                               # flickering lamp light
        if name not in sets.LAMPS or time not in ("night", "storm"):
            return
        a = 0.46 + 0.055 * math.sin(t * 11) + 0.04 * math.sin(t * 23 + 1) + 0.025 * math.sin(t * 37)
        cv.save()
        world(1)
        cv.translate(*sets.LAMPS[name])
        cv.scale(2.4, 2.4)
        cv.drawImage(soft((255, 190, 96), 300), -300, -300, LINEAR, alpha(a * strength))
        cv.restore()

    drawn = False
    for i, (d, im) in enumerate(set_layers(name, time)[cam[2] > 1.9 and not b["cam"].startswith("wide")]):
        if isinstance(im, str):                       # marker: actors standing behind the next layer
            put(True)
            continue
        if d > 1 and not drawn:
            put(False)
            drawn = True
        cv.save()
        world(d)
        cv.drawImage(im, sets.X0, sets.Y0, LINEAR)
        if i == 0 and "birds" in fx:
            birds(cv, t, (60, 50, 70))
        if i == 1 and name == "hill_path" and fl > 0.2:
            bolt(cv, fl, which)
        if i == 1 and name == "amma_room":             # rain outside the window
            cv.clipRect(skia.Rect.MakeXYWH(1088, 298, 214, 224))
            if fl:
                cv.drawColor(skia.Color(220, 230, 255, int(200 * fl)))
            r = random.Random(2)
            for _ in range(34):
                x, y = r.uniform(1080, 1330), (r.uniform(0, 260) + 620 * t) % 260 + 280
                cv.drawLine(x, y, x - 6, y + 24, sets.stroke((190, 208, 236), 2.4, 160))
        cv.restore()
    if not drawn:
        lamp(1.0)
        put(False)
        lamp(0.22)                                  # a little of the glow falls on the actors too
    for k in fx:
        if k != "birds":
            weather(cv, k, t + 3, cam, sc["i"])
    if fl:
        cv.drawColor(skia.Color(214, 224, 255, int(110 * fl)))
    cv.drawImage(vignette(200 if time in ("night", "storm") else 110), 0, 0)


def draw_frame(cv, film: dict, T: float, tmp: skia.Surface) -> None:
    """The picture at film time T. tmp = a spare surface for transitions."""
    scenes = film["scenes"]
    i = max(k for k, s in enumerate(scenes) if s["start"] <= T + 1e-6)
    sc, t = scenes[i], T - scenes[i]["start"]
    kind, old = sc.get("trans", "fade"), scenes[i - 1] if i else None
    if t >= TRANS or (old and kind == "cut"):
        draw_scene(cv, film, sc, t)
    elif kind in ("fade", "flash") or not old:
        k = t / TRANS
        draw_scene(cv, film, old if old and k < 0.5 else sc, old["dur"] + t if old and k < 0.5 else t)
        a = 1 - abs(2 * k - 1) if old else 1 - k
        cv.drawColor(skia.Color(*((255,) * 3 if kind == "flash" else (0,) * 3), int(255 * min(1, a * 1.15))))
    else:
        e = ease(t / TRANS)

        def picture(s, tt):
            tmp.getCanvas().resetMatrix()
            draw_scene(tmp.getCanvas(), film, s, tt)
            return tmp.makeImageSnapshot()
        a, b = picture(old, old["dur"] + t), picture(sc, t)
        cv.clear(skia.ColorBLACK)
        if kind == "slide":
            cv.drawImage(a, -W * e, 0, LINEAR)
            cv.drawImage(b, W * (1 - e), 0, LINEAR)
        elif kind == "zoom":
            for im, z, op in ((a, 1 + 0.9 * e, 1), (b, 0.82 + 0.18 * e, e * 1.3)):
                cv.save()
                cv.translate(W / 2, H / 2)
                cv.scale(z, z)
                cv.drawImage(im, -W / 2, -H / 2, LINEAR, alpha(op))
                cv.restore()
        else:                                           # dissolve
            cv.drawImage(a, 0, 0)
            cv.drawImage(b, 0, 0, LINEAR, alpha(e))
    if film["total"] - T < 1.2:
        cv.drawColor(skia.Color(0, 0, 0, int(255 * min(1, max(0, 1 - (film["total"] - T) / 1.2)))))
