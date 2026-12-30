"""Turns drawn pictures into characters that move and talk, without a person (runs in .github/workflows/film-cast.yml).

picture (<name>_<seed>.png on the `pictures` branch) -> cut out -> Gemini marks joints and face -> the arms are found in the
picture itself (watershed along its ink lines) -> test poses -> Gemini judges the test poses -> the best good one becomes
cast/<name>_ai.yaml. Rejected ones are noted in cast_state.json, so film_pictures.py draws new versions of them.
"""
import io
import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import yaml
from PIL import Image, ImageDraw, ImageFilter

from ytauto.film import cutout
from ytauto.story.gemini import GeminiError, generate_json

HERE = Path(__file__).parent
STATE, ROLES = HERE / "cast_state.json", HERE / "cast_roles.yaml"
PASS = 6.5                                           # of 10, from the judge
SIDES = ("left", "right")

MARK = """This is one cartoon character on a plain background. Mark exact points, each as exactly two numbers [y, x] (never a box, except the eyes), 0-1000 relative to the image height and width.
"left" and "right" mean the side of the IMAGE, not the character's own side. Return ONLY JSON:
{"head_top": [y,x], "neck": [y,x] (under the chin, where the head meets the neck),
"mouth": [y,x] (centre of the lips), "mouth_width": number (0-1000 of the image width), "eye_left": [y0,x0,y1,x1] (box around the whole white of the eye), "eye_right": [y0,x0,y1,x1],
"shoulder_left": [y,x], "elbow_left": [y,x], "wrist_left": [y,x], "fingertips_left": [y,x], "shoulder_right": [y,x], "elbow_right": [y,x], "wrist_right": [y,x], "fingertips_right": [y,x],
"hip_left": [y,x], "knee_left": [y,x], "ankle_left": [y,x], "toe_left": [y,x], "hip_right": [y,x], "knee_right": [y,x], "ankle_right": [y,x], "toe_right": [y,x],
"both_arms_fully_visible": true or false, "hands_empty": true or false, "looks_like": "age, sex, clothes in 10 words"}"""

JUDGE = """These are test sheets of cartoon puppets. The first two images are references: image 1 is ACCEPTED quality (score 8: small seams at the
shoulder and hip are normal for this kind of puppet), image 2 is REJECTED (score 3: torn legs, sleeve cut wrongly, face parts in the wrong place).
Score the next images against them, one puppet per image, in the order {names}. Each sheet shows the original drawing at the far left, then the same
puppet standing, walking, pointing, kneeling, and its face talking, blinking and crying. Judge like a strict animation director whether it can be used in a film. Look for: torn or
missing body parts, holes, an arm that is left hanging on the body or doubled, an arm cut through the clothes, joints that bend in the wrong place, a mouth or
eyelid not on the mouth or eye. Small seams do not matter. Score 0-10: 10 clean, 7 a viewer would notice nothing disturbing, 4 clearly broken in one pose, 0 unusable.
Return ONLY JSON: {{"puppets": [{{"name": "...", "score": 0, "problems": "short"}}]}}"""


# ---------- cut out ----------

