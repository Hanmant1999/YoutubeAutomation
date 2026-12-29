"""Online illustrations (optional) for backgrounds, library characters and the "ai" pictures mode.

Characters normally come from the offline engine or the saved library (actors.py, library.py). In "ai" mode every
character is drawn ONCE (fixed prompt + fixed seed), its background is cut away, and that cut-out is reused everywhere.
Backgrounds: tried online once each; when the service is busy the rest of the run uses the offline places.

Provider: Pollinations. With a free POLLINATIONS_TOKEN (https://enter.pollinations.ai) the
authenticated endpoint is used (no watermark, higher limits); without one the anonymous legacy
endpoint is used (about 1 image per 15 s, small watermark in the bottom-right that is cropped
or masked away). If generation fails completely a plain placeholder is drawn so the run still
finishes, and the failure is reported.
"""
import hashlib
import io
import os
import time
import urllib.parse
from pathlib import Path

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter

from ytauto.story import places
from ytauto.story.screenplay import STYLES

LEGACY = "https://image.pollinations.ai/prompt/"
AUTH = "https://gen.pollinations.ai/image/"
NEGATIVE = "text, letters, watermark, logo, signature, frame, border, multiple people, collage"

_last_call = 0.0
failures: list[str] = []
_online = True  # set to False after the first background that fails: no point waiting for every one


def _seed(*parts: str) -> int:
    return int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:8], 16) % 2_000_000_000


def _fetch(prompt: str, width: int, height: int, seed: int, tries: int = 5) -> Image.Image:
    global _last_call
    token = os.getenv("POLLINATIONS_TOKEN", "").strip()
    q = urllib.parse.quote(prompt[:1500], safe="")
    params = {"width": width, "height": height, "seed": seed, "nologo": "true", "enhance": "false",
              "negative_prompt": NEGATIVE}
    errors = []
    for attempt in range(tries):
        # anonymous limit is ~1 request / 15 s per IP
        gap = (3 if token else 16) - (time.time() - _last_call)
        if gap > 0:
            time.sleep(gap)
        _last_call = time.time()
        try:
            if token:
                r = requests.get(AUTH + q, params=params, timeout=180,
                                 headers={"Authorization": f"Bearer {token}"})
            else:
                r = requests.get(LEGACY + q, params={**params, "model": "flux"}, timeout=180)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
                return Image.open(io.BytesIO(r.content)).convert("RGB")
            errors.append(f"HTTP {r.status_code}")
            if r.status_code in (401, 402, 403):  # wants a (paid) key: waiting will not help
                break
        except requests.RequestException as e:
            errors.append(type(e).__name__)
        if attempt + 1 < tries:
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"image generation failed: {', '.join(errors)}")


# ---------- background removal for character cut-outs ----------

def _border_connected(candidate: np.ndarray) -> np.ndarray:
    """Pixels of `candidate` connected to the image border (morphological reconstruction)."""
    seed = np.zeros_like(candidate)
    seed[0, :], seed[-1, :], seed[:, 0], seed[:, -1] = candidate[0, :], candidate[-1, :], candidate[:, 0], candidate[:, -1]
    prev = -1
    while True:
        grown = seed.copy()
        grown[1:, :] |= seed[:-1, :]
        grown[:-1, :] |= seed[1:, :]
        grown[:, 1:] |= seed[:, :-1]
        grown[:, :-1] |= seed[:, 1:]
        # a few steps per check keeps the Python loop short
        for _ in range(7):
            g2 = grown.copy()
            g2[1:, :] |= grown[:-1, :]
            g2[:-1, :] |= grown[1:, :]
            g2[:, 1:] |= grown[:, :-1]
            g2[:, :-1] |= grown[:, 1:]
            grown = g2
        seed = grown & candidate
        n = int(seed.sum())
        if n == prev:
            return seed
        prev = n


_rembg_session = None


def _erase_watermark(img: Image.Image) -> Image.Image:
    """Paint the anonymous-tier watermark corner with the surrounding background colour."""
    a = np.asarray(img).copy()
    h, w, _ = a.shape
    y0, x0 = int(h * 0.95), int(w * 0.6)
    ref = np.median(a[int(h * 0.90):y0, x0:].reshape(-1, 3), axis=0)
    a[y0:, x0:] = ref.astype(np.uint8)
    return Image.fromarray(a)


