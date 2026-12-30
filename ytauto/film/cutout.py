"""Picture puppets (cut-out animation): a character drawn once by an image generator, cut into pieces, and moved by
the same poses as the vector puppets in puppet.py.

Each picture character is a pair of files in ytauto/film/cast/: <kind>.png (the cut-out picture) and <kind>.yaml (its
joints and arm outlines, in pixels of that picture, plus `base`: the vector kind it stands in for). Any kind found
there can be used in a film script like a vector one, e.g. `kaka: {kind: postman_pic, ...}`.

The picture is cut into three pieces: the two arms (along the outlines in the yaml) and the rest. Each piece is a
triangle mesh tied to its bones, so elbows, knees, hips and the neck bend smoothly instead of splitting; the body keeps
the top of each sleeve as its shoulder, so lifting an arm leaves no hole. Poses are applied as changes from the standing
pose, so a character standing still looks exactly like its picture. Eyes blink and the mouth opens with the voice; the
rest of the face stays as drawn.
"""
import math
from functools import cache
from pathlib import Path

import numpy as np
import skia
import yaml
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from ytauto.film.puppet import BASE, CAST, OUT, Puppet, col

CAST_DIR = Path(__file__).parent / "cast"
HEIGHT = 200            # puppet units from the soles to the top of the head (a vector adult is about 205)
GRID = 6                # mesh spacing in picture pixels
UP = 2                  # pieces are kept at twice the picture size, sharpened
INK = 2.2               # outline thickness in puppet units (about what the vector characters have)
STRETCH = 2.5           # mesh triangles stretched more than this are left out (the gap between the legs)
REACH = 35              # a far arm swung forward more than this (degrees) is drawn in front of the body
LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)

# bone: (from joint, to joint, draw layer). Body bones also have a thickness in the yaml (`width`).
BODY = {"head": ("neck", "head", "head"), "torso": ("neck", "pelvis", "torso")}
ARMS = {}
for s in "nf":
    BODY.update({f"thigh_{s}": (f"hip_{s}", f"knee_{s}", f"leg_{s}"), f"shin_{s}": (f"knee_{s}", f"ankle_{s}", f"leg_{s}"),
                 f"foot_{s}": (f"ankle_{s}", f"toe_{s}", f"leg_{s}")})
    ARMS[s] = {f"up_{s}": (f"shoulder_{s}", f"elbow_{s}"), f"lo_{s}": (f"elbow_{s}", f"wrist_{s}"),
               f"hand_{s}": (f"wrist_{s}", f"hand_{s}")}
BODY_ORDER = ("leg_f", "leg_n", "torso", "head")                   # back to front, within the body
HEAD_TILT = {"sad": 5, "cry": 9, "tender": 3, "worry": 2, "happy": -2, "shock": -4, "fear": -3}


def kinds() -> list[str]:
    return sorted(p.stem for p in CAST_DIR.glob("*.yaml"))