def cut_out(src: Path) -> Image.Image:
    from ytauto.story import images
    im = Image.open(src).convert("RGB")
    a = np.asarray(images._alpha_rembg(im) or images._alpha_simple(im)).copy()
    from scipy import ndimage as nd
    rgb = np.asarray(im).astype(int)
    white = (rgb.min(2) > 243) & (np.ptp(rgb, axis=2) < 8)
    paper = images._border_connected((white & (a < 200)) | (a < 60))   # white around the figure; white clothes are solid for rembg
    lab, n = nd.label(white & ~paper)                                 # and closed white gaps between arm and waist
    for i, sl in enumerate(nd.find_objects(lab), 1):
        spot = lab[sl] == i
        cy, cx = (sl[0].start + sl[0].stop) / 2 / len(a), (sl[1].start + sl[1].stop) / 2
        fig = np.nonzero((a[sl[0]] > 60).any(0))[0]                  # pure white near the side of the chest: a gap, not a shirt
        gap = 0.36 < cy < 0.62 and rgb[sl][spot].min() >= 244 and np.median(rgb[sl][spot]) >= 253 and len(fig) \
            and abs(cx - (fig[0] + fig[-1]) / 2) > 0.18 * (fig[-1] - fig[0]) and spot.sum() < 0.01 * a.size
        if spot.sum() > 150 and (np.median(a[sl][spot]) < 128 or gap):
            paper[sl] |= spot
    a[paper] = 0
    a[a < 60] = 0
    lab, n = nd.label(a > 0)
    if n > 1:                                                        # specks
        a[lab != 1 + np.argmax(nd.sum(a > 0, lab, range(1, n + 1)))] = 0
    out = im.convert("RGBA")
    out.putalpha(Image.fromarray(a).filter(ImageFilter.MinFilter(3)))
    x0, y0, x1, y1 = out.getchannel("A").point(lambda v: 255 if v > 90 else 0).getbbox()
    return out.crop((x0 - 4, y0 - 4, x1 + 4, y1 + 4))


def _png(im: Image.Image) -> bytes:
    bg = Image.new("RGB", im.size, "white")
    bg.paste(im, (0, 0), im if im.mode == "RGBA" else None)
    b = io.BytesIO()
    bg.save(b, "PNG")
    return b.getvalue()


# ---------- joints ----------

EYES = ("eye_left", "eye_right")
POINTS = ("head_top", "neck", "mouth", *(f"{j}_{s}" for s in SIDES for j in ("shoulder", "elbow", "wrist", "fingertips", "hip", "knee", "ankle", "toe")))


def mark(im: Image.Image, times: int = 3) -> dict:
    """The middle of several answers: a single one now and then puts a point on the wrong side or returns a box."""
    good, png = [], _png(im)

    def ask(_):
        return generate_json(MARK, temperature=0.2, lite=True, images=[png])
    with ThreadPoolExecutor(3) as pool:
        answers = list(pool.map(ask, range(times + 1)))
    for m in answers:
        if not all(isinstance(m.get(k), list) and len(m[k]) == 2 for k in POINTS):
            continue
        for a in ("shoulder elbow wrist fingertips", "hip knee ankle toe"):        # sides by where the points are, before mixing answers
            a = a.split()
            if m[f"{a[-2]}_left"][1] > m[f"{a[-2]}_right"][1]:
                for j in a:
                    m[f"{j}_left"], m[f"{j}_right"] = m[f"{j}_right"], m[f"{j}_left"]
        if all(isinstance(m.get(k), list) and len(m[k]) == 4 for k in EYES) and m["eye_left"][1] > m["eye_right"][1]:
            m["eye_left"], m["eye_right"] = m["eye_right"], m["eye_left"]
        good.append(m)
        if len(good) == times:
            break
    if not good:
        raise ValueError("no usable marks")
    out = {k: np.median([m[k] for m in good], 0).tolist() for k in POINTS}
    for k in EYES:
        boxes = [m[k] for m in good if isinstance(m.get(k), list) and len(m[k]) == 4]
        if 2 * len(boxes) > len(good):
            out[k] = np.median(boxes, 0).tolist()
    for k in ("both_arms_fully_visible", "hands_empty"):
        out[k] = 2 * sum(m.get(k) is not False for m in good) > len(good)
    widths = [m["mouth_width"] for m in good if isinstance(m.get("mouth_width"), (int, float))]
    return out | {"mouth_width": float(np.median(widths)) if widths else 40}

