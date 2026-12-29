"""Talking mouths for the story cut-outs.

1. Where is the mouth? Gemini (free text model, image input) finds each character's lips once;
   the box is cached next to the cut-out as <id>.mouth.json.
2. Which shape, when? Rhubarb Lip Sync (https://github.com/DanielSWolf/rhubarb-lip-sync, MIT) reads
   each voice clip with its language-independent "phonetic" recogniser and returns timed mouth
   shapes A-H, X. Without the binary, a loudness-based fallback picks closed / half / open.
3. Drawing: while a character speaks, the open shapes are painted over their lips (skin-coloured
   patch, dark mouth, teeth, tongue). Closed shapes and silence show the original drawing.

Rhubarb is found via the RHUBARB env var, then PATH, then .tools/rhubarb*/rhubarb[.exe].
"""
import base64
import io
import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter

from ytauto.config import ROOT
from ytauto.story import audio
from ytauto.story.gemini import API, api_key, candidate_models, _extract_json

OPEN = {"B", "C", "D", "E", "F", "G", "H"}
# (width, height) of the opening as a fraction of the lips' width
SHAPES = {"B": (0.80, 0.22), "C": (0.85, 0.34), "D": (0.95, 0.55), "E": (0.72, 0.42),
          "F": (0.42, 0.36), "G": (0.80, 0.20), "H": (0.85, 0.38)}
TEETH = {"B": 0.5, "C": 0.28, "D": 0.22, "G": 0.55}
TONGUE = {"C", "D", "E", "H"}

failures: list[str] = []


# ---------- where is the mouth ----------

MOUTH_PROMPT = ('Find the character\'s face and mouth. Return JSON {"face": [ymin, xmin, ymax, xmax], '
                '"mouth": [ymin, xmin, ymax, xmax]} with coordinates normalised to 0-1000. The mouth box '
                'covers only the lips. If no mouth is visible return {"mouth": null}.')


