"""Character pictures that are downloaded once and then used by every story, offline.

assets/characters/<id>/
  idle.png          the cut-out shown by default (required)
  talk.png          mouth open: swapped with idle.png while they speak
  happy.png sad.png angry.png shock.png fear.png point.png cry.png walk.png sit.png ...   used when a line has that
                    feeling or action; <pose>_talk.png is its speaking version. Missing ones fall back to idle.png.
  info.yaml         name, gender, age, keywords, faces (left|right), mouth, and where each picture came from

Add one:  uv run ytauto character add moti --gender male --age adult --keywords "dog,puppy" --prompt "a brown street dog"
          (or --url https://... or --file picture.png; add --pose talk, --pose sad ... for more pictures of the same one)
Commit the folder to git, so GitHub Actions has the pictures too.
"""
import io
import re
from pathlib import Path

import requests
import yaml
from PIL import Image

from ytauto.config import ROOT

DIR = ROOT / "assets" / "characters"
POSES = ["idle", "talk", "walk", "happy", "sad", "angry", "shock", "fear", "tense", "funny", "point", "offer", "hold", "read",
         "cry", "plead", "wave", "think", "comfort", "bless", "cheer", "salute", "heart", "sit", "kneel"]
MAX_BYTES, MAX_SIDE = 20_000_000, 1400


def ids() -> list[str]:
    return sorted(p.parent.name for p in DIR.glob("*/idle.png"))


def info(char_id: str) -> dict:
    p = DIR / char_id / "info.yaml"
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}


def pictures(char_id: str) -> dict[str, Path]:
    return {p.stem: p for p in sorted((DIR / char_id).glob("*.png"))}


def mouth(char_id: str):
    m = info(char_id).get("mouth")
    return tuple(m) if m else None


def find(char: dict, taken: set[str]) -> str | None:
    """The saved character for this role: named by the screenplay ("actor"), else one whose keyword is in the look."""
    known = ids()
    if char.get("actor") in known:
        return char["actor"]
    look = str(char.get("look", "")).lower()
    for i in known:
        d = info(i)
        words = [str(k).lower() for k in d.get("keywords") or []]
        if i not in taken and d.get("gender") in (None, char["gender"]) and d.get("age") in (None, char["age"]) \
                and any(re.search(rf"\b{re.escape(w)}\b", look) for w in words):
            return i
    return None


def _download(url: str) -> Image.Image:
    if not url.lower().startswith(("http://", "https://")):
        raise SystemExit("--url must start with http:// or https://")
    with requests.get(url, timeout=60, stream=True, headers={"User-Agent": "Mozilla/5.0 (compatible; ytauto)"}) as r:
        r.raise_for_status()
        data = b""
        for chunk in r.iter_content(65536):
            data += chunk
            if len(data) > MAX_BYTES:
                raise SystemExit("That picture is larger than 20 MB")
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
        return im
    except Exception as e:  # noqa: BLE001
        raise SystemExit(f"That link is not a picture ({e}). Right-click the picture and copy the image address.") from e


def add(char_id: str, pose: str = "idle", prompt: str | None = None, url: str | None = None, file: str | None = None,
        name: str | None = None, gender: str | None = None, age: str | None = None, keywords: str | None = None,
        faces: str | None = None, style: str = "2D cartoon", licence: str | None = None) -> Path:
    from ytauto.story import images, lipsync
    if not re.fullmatch(r"[a-z0-9_]+", char_id):
        raise SystemExit("The id may only have small letters, digits and _ (e.g. raju_farmer)")
    if pose.removesuffix("_talk") not in POSES:
        raise SystemExit(f"--pose must be one of: {', '.join(POSES)} (or <pose>_talk)")
    if pose != "idle" and char_id not in ids():
        raise SystemExit("Add the idle picture first (without --pose)")
    if prompt:
        img, source, ai = images.character_picture(prompt, style, seed_key=char_id), f"AI: {prompt}", True
    else:
        img, source, ai = _download(url) if url else Image.open(file), url or f"file: {Path(file).name}", False
    rgba = img.convert("RGBA")
    if rgba.getchannel("A").getextrema()[0] < 20:                   # already has a transparent background
        rgba = rgba.crop(rgba.getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox())
    else:
        rgba = images.cut_out(rgba.convert("RGB"), watermark=ai)
    rgba.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    folder = DIR / char_id
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{pose}.png"
    rgba.save(out, optimize=True)

    d = info(char_id)
    for k, v in (("name", name), ("gender", gender), ("age", age), ("faces", faces)):
        if v:
            d[k] = v
    if keywords:
        d["keywords"] = [k.strip() for k in keywords.split(",") if k.strip()]
    d.setdefault("source", {})[pose] = source + (f" (licence: {licence})" if licence else "")
    if pose == "idle":                                              # one question to Gemini, never asked again
        d["mouth"] = None
        box = lipsync.locate_mouth(out)
        if box:
            d["mouth"] = [round(v, 4) for v in box]
        else:
            print("The mouth was not found, so the lips will not move: add a picture with an open mouth (--pose talk).")
    (folder / "info.yaml").write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"Saved {out} ({rgba.width}x{rgba.height}). Look at it, then commit assets/characters/{char_id}.")
    if url and not licence:
        print("Only use pictures you may use commercially (your own, CC0, bought). Note it with --licence.")
    return out


def listing() -> str:
    rows = [f"  {i}: {info(i).get('gender', '?')}, {info(i).get('age', '?')}, pictures: {', '.join(pictures(i))}" for i in ids()]
    return "\n".join(rows) or "  (none yet: every person is drawn by the offline engine)"