def joints(im: Image.Image, m: dict) -> dict:
    """Gemini's answer in pixels, with the sides put right by where the points really are."""
    w, h = im.size
    solid = np.asarray(im.getchannel("A")) > 90

    def px(k):
        y, x = m[k][:2]
        return np.array([x * w / 1000, y * h / 1000])

    def inside(p, reach=60):                                         # a point beside the figure moves to the nearest pixel of it
        x, y = int(np.clip(p[0], 0, w - 1)), int(np.clip(p[1], 0, h - 1))
        if solid[y, x]:
            return p
        ys, xs = np.nonzero(solid[max(0, y - reach):y + reach, max(0, x - reach):x + reach])
        if not len(xs):
            raise ValueError("a joint is far outside the figure")
        xs, ys = xs + max(0, x - reach), ys + max(0, y - reach)
        i = np.argmin((xs - x) ** 2 + (ys - y) ** 2)
        return np.array([xs[i], ys[i]], float)
    P = {}
    for limb in (("shoulder", "elbow", "wrist", "fingertips"), ("hip", "knee", "ankle", "toe")):
        a, b = [[px(f"{j}_{s}") for j in limb] for s in SIDES]
        k = 2 if limb[0] == "shoulder" else 1                        # wrists / knees tell the sides apart
        if a[k][0] > b[k][0]:
            a, b = b, a
        for s, pts in zip(SIDES, (a, b)):
            P.update({f"{j}_{s}": inside(p) for j, p in zip(limb, pts)})
    P.update({k: px(k) for k in ("head_top", "neck", "mouth")})
    # hips and knees: measured on hand-made characters, Gemini marks hips 4% too high and drifts sideways, so they come from the outline
    foot = (P["ankle_left"][1] + P["ankle_right"][1]) / 2
    hip = min((P["hip_left"][1] + P["hip_right"][1]) / 2 + 0.04 * h, foot - 0.28 * h)
    low = max(P["fingertips_left"][1], P["fingertips_right"][1]) + 0.01 * h      # below the hands only the legs are left
    row = int(np.clip(max(hip + 0.06 * h, low), 0, 0.5 * (hip + foot) + 0.1 * h))
    xs = np.nonzero(solid[row:row + 9].any(0))[0]
    for s, q in zip(SIDES, (0.26, 0.74)):
        P[f"hip_{s}"] = np.array([xs[0] + q * (xs[-1] - xs[0]), hip])
        P[f"knee_{s}"] = (P[f"hip_{s}"] + P[f"ankle_{s}"]) / 2
    P["pelvis"] = (P["hip_left"] + P["hip_right"]) / 2 - [0, 0.036 * h]
    eyes = []
    for s in SIDES:
        e = m.get(f"eye_{s}")
        if e and len(e) == 4:
            y0, x0, y1, x1 = e[0] * h / 1000, e[1] * w / 1000, e[2] * h / 1000, e[3] * w / 1000
            eyes.append(((x0 + x1) / 2, (y0 + y1) / 2, abs(x1 - x0) / 2, abs(y1 - y0) / 2))
    if len(eyes) == 2 and abs(eyes[0][0] - eyes[1][0]) < eyes[0][2]:       # a profile: one eye reported twice
        eyes = eyes[:1]
    P["eyes"] = eyes
    return P


def _line(shape, pts, width) -> np.ndarray:
    m = Image.new("L", shape[::-1], 0)
    ImageDraw.Draw(m).line([tuple(p) for p in pts], fill=1, width=int(width), joint="curve")
    return np.asarray(m) > 0