def _ask_mouth(img: Image.Image) -> dict | None:
    bg = Image.new("RGB", img.size, (200, 200, 200))
    bg.paste(img, (0, 0), img)
    buf = io.BytesIO()
    bg.save(buf, "PNG")
    body = {"contents": [{"parts": [{"inline_data": {"mime_type": "image/png",
                                                     "data": base64.b64encode(buf.getvalue()).decode()}},
                                    {"text": MOUTH_PROMPT}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0}}
    key = api_key()
    errors = []
    for model in candidate_models(key)[:3]:  # an optional extra: do not wait for every model
        try:
            r = requests.post(f"{API}/models/{model}:generateContent", params={"key": key}, json=body, timeout=25)
        except requests.RequestException as e:
            errors.append(f"{model}: {type(e).__name__}")
            continue
        if r.status_code != 200:
            errors.append(f"{model}: HTTP {r.status_code}")
            continue
        try:
            parts = r.json()["candidates"][0]["content"]["parts"]
            d = _extract_json("".join(p.get("text", "") for p in parts if not p.get("thought")))
        except (KeyError, IndexError, ValueError):
            errors.append(f"{model}: unusable reply")
            continue
        if isinstance(d, list):  # the model's own detection format: [{"box_2d": [...], "label": ...}]
            d = {x.get("label"): x.get("box_2d") for x in d if isinstance(x, dict)}
        return d
    raise RuntimeError("; ".join(errors[-4:]))


def locate_mouth(picture: Path) -> tuple[float, float, float, float] | None:
    """mouth_box for a library picture: the caller stores the answer, so no cache file is left behind."""
    box = mouth_box(picture)
    picture.with_suffix(".mouth.json").unlink(missing_ok=True)
    return box


def mouth_box(sprite_path: Path) -> tuple[float, float, float, float] | None:
    """(x0, y0, x1, y1) of the lips as fractions of the cut-out, cached; None if unknown."""
    cache = sprite_path.with_suffix(".mouth.json")
    if cache.exists():
        d = json.loads(cache.read_text(encoding="utf-8"))
    else:
        try:
            d = _ask_mouth(Image.open(sprite_path).convert("RGBA"))
        except Exception as e:  # noqa: BLE001
            failures.append(f"mouth of {sprite_path.stem}: {e}")
            print(f"  ! could not find the mouth of {sprite_path.stem} ({e}) - no lip sync for them")
            return None
        cache.write_text(json.dumps(d), encoding="utf-8")
    m = d.get("mouth") if isinstance(d, dict) else None
    if not (isinstance(m, list) and len(m) == 4):
        return None
    y0, x0, y1, x1 = (float(v) / 1000 for v in m)
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1) or x1 - x0 > 0.5:
        return None
    return x0, y0, x1, y1


# ---------- which shape, when ----------

def rhubarb() -> str | None:
    env = os.getenv("RHUBARB", "").strip()
    if env and Path(env).exists():
        return env
    found = shutil.which("rhubarb")
    if found:
        return found
    for p in sorted((ROOT / ".tools").glob("rhubarb*/rhubarb*")):
        if p.is_file() and p.stem == "rhubarb":
            return str(p)
    return None


def _loudness_cues(wav: Path) -> list[tuple[float, float, str]]:
    data = np.abs(audio.read_wav(wav))
    step = audio.SR // 15  # 15 mouth changes a second at most
    n = len(data) // step
    if n == 0:
        return []
    rms = np.sqrt(np.array([np.mean(data[i * step:(i + 1) * step] ** 2) for i in range(n)]))
    peak = np.percentile(rms, 95) or 1.0
    cues = []
    for i, v in enumerate(rms / peak):
        shape = "X" if v < 0.12 else "B" if v < 0.35 else "C" if v < 0.7 else "D"
        cues.append((i * step / audio.SR, (i + 1) * step / audio.SR, shape))
    return cues


def cues(wav: Path) -> list[tuple[float, float, str]]:
    """Timed mouth shapes for one voice clip, cached next to it."""
    cache = wav.with_suffix(".cues.json")
    if cache.exists():
        return [tuple(c) for c in json.loads(cache.read_text(encoding="utf-8"))]
    exe = rhubarb()
    out: list[tuple[float, float, str]] = []
    if exe:
        try:
            raw = wav.with_suffix(".rhubarb.json")  # it prints nothing to stdout with -q, so write a file
            subprocess.run([exe, "-r", "phonetic", "-f", "json", "-q", "-o", str(raw), str(wav)],
                           capture_output=True, timeout=180, check=True)
            out = [(c["start"], c["end"], c["value"]) for c in json.loads(raw.read_text(encoding="utf-8"))["mouthCues"]]
            raw.unlink(missing_ok=True)
        except Exception as e:  # noqa: BLE001
            print(f"  ! rhubarb failed on {wav.name} ({e}); using loudness instead")
    if not out:
        out = _loudness_cues(wav)
    cache.write_text(json.dumps(out), encoding="utf-8")
    return out


def shape_at(cue_list: list[tuple[float, float, str]], t: float) -> str:
    for s, e, v in cue_list:
        if s <= t < e:
            return v
    return "X"


# ---------- drawing ----------

def _skin(sprite: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> tuple[int, int, int]:
    """Typical skin colour around the lips (bright, opaque pixels in a ring around the box)."""
    h, w = sprite.shape[:2]
    mw, mh = x1 - x0, max(y1 - y0, 2)
    ax0, ax1 = max(0, x0 - mw), min(w, x1 + mw)
    ay0, ay1 = max(0, y0 - 2 * mh), min(h, y1 + 3 * mh)
    area = sprite[ay0:ay1, ax0:ax1].reshape(-1, 4)
    inside = np.zeros((ay1 - ay0, ax1 - ax0), bool)
    inside[max(0, y0 - ay0):y1 - ay0, max(0, x0 - ax0):x1 - ax0] = True
    px = area[(area[:, 3] > 220) & ~inside.reshape(-1)][:, :3].astype(int)
    if len(px) < 10:
        return (225, 180, 150)
    lum = px.sum(axis=1)
    px = px[lum >= np.percentile(lum, 50)]
    return tuple(int(v) for v in np.median(px, axis=0))


def skin_colour(sprite: Image.Image, box: tuple[float, float, float, float]) -> tuple[int, int, int]:
    w, h = sprite.size
    return _skin(np.asarray(sprite), int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h))


def mouth_sprites(sprite: Image.Image, box: tuple[float, float, float, float],
                  skin: tuple[int, int, int] | None = None) -> dict[str, Image.Image]:
    """The sprite (at its final on-screen size) with each open mouth shape painted on."""
    w, h = sprite.size
    x0, y0, x1, y1 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
    mw = max(x1 - x0, 6)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    arr = np.asarray(sprite)
    skin = skin or _skin(arr, x0, y0, x1, y1)
    lip = tuple(int(c * 0.55) for c in (skin[0], skin[1] * 0.8, skin[2] * 0.8))
    ss = 4  # draw 4x larger and shrink, for smooth edges
    pad = int(mw * 0.9)
    px0, py0 = int(cx - pad), int(cy - pad * 0.7)
    pw, ph = 2 * pad, int(pad * 1.9)
    out = {}
    size = (pw * ss, ph * ss)
    lx, ly = (cx - px0) * ss, (cy - py0) * ss  # lips centre in the patch
    lip_h = (y1 - y0 + 3) * ss
    line = max(ss, int(ss * mw / 30))
    for shape, (fw, fh) in SHAPES.items():
        # the opening: the jaw drops, so it grows mostly downwards
        ow, oh = mw * fw * 0.8 * ss, max(mw * fh * 0.8, 2.0) * ss
        top, bottom = ly - oh * 0.35, ly + oh * 0.65
        rect = (lx - ow / 2, top, lx + ow / 2, bottom)
        # everything is drawn on a skin-coloured canvas; only the alpha mask decides what shows
        canvas = Image.new("RGB", size, skin)
        inner = Image.new("L", size, 0)
        ImageDraw.Draw(inner).ellipse(rect, fill=255)
        mouth = Image.new("RGB", size, (70, 18, 24))
        md = ImageDraw.Draw(mouth)
        if shape in TONGUE:
            md.ellipse((lx - ow * 0.32, bottom - oh * 0.42, lx + ow * 0.32, bottom + oh * 0.3), fill=(196, 84, 90))
        if shape in TEETH:
            md.rectangle((lx - ow / 2, top, lx + ow / 2, top + oh * TEETH[shape]), fill=(246, 242, 236))
        canvas.paste(mouth, (0, 0), inner)
        ImageDraw.Draw(canvas).ellipse(rect, outline=lip, width=line)
        # mask: a soft skin patch over the drawn lips, plus the opening itself (hard edge)
        mask = Image.new("L", size, 0)
        ImageDraw.Draw(mask).ellipse((lx - mw * 0.58 * ss, ly - lip_h * 0.75, lx + mw * 0.58 * ss, ly + lip_h * 0.9),
                                     fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(ss * 1.4))
        ImageDraw.Draw(mask).ellipse((rect[0] - line, rect[1] - line, rect[2] + line, rect[3] + line), fill=255)
        patch = canvas.convert("RGBA")
        patch.putalpha(mask)
        patch = patch.resize((pw, ph), Image.LANCZOS)
        img = sprite.copy()
        alpha = img.getchannel("A")
        img.alpha_composite(patch, (max(0, px0), max(0, py0)), (max(0, -px0), max(0, -py0)))
        img.putalpha(alpha)  # never paint outside the character
        out[shape] = img
    return out