def _seg_dist(px, py, a, b):
    """Distance from every point to the segment a-b."""
    ax, ay, bx, by = *a, *b
    dx, dy = bx - ax, by - ay
    k = np.clip(((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy + 1e-9), 0, 1)
    return np.hypot(px - ax - k * dx, py - ay - k * dy)


def _rot(deg, pivot0, pivot1, pts, scale=1.0):
    """Turn (and scale) points about pivot0 by deg (clockwise on screen), then move pivot0 to pivot1."""
    r = math.radians(deg)
    c, s = math.cos(r) * scale, math.sin(r) * scale
    p = np.asarray(pts, float) - pivot0
    return np.stack([p[..., 0] * c - p[..., 1] * s, p[..., 0] * s + p[..., 1] * c], -1) + pivot1


def _grid(mask):
    """Triangles over every grid cell the mask touches: texture coordinates and triangle corner numbers."""
    h, w = mask.shape
    cells = np.zeros((h // GRID + 1, w // GRID + 1), bool)
    ys, xs = np.nonzero(mask)
    cells[ys // GRID, xs // GRID] = True
    used, tris = {}, []

    def vid(i, j):
        return used.setdefault((i, j), len(used))
    for i, j in zip(*np.nonzero(cells)):
        a, b, c, d = vid(i, j), vid(i, j + 1), vid(i + 1, j + 1), vid(i + 1, j)
        tris.append((a, b, c, a, c, d))
    return np.array([(j * GRID, i * GRID) for i, j in used], float), np.array(tris, int)


def _outlined(rgba, r, outside=None):
    """The piece on top of a dark band r pixels wide around it, like the ink line of the vector characters.
    outside: alpha of the whole figure; if given, the band is drawn only outside it (not along cuts inside the figure)."""
    a = Image.fromarray(rgba[..., 3])
    for _ in range(max(1, round(r / 3))):
        a = a.filter(ImageFilter.MaxFilter(7))
    band = np.asarray(a.filter(ImageFilter.GaussianBlur(1.2)), float)
    if outside is not None:
        band = np.maximum(band * (1 - outside / 255.0), rgba[..., 3])
    out = Image.new("RGBA", a.size, (*OUT, 0))
    out.putalpha(Image.fromarray(band.astype(np.uint8)))
    out.alpha_composite(Image.fromarray(rgba))
    return np.asarray(out)


def _crisp(img: Image.Image) -> np.ndarray:
    """The picture at UP times its size, sharpened, with a hard silhouette (cut-outs from a soft picture look smudged)."""
    big = img.resize((img.width * UP, img.height * UP), Image.LANCZOS)
    rgb = big.convert("RGB").filter(ImageFilter.UnsharpMask(2, 120, 2))
    rgb = ImageEnhance.Color(ImageEnhance.Contrast(rgb).enhance(1.08)).enhance(1.15)    # nearer the bright vector colours
    a = np.clip((np.asarray(big.getchannel("A"), float) - 90) * 4, 0, 255).astype(np.uint8)
    return np.dstack([np.asarray(rgb), a])


def _area(pts, tris):
    a, b, c = pts[tris[:, 0]], pts[tris[:, 1]], pts[tris[:, 2]]
    return (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])


class Piece:
    """One part of the picture as a mesh: its own image, vertices tied to bones, triangles grouped by draw layer."""

    def __init__(self, rgba, bones, weights_of, layer_of=None, outline=0, outside=None):
        """rgba: the piece at UP times the picture's size; outline: thickness of its dark outline in those pixels."""
        if outline:
            rgba = _outlined(rgba, outline, outside)
        pm = rgba.astype(np.float32)
        pm[..., :3] *= pm[..., 3:] / 255
        # stored premultiplied in the surface's own pixel order: otherwise skia converts every pixel on every draw (35x slower)
        self.image = skia.Image.fromarray(np.ascontiguousarray(pm.astype(np.uint8)), colorType=skia.kRGBA_8888_ColorType,
                                          alphaType=skia.kPremul_AlphaType).convert(skia.kN32_ColorType, skia.kPremul_AlphaType)
        h, w = rgba.shape[0] // UP, rgba.shape[1] // UP                # the mesh lives in picture pixels
        self.uv, quads = _grid((rgba[..., 3] > 8).reshape(h, UP, w, UP).any((1, 3)))
        self.bones = bones
        self.weights = weights_of(self.uv)
        self.texs = [skia.Point(*q) for q in (self.uv * UP).tolist()]
        if layer_of is None:
            groups = [(None, quads)]
        else:                                                        # each square goes to the layer of its strongest bone
            centre = self.weights[quads[:, [0, 2]]].mean(1)
            lay = np.array([layer_of[b] for b in bones])[centre.argmax(1)]
            groups = [(name, quads[lay == name]) for name in BODY_ORDER if (lay == name).any()]
        self.groups = [(name, q.reshape(-1, 3), _area(self.uv, q.reshape(-1, 3))) for name, q in groups]

    def positions(self, T):
        pos = np.zeros_like(self.uv)
        for i, b in enumerate(self.bones):
            deg, p0, p1, *scale = T[b]
            pos += self.weights[:, i:i + 1] * _rot(deg, p0, p1, self.uv, *scale)
        return pos

    def triangles(self, pos):
        """Each group's triangles, minus those pulled to more than STRETCH times their size (they would smear)."""
        for name, tris, rest in self.groups:
            ok = np.abs(_area(pos, tris)) <= STRETCH * np.abs(rest) + 1e-6
            yield name, tris[ok].ravel().tolist()


class Rig:
    def __init__(self, kind: str):
        cfg = yaml.safe_load((CAST_DIR / f"{kind}.yaml").read_text(encoding="utf-8"))
        img = Image.open(CAST_DIR / cfg["image"]).convert("RGBA")
        w, h = img.size
        flip = (lambda x, y: (w - x, y)) if cfg.get("mirror") else (lambda x, y: (x, y))
        if cfg.get("mirror"):
            img = ImageOps.mirror(img)
        J = {k: np.array(flip(*v), float) for k, v in cfg["joints"].items()}
        face = cfg.get("face", {})
        self.eyes = [flip(*e) for e in face.get("eyes", [])]
        self.eye = face.get("eye", (10, 6))
        self.mouth = flip(*face["mouth"]) if "mouth" in face else None
        self.mouth_w, self.mouth_h = face.get("mouth_w", 10), face.get("mouth_h", 8)
        self.base, self.J = cfg["base"], J
        # arms drawn spread out: the turn of each arm bone that brings it to hanging down (degrees from straight down, + = forward)
        self.rest = {}
        for s, want in (("n", (-7, -2, 0)), ("f", (8, 13, 10))) if cfg.get("rest_arms") else ():
            chain = [J[f"{j}_{s}"] for j in ("shoulder", "elbow", "wrist", "hand")]
            self.rest[s] = [math.degrees(math.atan2(q[0] - p[0], q[1] - p[1])) - v for p, q, v in zip(chain, chain[1:], want)]
        a = np.asarray(img)
        box = Image.fromarray(a[..., 3]).point(lambda v: 255 if v > 40 else 0).getbbox()
        self.ground, self.cx = float(box[3]), float((J["hip_n"][0] + J["hip_f"][0]) / 2)
        self.u = HEIGHT / (box[3] - box[1])                         # puppet units per pixel
        self.leg = (np.linalg.norm(J["knee_n"] - J["hip_n"]) + np.linalg.norm(J["ankle_n"] - J["knee_n"])) * self.u

        self.head_scale, self.load = cfg.get("head_scale", 1.0), cfg.get("load", False)
        hi = _crisp(img)
        line = cfg.get("ink", INK) / self.u * UP                                     # outline thickness in pixels of `hi`

        def cut(mask):                                               # mask (picture size, 0..1) -> piece of `hi`
            part = hi.copy()
            big = np.asarray(Image.fromarray((mask * 255).astype(np.uint8)).resize((w * UP, h * UP), Image.BILINEAR))
            part[..., 3] = (hi[..., 3] * (big / 255.0)).astype(np.uint8)
            return part

        # the arms, cut along their outlines; the body keeps the top of each sleeve
        rows = np.arange(h, dtype=float)[:, None] * np.ones((1, w))
        body_mask = np.ones((h, w))
        self.arms = {}
        for s in "nf":
            m = Image.new("L", (w, h), 0)
            if s in cfg.get("arms", {}):
                ImageDraw.Draw(m).polygon([flip(*p) for p in cfg["arms"][s]], fill=255)
            m = np.asarray(m.filter(ImageFilter.GaussianBlur(0.8)), float) / 255
            for c in cfg.get("not_arm", []):                         # clothes seen between the fingers stay on the body
                m = m * (np.abs(np.asarray(img)[..., :3].astype(float) - c).max(2) > 34)
            own = cfg.get("arm_images", {}).get(s)                   # the arm is a picture of its own (same canvas as the body)
            if own:
                part = Image.open(CAST_DIR / own).convert("RGBA")
                part = _crisp(ImageOps.mirror(part) if cfg.get("mirror") else part)
            else:
                part = cut(m)
                body_mask *= 1 - m * (rows > J["shoulder_" + s][1] + cfg.get("cap", 40))
            bones = list(ARMS[s])

            def arm_weights(uv, bones=bones, s=s):
                d = np.stack([_seg_dist(uv[:, 0], uv[:, 1], J[ARMS[s][b][0]], J[ARMS[s][b][1]]) for b in bones], 1)
                wt = np.exp(-(d - d.min(1, keepdims=True)) / 9.0)   # rigid away from a joint, a soft bend at one
                return wt / wt.sum(1, keepdims=True)
            self.arms[s] = Piece(part, bones, arm_weights, outline=line)

        width = cfg["width"]
        bones = list(BODY)

        def body_weights(uv):
            d = np.stack([_seg_dist(uv[:, 0], uv[:, 1], J[BODY[b][0]], J[BODY[b][1]]) / width[b.split("_")[0]]
                          for b in bones], 1)
            wt = np.exp(-(d - d.min(1, keepdims=True)) / 0.08)
            return wt / wt.sum(1, keepdims=True)
        body = cut(body_mask)
        if cfg.get("under"):                                         # clothes hidden behind the hands: painted in, or a lifted arm leaves a hole
            hidden = Image.new("RGBA", (w * UP, h * UP), (0, 0, 0, 0))
            d = ImageDraw.Draw(hidden)
            for u in cfg["under"]:
                pts = [tuple(v * UP for v in flip(*p)) for p in u["shape"]]
                d.polygon(pts, fill=(*u["color"], 255))
                if "edge" in u:
                    d.line([tuple(v * UP for v in flip(*p)) for p in u["edge"]], fill=(*OUT, 255), width=round(line * 0.8))
            hidden.alpha_composite(Image.fromarray(body))
            body = np.asarray(hidden).copy()
        self.body = Piece(body, bones, body_weights, {b: BODY[b][2] for b in bones}, outline=line,
                          outside=hi[..., 3])

        sk = []                                                      # skin colour for the eyelids: cheeks under the eyes
        for x, y in self.eyes:
            cheek = int(y + 1.5 * self.eye[1])
            patch = a[cheek:cheek + 6, int(x) - 6:int(x) + 6]
            sk.extend(patch[patch[..., 3] > 200][:, :3].tolist())
        self.skin = tuple(int(v) for v in np.median(sk, 0)) if sk else (190, 140, 110)

    def pose(self, p: dict, tilt: float) -> dict:
        """Where every bone is: {bone: (degrees, pivot in the picture, pivot now)}, plus the palm of each hand."""
        J, T = self.J, {}
        for s in "nf":
            th = -(p["t" + s] - BASE["t" + s])
            sh = -((p["t" + s] - p["k" + s]) - (BASE["t" + s] - BASE["k" + s]))
            hip = J["hip_" + s]
            knee = _rot(th, hip, hip, J["knee_" + s])
            ankle = _rot(sh, J["knee_" + s], knee, J["ankle_" + s])
            T["thigh_" + s], T["shin_" + s], T["foot_" + s] = (th, hip, hip), (sh, J["knee_" + s], knee), (0, J["ankle_" + s], ankle)
        # lower the body so that the lowest sole (or a kneeling knee) touches the ground
        low = max(max(T["foot_" + s][2][1] + self.ground - J["ankle_" + s][1] for s in "nf"),
                  max(T["shin_" + s][2][1] + 0.036 * self.ground for s in "nf"))
        shift = np.array([0.0, self.ground - low + p["dy"] / self.u])
        T = {b: (r, p0, p1 + shift) for b, (r, p0, p1) in T.items()}
        pel = J["pelvis"] + shift
        T["torso"] = (p["lean"], J["pelvis"], pel)
        T["head"] = (tilt, J["neck"], _rot(p["lean"], J["pelvis"], pel, J["neck"]), self.head_scale)
        for s in "nf":
            a1, a2, wr = p["a1" + s], p["a2" + s], p["w" + s]
            b1, b2, bw = BASE["a1" + s], BASE["a2" + s], BASE["w" + s]
            shoulder = _rot(p["lean"], J["pelvis"], pel, J["shoulder_" + s])
            up, lo, hd = -(a1 - b1), -((a1 + a2) - (b1 + b2)), -((a1 + a2 + wr) - (b1 + b2 + bw))
            r1, r2, r3 = self.rest.get(s, (0, 0, 0))
            up, lo, hd = up + r1, lo + r2, hd + r3
            elbow = _rot(up, J["shoulder_" + s], shoulder, J["elbow_" + s])
            wrist = _rot(lo, J["elbow_" + s], elbow, J["wrist_" + s])
            T["up_" + s], T["lo_" + s], T["hand_" + s] = (up, J["shoulder_" + s], shoulder), (lo, J["elbow_" + s], elbow), \
                (hd, J["wrist_" + s], wrist)
            T["palm_" + s] = (wrist + _rot(hd, J["wrist_" + s], wrist, J["hand_" + s])) / 2
        return T


@cache
def rig(kind: str) -> Rig:
    return Rig(kind)


def register() -> None:
    """Make every picture kind usable wherever a vector kind is (sizes, camera framing, walking speed)."""
    for k in kinds():
        if k not in CAST:
            base = yaml.safe_load((CAST_DIR / f"{k}.yaml").read_text(encoding="utf-8"))["base"]
            CAST[k] = {**CAST[base], "picture": True}


def leg_units(kind: str) -> float:
    return rig(kind).leg


class PicturePuppet:
    """Drop-in for Puppet: the same draw() call, drawn from a picture."""

    def __init__(self, kind: str, tint=(1, 1, 1)):
        self.kind, self.rig = kind, rig(kind)
        self.size = CAST[kind]["size"]
        self.vec = Puppet(self.rig.base, tint)                     # for the things held in the hand
        r, g, b = tint
        self.filter = skia.ColorFilters.Matrix([r, 0, 0, 0, 0, 0, g, 0, 0, 0, 0, 0, b, 0, 0, 0, 0, 0, 1, 0])
        self.blink = (sum(map(ord, kind)) % 17) / 17 * 3.7
        # making an image shader costs ~40 ms, so each piece gets its paint once
        self.paints = {id(pc): self._paint(shader=pc.image.makeShader(skia.TileMode.kDecal, skia.TileMode.kDecal, LINEAR))
                       for pc in (self.rig.body, *self.rig.arms.values())}

    def _paint(self, color=None, shader=None, width=None):
        p = skia.Paint(AntiAlias=True, ColorFilter=self.filter)
        if shader is not None:
            p.setShader(shader)
        if color is not None:
            p.setColor(col(color))
        if width is not None:
            p.setStrokeWidth(width)
        return p

    def _mesh(self, cv, piece, T, after=None):
        pos = piece.positions(T)
        paint, pts = self.paints[id(piece)], [skia.Point(*q) for q in pos.tolist()]
        for name, idx in piece.triangles(pos):
            cv.drawVertices(skia.Vertices(skia.Vertices.kTriangles_VertexMode, pts, piece.texs, None, idx), paint)
            if after and name in after:
                after[name]()

    def draw(self, cv, x, y, scale, face, p, emo="neutral", mouth=0.0, t=0.0, hold=None, look=0.0, nod=0.0, seat=None):
        R = self.rig
        T = R.pose(p, p["head"] + p["lean"] * 0.4 + nod + HEAD_TILT.get(emo, 0))
        k = scale * self.size * R.u
        cv.save()
        cv.translate(x, y)
        cv.scale(k * face, k)
        cv.translate(-R.cx, -R.ground)
        reach = p["a1f"] - BASE["a1f"] > REACH                       # reaching forward: seen in front of the chest
        if not reach:
            self._mesh(cv, R.arms["f"], T)
        self._mesh(cv, R.body, T, {"head": lambda: self._face(cv, T["head"], emo, mouth, t)})
        if reach:
            self._mesh(cv, R.arms["f"], T)
        if hold:                                                      # the hand closes over what it holds
            self._item(cv, hold, T, p)
        self._mesh(cv, R.arms["n"], T)
        cv.restore()

    def _item(self, cv, kind, T, p):
        cv.save()
        cv.translate(*map(float, T["palm_n"]))
        cv.scale(1 / self.rig.u, 1 / self.rig.u)
        self.vec._item(cv, kind, 0, 0, p["a1n"] + p["a2n"])
        cv.restore()

    def _face(self, cv, head, emo, mouth, t):
        R = self.rig
        cv.save()
        cv.translate(*map(float, head[2]))
        cv.rotate(float(head[0]))
        cv.scale(head[3], head[3])
        cv.translate(*map(float, -head[1]))
        ew, eh = R.eye
        shut = 1.0 if (t + self.blink) % 3.7 < 0.13 else 0.0             # blinks only: painted lids look like shut eyes
        for ex, ey in R.eyes if shut > 0.05 else []:
            cv.drawOval(skia.Rect.MakeLTRB(ex - ew, ey - eh * 1.15, ex + ew, ey + eh * 1.15), self._paint(R.skin))
            cv.drawLine(ex - ew * 0.8, ey + eh * 0.6, ex + ew * 0.8, ey + eh * 0.6, self._paint((70, 40, 40), width=max(1.6, eh * 0.18)))
        if emo == "cry":                                                 # running tears
            for i, (ex, ey) in enumerate(R.eyes):
                run = 5.5 * eh
                cv.drawLine(ex, ey + eh, ex, ey + eh + run * 0.8, self._paint((200, 230, 250, 110), width=0.35 * eh))
                for j in range(2):
                    q = (t * 0.75 + j * 0.5 + i * 0.2) % 1
                    cv.drawCircle(ex, ey + eh + q * run, eh * (0.42 - 0.1 * q), self._paint((176, 220, 252, int(240 * (1 - q * 0.5)))))
        self._load(cv)
        self.lips(cv, mouth)
        cv.restore()

    def _load(self, cv):
        R = self.rig
        if R.load:                                                       # a porter's luggage: cloth ring, trunk and bag
            cv.save()
            cv.translate(*map(float, R.J["head"]))
            cv.scale(1 / R.u, 1 / R.u)
            for x0, y0, w, h, c in ((-20, -6, 40, 10, (236, 226, 200)), (-46, -40, 92, 35, (52, 92, 158)), (-34, -66, 68, 27, (150, 90, 54))):
                box = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(x0, y0, w, h), 4, 4)
                cv.drawRRect(box, self._paint(c))
                edge = self._paint(OUT, width=INK)
                edge.setStyle(skia.Paint.kStroke_Style)
                cv.drawRRect(box, edge)
            cv.drawLine(-46, -24, 46, -24, self._paint(OUT, width=INK))
            cv.restore()

    def lips(self, cv, mouth):
        R = self.rig
        if R.mouth is not None and mouth > 0.05:
            mx, my = R.mouth
            mw, mh = R.mouth_w * (0.75 + 0.35 * mouth), 1.5 + R.mouth_h * mouth
            cv.drawOval(skia.Rect.MakeXYWH(mx - mw, my - 1, 2 * mw, mh), self._paint((74, 28, 34)))
            if mouth > 0.35:
                cv.drawOval(skia.Rect.MakeXYWH(mx - mw * 0.5, my + mh * 0.45, mw, mh * 0.5), self._paint((176, 82, 86)))


register()


def whole(kind: str) -> Image.Image:
    """The character as they were drawn: body and arms put together again, not posed; looks right (transparent background)."""
    cfg = yaml.safe_load((CAST_DIR / f"{kind}.yaml").read_text(encoding="utf-8"))
    im = Image.open(CAST_DIR / cfg["image"]).convert("RGBA")
    for part in cfg.get("arm_images", {}).values():
        im.alpha_composite(Image.open(CAST_DIR / part).convert("RGBA"))
    return ImageOps.mirror(im) if cfg.get("mirror") else im


class StillPuppet:
    """The drawing itself: no bending arms, legs or eyelids. It only breathes, sways a little while speaking, and moves its lips."""

    def __init__(self, kind: str, tint=(1, 1, 1)):
        self.kind, self.rig = kind, rig(kind)
        self.size = CAST[kind]["size"]
        pm = _outlined(_crisp(whole(kind)), 1.1 / self.rig.u * UP).astype(np.float32)
        pm[..., :3] *= pm[..., 3:] / 255
        self.image = skia.Image.fromarray(np.ascontiguousarray(pm.astype(np.uint8)), colorType=skia.kRGBA_8888_ColorType,
                                          alphaType=skia.kPremul_AlphaType).convert(skia.kN32_ColorType, skia.kPremul_AlphaType)
        self.faces = PicturePuppet(kind, tint)                     # for the lips
        r, g, b = tint
        self.paint, self.dim = (skia.Paint(AntiAlias=True, ColorFilter=skia.ColorFilters.Matrix(
            [r * k, 0, 0, 0, 0, 0, g * k, 0, 0, 0, 0, 0, b * k, 0, 0, 0, 0, 0, 1, 0])) for k in (1.0, 0.62))
        self.phase = sum(map(ord, kind)) % 7

    def draw(self, cv, x, y, scale, face, p, emo="neutral", mouth=0.0, t=0.0, hold=None, look=0.0, nod=0.0, seat=None, dim=False):
        R = self.rig
        k = scale * self.size * R.u
        cv.save()
        cv.translate(x, y)
        cv.rotate(0.35 * math.sin(t * 0.9 + self.phase) + 0.10 * nod)
        cv.scale(k * face, k * (1 + 0.004 * math.sin(t * 2.1 + self.phase)))
        cv.translate(-R.cx, -R.ground)
        cv.save()
        cv.scale(1 / UP, 1 / UP)
        cv.drawImage(self.image, 0, 0, LINEAR, self.dim if dim else self.paint)
        cv.restore()
        self.faces._load(cv)
        if not dim:
            self.faces.lips(cv, mouth)
        cv.restore()