def split(im: Image.Image, P: dict) -> tuple[dict, Image.Image, list[str]]:
    """{side: arm picture}, the body without them (clothes behind the arms painted in), and what is wrong."""
    from scipy import ndimage as nd
    from skimage.segmentation import watershed
    rgba = np.asarray(im).copy()
    h, w = rgba.shape[:2]
    solid = rgba[..., 3] > 90
    lum = nd.gaussian_filter(rgba[..., :3].astype(float), (1, 1, 0))
    edge = np.sqrt(sum(nd.sobel(lum[..., c], 0) ** 2 + nd.sobel(lum[..., c], 1) ** 2 for c in range(3))) + 1.5 * (255 - lum.mean(2))
    seeds = np.zeros((h, w), int)
    chest = (P["shoulder_left"] + P["shoulder_right"]) / 2
    seeds[_line((h, w), [P["head_top"], P["neck"], chest, P["pelvis"]], 0.05 * h)] = 3
    for s in SIDES:
        seeds[_line((h, w), [P["pelvis"], P[f"hip_{s}"], P[f"knee_{s}"], P[f"ankle_{s}"], P[f"toe_{s}"]], 0.012 * h)] = 3
    reach = {}
    for i, s in enumerate(SIDES, 1):
        sh, el, wr, tip = (P[f"{j}_{s}"] for j in ("shoulder", "elbow", "wrist", "fingertips"))
        seeds[_line((h, w), [sh + 0.45 * (el - sh), el, wr, wr + 0.6 * (tip - wr)], 0.010 * h)] = i
        yy, xx = np.mgrid[0:h, 0:w]
        P[f"_arm_{s}"] = (sh, el)
        reach[i] = np.min([cutout._seg_dist(xx, yy, a, b) for a, b in ((sh, el), (el, wr), (wr, tip))], 0)
    seeds[~solid] = 0
    part = watershed(edge, seeds, mask=solid)
    arms, wrong, body = {}, [], rgba.copy()
    cut = np.zeros((h, w), bool)
    for i, s in enumerate(SIDES, 1):
        sh, el = P[f"_arm_{s}"]
        m = (part == i) & (reach[i] < 0.075 * h)
        d = sh + np.array([[0.6], [0.8], [1.0]]) * (el - sh)             # how thick the upper arm is, then nothing wider than that
        runs = [m[int(y), max(0, int(x - 0.075 * h)):int(x + 0.075 * h)].sum() for x, y in d]
        thick = float(np.clip(np.median(runs) * abs(el[1] - sh[1]) / (np.linalg.norm(el - sh) + 1e-6), 0.03 * h, 0.11 * h))    # rows cross a slanted arm at an angle
        root = np.hypot(xx - sh[0], yy - sh[1]) < 0.4 * np.linalg.norm(el - sh)       # strict only at the shoulder: sleeves get wide further down
        m &= (reach[i] < 0.62 * thick + 0.008 * h) | ~root
        m = nd.binary_opening(m, iterations=2)
        lab, n = nd.label(m)
        if n:
            m = lab == 1 + np.argmax(nd.sum(m, lab, range(1, n + 1)))
        if P.get("round_tops"):                                          # a full round top: a pointed one comes off the shoulder
            m |= (cutout._seg_dist(xx, yy, sh, sh + 0.35 * (el - sh)) < 0.5 * thick) & solid
        m = nd.binary_fill_holes(m) & solid
        for j in ("elbow", "wrist") if abs(el[0] - sh[0]) < 0.4 * abs(el[1] - sh[1]) else ():      # a hanging arm: to its middle
            y = int(P[f"{j}_{s}"][1])
            xs = np.nonzero(m[y - 3:y + 4].any(0))[0]
            if len(xs) and xs[-1] - xs[0] < 0.1 * h:
                P[f"{j}_{s}"] = np.array([(xs[0] + xs[-1]) / 2, y])
        length = sum(np.linalg.norm(P[f"{a}_{s}"] - P[f"{b}_{s}"]) for a, b in (("shoulder", "elbow"), ("elbow", "wrist"), ("wrist", "fingertips")))
        if not 0.2 * h < length < 0.6 * h:
            wrong.append(f"{s} arm has a strange length")
        if m.sum() < 0.35 * length * 0.045 * h:
            wrong.append(f"{s} arm not found")
        soft = nd.gaussian_filter(m.astype(float), 0.8)
        arm = rgba.copy()
        arm[..., 3] = (rgba[..., 3] * np.clip(soft * 1.15, 0, 1)).astype(np.uint8)
        arms[s] = Image.fromarray(arm)
        cut |= m & (np.hypot(xx - sh[0], yy - sh[1]) > 0.55 * thick)     # the body keeps a round end of the sleeve as its shoulder
    # rows of the body that an arm covered: filled with the clothes next to it, up to the body's own outline
    near = nd.binary_dilation(cut, iterations=int(0.02 * h))
    thin = solid & ~cut & ~nd.binary_opening(solid & ~cut, iterations=max(3, int(0.006 * h))) & near
    lab, n = nd.label(solid & ~cut & ~thin)                              # slivers and crumbs the arm left on the body go with it
    if n > 1:
        thin |= (lab > 0) & (lab != 1 + np.argmax(nd.sum(lab > 0, lab, range(1, n + 1))))
    cut |= thin
    keep = solid & ~cut
    hole = np.zeros((h, w), bool)
    left, right = np.full(h, np.nan), np.full(h, np.nan)
    for y in np.nonzero(keep.any(1))[0]:
        xs = np.nonzero(keep[y])[0]
        left[y], right[y] = xs[0], xs[-1]
    ok = ~np.isnan(left)
    left[ok] = np.minimum(left[ok], nd.median_filter(left[ok], 41))
    right[ok] = np.maximum(right[ok], nd.median_filter(right[ok], 41))
    xx = np.arange(w)
    for y in np.nonzero(ok)[0]:
        hole[y] = cut[y] & (xx >= left[y]) & (xx <= right[y])
    plain = nd.binary_erosion(keep, iterations=3) & (lum.mean(2) > 60)
    if hole.any() and plain.any():
        iy, ix = nd.distance_transform_edt(~plain, return_distances=False, return_indices=True)
        body[hole, :3] = nd.median_filter(rgba[iy, ix, :3], size=(9, 9, 1))[hole]
    alpha = np.where(cut & ~hole, 0, rgba[..., 3])
    body[..., 3] = np.minimum(rgba[..., 3], nd.gaussian_filter(alpha.astype(float), 0.7) * 1.1).astype(np.uint8)
    return arms, Image.fromarray(body), wrong