def _alpha_rembg(img: Image.Image) -> Image.Image | None:
    global _rembg_session
    try:
        from rembg import new_session, remove
    except ImportError:
        return None
    if _rembg_session is None:
        _rembg_session = new_session("isnet-general-use")
    return remove(img, session=_rembg_session, post_process_mask=True).getchannel("A")


def _alpha_simple(img: Image.Image) -> Image.Image:
    small = img.copy()
    small.thumbnail((512, 512))
    a = np.asarray(small).astype(np.int16)
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    bg = np.median(border, axis=0)
    dist = np.abs(a - bg).sum(axis=2)
    spread = np.abs(border - bg).sum(axis=1)
    tol = float(np.clip(np.percentile(spread, 90) * 1.3 + 15, 25, 70))
    alpha = np.where(_border_connected(dist < tol), 0, 255).astype(np.uint8)
    mask = Image.fromarray(alpha).resize(img.size, Image.BILINEAR)
    return mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.2))


def cut_out(img: Image.Image, watermark: bool = True) -> Image.Image:
    """Remove the plain background; return a tight RGBA cut-out of the character."""
    if watermark:
        img = _erase_watermark(img)
    mask = _alpha_rembg(img) or _alpha_simple(img)
    out = img.convert("RGBA")
    out.putalpha(mask)
    box = mask.point(lambda v: 255 if v > 40 else 0).getbbox()
    if not box or (box[2] - box[0]) * (box[3] - box[1]) < 0.05 * img.width * img.height:
        raise RuntimeError("cut-out failed (no clear character found)")
    return out.crop(box)


def _placeholder_character(name: str, female: bool) -> Image.Image:
    w, h = 420, 900
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    color = (214, 96, 140) if female else (70, 120, 200)
    d.ellipse((130, 20, 290, 180), fill=(236, 196, 160))
    d.rounded_rectangle((90, 190, 330, 640), radius=60, fill=color)
    d.rounded_rectangle((120, 600, 200, 890), radius=30, fill=(60, 60, 70))
    d.rounded_rectangle((220, 600, 300, 890), radius=30, fill=(60, 60, 70))
    return im


def character_picture(description: str, style: str, seed_key: str) -> Image.Image:
    """One picture for the character library (not cut out yet)."""
    prompt = (f"{STYLES[style]}. Character design, single character: {description}. Full body from head to feet, small in "
              "frame with empty space above the head and below the feet, facing the viewer, isolated on a plain solid flat "
              "light grey background, no shadow, no scenery, no text")
    return _fetch(prompt, 768, 1152, _seed(seed_key))


def character_image(out: Path, story_key: str, char: dict, style: str) -> Path:
    if out.exists():
        return out
    age = {"child": "child", "young": "young", "adult": "adult", "old": "elderly"}[char["age"]]
    prompt = (f"{STYLES[style]}. Character design, single {age} {char['gender']} character: {char['look']}. "
              "Full body from head to feet, small in frame with empty space above the head and below the "
              "feet, standing, facing the viewer, neutral friendly expression, isolated on a plain solid flat light grey background, "
              "no shadow, no scenery, no text")
    try:
        img = cut_out(_fetch(prompt, 768, 1152, _seed(story_key, char["id"], char["look"])))
    except Exception as e:  # noqa: BLE001
        failures.append(f"character {char['name']}: {e}")
        print(f"  ! {failures[-1]} - using a placeholder")
        img = _placeholder_character(char["name"], char["gender"] == "female")
    img.save(out)
    return out


def background_image(out: Path, story_key: str, loc: dict, style: str, online: bool = True) -> Path:
    global _online
    if out.exists():
        return out
    if not (online and _online):
        places.draw(loc).save(out, quality=93)
        return out
    prompt = (f"{STYLES[style]}. Background art, vertical 9:16 establishing shot of {loc['look']}. "
              "Empty scene with no people or animals, open ground in the lower half, depth, "
              "atmospheric, no text")
    try:
        img = _fetch(prompt, 720, 1360, _seed(story_key, loc["id"], loc["look"]), tries=2)
        img = img.crop((0, 0, img.width, img.height - 80))  # crop off the watermark strip
    except Exception as e:  # noqa: BLE001
        _online = False
        print(f"  ! background {loc['name']}: {e} - drawing this and the other backgrounds offline")
        img = places.draw(loc)
    img.save(out, quality=92)
    return out
