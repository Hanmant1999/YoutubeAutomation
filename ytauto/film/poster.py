"""Thumbnails (1280x720) with a short text: on a drawn picture from the film, or else its characters, large. Three designs to choose from."""
import shutil
import subprocess
import tempfile
from pathlib import Path

import skia
from PIL import Image, ImageEnhance

from ytauto.film import sets
from ytauto.film.film import caption_font
from ytauto.film.puppet import CAST, EMO, pose
from ytauto.film.scene import H, SCALE, W, set_layers
from ytauto.media import ffmpeg_exe

LOOKS = [((64, 216, 255), (16, 8, 24)), ((255, 255, 255), (32, 32, 192)), ((80, 240, 255), (40, 16, 120))]     # text, edge (BGR)


def _bgr(c) -> str:
    return "&H00{:02X}{:02X}{:02X}".format(*c)


def draw(out: Path, place: str, time: str, people: list[tuple[str, str]], text: str, look: int = 0) -> Path:
    """people: (kind, emotion), left to right: one or two, shown from the waist up."""
    from ytauto.film.cutout import StillPuppet
    from ytauto.film.puppet import Puppet
    s = skia.Surface(W, H)
    cv = s.getCanvas()
    cv.save()
    cv.translate(W / 2, H / 2)
    cv.scale(1.25, 1.25)
    cv.translate(-960, -600)
    for _, im in set_layers(place, time)[1]:
        if not isinstance(im, str):
            cv.drawImage(im, sets.X0, sets.Y0, skia.SamplingOptions(skia.FilterMode.kLinear), skia.Paint(ImageFilter=skia.ImageFilters.Blur(5, 5)))
    cv.restore()
    spots = [(430, 1), (1490, -1)] if len(people) > 1 else [(1420 if look == 1 else 520, -1 if look == 1 else 1)]
    for (kind, emo), (x, face) in zip(people, spots):
        P = (StillPuppet if CAST[kind].get("picture") else Puppet)(kind, (1, 1, 1))
        z = SCALE * 3.1
        cv.save()
        P.draw(cv, x, 70 + 208 * z * CAST[kind]["size"], z, face, pose("idle", 1.0), emo if emo in EMO else "sad", 0.0, 1.0, None)
        cv.restore()
    img = Image.fromarray(s.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType)).convert("RGB").resize((1280, 720), Image.LANCZOS)
    size = 150 if len(text) <= 14 else 118 if len(text) <= 22 else 92
    place_tag = "{\\an2\\pos(640,690)}" if len(people) > 1 else "{\\an6\\pos(1230,380)}" if look != 1 else "{\\an4\\pos(50,380)}"
    if len(people) == 1:                                  # beside a single face the words stand under each other
        size = {0: 230, 1: 190, 2: 150}.get(max(0, max(map(len, text.split())) - 5), 120) if len(text.split()) < 4 else 130
        text = text.replace(" ", "\\N")
    return _write(out, img, text, size, place_tag, look)


def on_picture(out: Path, picture: Path, text: str, look: int = 0) -> Path:
    """One of the film's drawn pictures, darker at the bottom, where the words stand."""
    img = Image.open(picture).convert("RGB").resize((1280, 720), Image.LANCZOS)
    dark = Image.new("L", (1, 720))
    dark.putdata([max(0, min(170, int((y - 430) * 0.75))) for y in range(720)])
    img.paste((8, 6, 20), (0, 0), dark.resize((1280, 720)))
    return _write(out, img, text, 170 if len(text) <= 12 else 140 if len(text) <= 17 else 112 if len(text) <= 23 else 88, "{\\an2\\pos(640,706)}", look)


def _write(out: Path, img: Image.Image, text: str, size: int, place_tag: str, look: int) -> Path:
    img = ImageEnhance.Color(ImageEnhance.Contrast(img).enhance(1.08)).enhance(1.2)
    font, files = caption_font()
    ink, edge = LOOKS[look % len(LOOKS)]
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        img.save(d / "in.png")
        (d / "fonts").mkdir()
        for f in files:
            shutil.copy2(f, d / "fonts" / f.name)
        (d / "t.ass").write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
WrapStyle: 0
YCbCr Matrix: None
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV
Style: T,{font},{size},{_bgr(ink)},{_bgr(edge)},&H80000000,-1,1,10,4,2,30,30,14
[Events]
Format: Layer, Start, End, Style, Text
Dialogue: 0,0:00:00.00,0:00:09.00,T,{place_tag}{text}
""", encoding="utf-8")
        subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-i", "in.png", "-vf", "subtitles=t.ass:fontsdir=fonts", "-frames:v", "1", "out.png"],
                       cwd=d, check=True)
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.open(d / "out.png").convert("RGB").save(out, quality=94)
    return out