def build(im: Image.Image, m: dict, kind: str, role: dict, out: Path = cutout.CAST_DIR) -> list[str]:
    """Writes cast/<kind>.*; returns the reasons why it cannot be used (empty = try the test poses)."""
    P = joints(im, m)
    w, h = im.size
    if role.get("shoulder_shift"):                                    # chosen by eye for a drawing whose shoulders were marked too near the neck
        dx, dy = role["shoulder_shift"]
        out_l = -1 if P["shoulder_left"][0] < P["shoulder_right"][0] else 1
        P["shoulder_left"], P["shoulder_right"] = P["shoulder_left"] + [out_l * dx, dy], P["shoulder_right"] + [-out_l * dx, dy]
        P["round_tops"] = True
    arms, body, wrong = split(im, P)
    if m.get("both_arms_fully_visible") is False:
        wrong.append("an arm is hidden")
    if m.get("hands_empty") is False:
        wrong.append("something in the hands")
    if h < 800:
        wrong.append("the figure is too small")
    if not P["eyes"]:
        wrong.append("no eyes found")
    order = [P["head_top"][1], P["neck"][1], P["pelvis"][1], min(P["knee_left"][1], P["knee_right"][1]), min(P["ankle_left"][1], P["ankle_right"][1])]
    if order != sorted(order):
        wrong.append("joints out of order")
    if wrong:
        return wrong
    mirror = bool(P["mouth"][0] < P["neck"][0])                      # looking left: the mouth is left of the neck
    # after mirroring the puppet faces right: the arm nearer the viewer is then the one on the left of the picture
    side = {"n": "right", "f": "left"} if mirror else {"n": "left", "f": "right"}
    J = {"head": P["head_top"], "neck": P["neck"], "pelvis": P["pelvis"]}
    for o, s in side.items():
        J |= {f"{q}_{o}": P[f"{j}_{s}"] for q, j in (("shoulder", "shoulder"), ("elbow", "elbow"), ("wrist", "wrist"), ("hand", "fingertips"),
                                                     ("hip", "hip"), ("knee", "knee"), ("ankle", "ankle"), ("toe", "toe"))}
        arms[s].save(out / f"{kind}_arm_{o}.png", optimize=True)
    body.save(out / f"{kind}.png", optimize=True)
    span = np.linalg.norm(P["shoulder_left"] - P["shoulder_right"])
    head_h = P["neck"][1] - P["head_top"][1]
    ew, eh = np.mean([e[2] for e in P["eyes"]]), np.mean([e[3] for e in P["eyes"]])
    mw = float(np.clip((m.get("mouth_width") or 40) * w / 2000, 0.06 * head_h, 0.13 * head_h))
    big = 1.0 if role.get("child") else float(np.clip(0.215 * h / head_h, 1.0, 1.3))       # faces must read in wide shots
    cfg = {"base": role["base"], "image": f"{kind}.png", "arm_images": {o: f"{kind}_arm_{o}.png" for o in "nf"}, "mirror": mirror, "rest_arms": True,
           "joints": {k: [round(float(v)) for v in p] for k, p in J.items()}, "head_scale": round(big, 2), "ink": 1.1,
           "width": {"head": round(0.45 * head_h), "torso": round(max(0.8 * span, 0.09 * h)), "thigh": round(0.055 * h), "shin": round(0.045 * h), "foot": round(0.035 * h)},
           "face": {"eyes": [[round(e[0]), round(e[1])] for e in P["eyes"]], "eye": [round(float(ew)) + 1, round(float(eh)) + 1],
                    "mouth": [round(float(v)) for v in P["mouth"]], "mouth_w": round(mw), "mouth_h": round(mw * 1.05)},
           "id": role["id"], "voice": role["voice"], "about": role["about"]}
    (out / f"{kind}.yaml").write_text("# made by ytauto/film/autorig.py from a FLUX.1-schnell (Apache-2.0) picture\n"
                                      + yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False, default_flow_style=None, width=140), encoding="utf-8", newline="\n")
    return []


