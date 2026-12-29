"""Backgrounds drawn in code (ytauto/film/sets.py), for when the online picture service is busy or not wanted."""
import re

import skia
from PIL import Image

from ytauto.film import sets

# first match wins: (words in the location's name or look, set, centre of the vertical picture in the set)
RULES = [
    (r"\bpost office\b", "post_office", 1000),
    (r"\bwell\b", "village_well", 1004),
    (r"\b(river|riverbank|lake|pond|sea|beach|boat|ghat)\b", "river", 1080),
    (r"forest|jungle|woods|grove", "forest", 960),
    (r"\b(office|shop|store|counter|bank|school|classroom|library|station|court|police|hospital)\b", "office", 1000),
    (r"\bsnow|glacier|himalaya", "snowfield", 960),
    (r"inside|interior|room|kitchen|bedroom|\bhall\b|temple", "INDOOR", 0),
    (r"courtyard|porch|veranda|doorstep|outside .*(house|home|hut)|front of .*(house|home|hut)|house|home|hut", "porch", 1240),
    (r"\b(hills?|mountains?|valley)\b", "hill_path", 960),
    (r"city|street|market|bazaar|road|building|traffic|town|apartment", "city_street", 960),
    (r"village|farm|field", "village_well", 1330),
]
TIMES = [(r"storm|rain|thunder", "storm"), (r"night|midnight|moon|dark", "night"), (r"dusk|sunset|evening|twilight", "sunset"),
         (r"dawn|morning|sunrise", "morning")]
TOP, TALL = -160, 1250                                             # strip of the set that is shown: feet at 85% = y 902


def choose(loc: dict) -> tuple[str, str, int]:
    text = f"{loc.get('name', '')} {loc.get('look', '')}".lower()
    # the place itself comes before what is around it: "a stone well in a village", so names are checked first
    name = str(loc.get("name", "")).lower()
    hit = next((r for s in (name, text) for r in RULES if re.search(r[0], s)), (None, "hill_path", 960))
    time = next((v for rx, v in TIMES if re.search(rx, text)), "day")
    place, x = hit[1], hit[2]
    if place == "INDOOR":
        place, x = ("kaka_room", 960) if re.search(r"study|desk|bachelor|hostel|office", text) else ("home", 1130)
    if place == "snowfield":
        time = "snow"
    return place, time, x


def draw(loc: dict, w: int = 1146, h: int = 2036) -> Image.Image:
    place, time, x = choose(loc)
    old, sets.RES = sets.RES, h / TALL
    try:
        layers = sets.SETS[place](time)
    finally:
        res, sets.RES = sets.RES, old
    surf = skia.Surface(w, h)
    cv = surf.getCanvas()
    left = (x - sets.X0) * res - w / 2
    for depth, im in layers:
        if isinstance(im, str) or depth > 1:                        # markers and the grass in front of the actors
            continue
        cv.drawImage(im, -left, -(TOP - sets.Y0) * res)
    if place in sets.LAMPS and time in ("night", "storm"):
        lx, ly = sets.LAMPS[place]
        sets.glow(cv, (lx - sets.X0) * res - left, (ly - TOP) * res, 420 * res, (255, 190, 96), 110)
    return Image.fromarray(surf.toarray(colorType=skia.kRGBA_8888_ColorType)).convert("RGB")