# ---------- test poses and judging ----------

def sheet(kind: str, original: Image.Image) -> Image.Image:
    import skia

    from ytauto.film.puppet import pose
    cutout.rig.cache_clear()
    cutout.CAST.pop(kind, None)
    cutout.register()
    P = cutout.PicturePuppet(kind)
    k = 520 / (208 * P.size)
    s = skia.Surface(2200, 600)
    cv = s.getCanvas()
    cv.clear(skia.Color(214, 226, 214))
    P.blink = 0
    shots = [(pose("idle", 0.5), "neutral"), (pose("walk", 0.0, 1.1), "neutral"), (pose("point", 1), "angry"), (pose("kneel", 1), "sad")]
    for i, (p, emo) in enumerate(shots):
        P.draw(cv, 440 + i * 290, 575, k, 1, p, emo, 0.0, 1.0)
    R = P.rig                                                       # close-ups: every head equally large, the neck at the same height
    zoom = 300 / ((R.J["neck"][1] - R.J["head"][1]) * R.u * P.size * R.head_scale)
    low = 420 + (R.ground - R.J["neck"][1]) * R.u * P.size * zoom
    for i, (emo, mouth, t) in enumerate((("neutral", 0.9, 1.0), ("neutral", 0.0, 0.05), ("cry", 0.4, 1.0))):
        cv.save()
        cv.clipRect(skia.Rect.MakeXYWH(1480 + i * 240, 0, 236, 600))
        P.draw(cv, 1598 + i * 240, low, zoom, 1, pose("idle", 0.5), emo, mouth, t)
        cv.restore()
    im = Image.fromarray(s.toarray(colorType=skia.kRGBA_8888_ColorType)).convert("RGB")
    o = original.copy()
    o.thumbnail((270, 580))
    im.paste(o, (10, 10), o)
    return im


def _names(cfg: dict) -> list[str]:
    return list(cfg.get("characters") or {})


def _character(name: str, st: dict, pics: Path, review: Path, first_seed: int, role: dict, refs: list[bytes]) -> None:
    """Tries every new drawing of one character and keeps the best one if it is good enough."""
    tries = []
    for f in sorted(pics.glob(f"{name}_*.png")):
        seed = f.stem.rsplit("_", 1)[1]
        if seed in st["tried"] or f.stem.rsplit("_", 1)[0] != name or int(seed) < first_seed:
            continue
        kind = f"{name}_try{seed}"
        try:
            im = cut_out(f)
            wrong = build(im, mark(im), kind, role)
            if not wrong:
                sh = sheet(kind, im)
                sh.save(review / f"{f.stem}.jpg", quality=85)
                tries.append((seed, kind, sh))
        except (KeyError, ValueError, TypeError, IndexError) as e:           # an answer with missing or senseless points
            wrong = [f"marking failed: {type(e).__name__} {e}"]
        if wrong:
            st["tried"][seed] = {"score": 0, "problems": "; ".join(wrong)}
            print(f"  {f.stem}: {'; '.join(wrong)}", flush=True)
    if not tries:
        return
    names = [k for _, k, _ in tries]
    votes = [generate_json(JUDGE.format(names=", ".join(names)), temperature=0.2, lite=True, images=[*refs, *(_png(t[2]) for t in tries)], expect="puppets")["puppets"]
             for _ in range(2)]
    votes = [v[-len(tries):] for v in votes if len(v) >= len(tries)]
    scores = {}
    for k, (seed, kind, _) in enumerate(tries):
        v = [x[k] for x in votes]
        scores[seed] = float(np.mean([float(x.get("score") or 0) for x in v])) if v else 0.0
        st["tried"][seed] = {"score": scores[seed], "problems": " / ".join(str(x.get("problems", "")) for x in v)[:300]}
        print(f"  {name}_{seed}: {scores[seed]}  {st['tried'][seed]['problems']}", flush=True)
    seed, kind, _ = max(tries, key=lambda t: scores[t[0]])
    if scores[seed] >= PASS:
        st["ready"] = True
        for part in ("", "_arm_n", "_arm_f"):
            shutil.copy2(cutout.CAST_DIR / f"{kind}{part}.png", cutout.CAST_DIR / f"{name}_ai{part}.png")
        y = (cutout.CAST_DIR / f"{kind}.yaml").read_text(encoding="utf-8").replace(kind, f"{name}_ai")
        (cutout.CAST_DIR / f"{name}_ai.yaml").write_text(y, encoding="utf-8", newline="\n")


def run(pics: Path, review: Path) -> int:
    """Rig every picture that has not been tried; returns how many characters are ready."""
    pictures = yaml.safe_load((HERE / "pictures.yaml").read_text(encoding="utf-8"))
    roles = yaml.safe_load(ROLES.read_text(encoding="utf-8"))
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    review.mkdir(parents=True, exist_ok=True)
    refs = [(HERE / "cast_ref" / f).read_bytes() for f in ("good.jpg", "bad.jpg")]
    for name in _names(pictures):
        st = state.setdefault(name, {"ready": False, "tried": {}})
        if not st["ready"]:
            try:
                _character(name, st, pics, review, min(pictures["poses"]), roles["characters"][name], refs)
            except GeminiError as e:                                # what is finished is kept; the next run goes on here
                print(f"  {name}: Gemini did not answer, left for the next run ({str(e)[-120:]})", flush=True)
                os.environ["GEMINI_PATIENCE_MIN"] = "0"             # it was waited for once: the rest get one try each
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    for f in cutout.CAST_DIR.glob("*_try*"):
        f.unlink()
    for name, role in roles["places"].items():                      # places need no rig
        src, dst = pics / f"{name}_{pictures['place_seed']}.png", HERE / "backdrops" / f"{name}_ai.webp"
        if src.exists() and not dst.exists():
            Image.open(src).convert("RGB").save(dst, quality=92)
            dst.with_suffix(".yaml").write_text(yaml.safe_dump(role, allow_unicode=True), encoding="utf-8", newline="\n")
            print(f"  place {name} ready")
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    ready = [n for n, s in state.items() if s["ready"]]
    print(f"ready: {len(ready)} of {len(_names(pictures))}: {', '.join(ready)}")
    return len(ready)
