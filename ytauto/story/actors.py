"""The people of a story Short, without an online picture service.

Two kinds of actor, chosen once per character:
- PuppetActor: a jointed character drawn in code (ytauto/film/puppet.py). Points, cries, sits, walks and talks; always
  available, never changes between shots.
- PictureActor: pictures saved once in assets/characters/<id>/ (see library.py). idle.png is shown by default, talk.png
  while they speak, and happy.png, sad.png, point.png ... when a line has that feeling or action.

Both give the renderer the same thing: frame(...) -> an RGBA picture whose feet stand on the ground line.
"""
import hashlib
import math
import re
from functools import cached_property

import numpy as np
import skia
from PIL import Image, ImageEnhance

from ytauto.film.puppet import CAST, POSES, SHAPES, Puppet, lerp_hand, lerp_pose, pose
from ytauto.story import library, lipsync

# what a character can do in a line ("action" in the screenplay)
ACTIONS = ["point", "offer", "hold", "read", "cry", "shock", "plead", "wave", "think", "comfort", "bless", "cheer",
           "salute", "heart", "sit", "kneel"]
FEEL = {"neutral": "neutral", "happy": "happy", "sad": "sad", "angry": "angry", "shock": "shock", "fear": "fear",
        "tense": "worry", "funny": "happy"}
DEFAULT_ACTION = {"shock": "shock", "angry": "point", "fear": "plead", "tense": "think"}
OPENNESS = {"A": 0.0, "B": 0.25, "C": 0.5, "D": 0.95, "E": 0.65, "F": 0.35, "G": 0.25, "H": 0.5, "X": 0.0}

BY_AGE = {("male", "child"): ["boy"], ("male", "young"): ["young_man", "man"], ("male", "adult"): ["man", "young_man", "clerk"],
          ("male", "old"): ["old_man"], ("female", "child"): ["girl"], ("female", "young"): ["young_woman", "woman"],
          ("female", "adult"): ["woman", "young_woman"], ("female", "old"): ["grandma"]}
BY_JOB = [(r"\bpost(man|al)\b", "postman", "male"), (r"\b(soldier|army|jawan)\b", "soldier", "male"),
          (r"\b(clerk|accountant|manager|teacher|waistcoat|vest)\b", "clerk", "male")]
COLOURS = {"red": (204, 58, 58), "maroon": (134, 40, 54), "orange": (238, 136, 48), "saffron": (244, 150, 46),
           "yellow": (244, 200, 72), "green": (82, 148, 92), "blue": (66, 122, 190), "navy": (46, 62, 112),
           "purple": (124, 78, 158), "pink": (232, 120, 160), "white": (244, 242, 236), "cream": (240, 228, 200),
           "grey": (146, 150, 158), "gray": (146, 150, 158), "black": (58, 54, 62), "brown": (140, 96, 66),
           "khaki": (184, 158, 104), "beige": (222, 204, 170)}
UPPER = r"(?:kurta|shirt|t-shirt|tshirt|top|blouse|frock|dress|sweater|jacket|coat|uniform|kurti|vest)"
LOWER = r"(?:shorts|trousers|pants|jeans|dhoti|pyjamas?|pajamas?|salwar|skirt|saree|sari|lungi)"
PEOPLE = r"\b(boy|girl|man|woman|grand\w+|father|mother|uncle|aunt|lady|person|child|teenager|farmer|worker|son|daughter)\b"
ANIMALS = (r"\b(dog|puppy|cat|kitten|cow|buffalo|goat|horse|donkey|elephant|lion|tiger|monkey|parrot|bird|crow|sparrow|"
           r"snake|rabbit|fox|wolf|bear|deer|mouse|fish|tortoise)\b")


def is_animal(char: dict) -> bool:
    """Judged by the first words of the look ("a brown stray dog"), so "a boy with a dog" stays a boy."""
    start = " ".join(str(char.get("look", "")).lower().split()[:7])
    return bool(re.search(ANIMALS, start)) and not re.search(PEOPLE, start)


def _colour_of(look: str, garment: str):
    """The colour named up to three words before a garment ("faded orange half-sleeve kurta")."""
    for m in re.finditer(rf"((?:[a-z\-]+\s+){{1,4}}){garment}\b", look):
        for w in reversed(re.split(r"[\s\-]+", m.group(1).strip())):
            if w in COLOURS:
                return COLOURS[w]
    return None


def puppet_kind(char: dict, used: dict[str, int]) -> str:
    """Pick the drawn character that fits, dress it in the colours of the look, and register it for this story."""
    look = str(char.get("look", "")).lower()
    wanted = str(char.get("actor") or "")
    base = wanted if wanted in CAST and not CAST[wanted].get("picture") else None
    if base is None and char["age"] != "child":
        base = next((k for rx, k, g in BY_JOB if g == char["gender"] and re.search(rx, look)), None)
    if base is None:
        options = BY_AGE[(char["gender"], char["age"])]
        base = min(options, key=lambda k: used.get(k, 0))
    n = used[base] = used.get(base, 0) + 1
    spec = dict(CAST[base])
    top, leg = _colour_of(look, UPPER), _colour_of(look, LOWER)
    if spec.get("skirt") == "frock" and (top or leg):
        spec["skirtc"] = leg or top
    if top:
        spec["top"] = top
    if leg and spec.get("skirt") != "frock":
        spec["leg"] = leg
    if n > 1 and not top and spec.get("skirt") != "sari":          # a second one of the same kind gets other clothes
        r = np.random.default_rng(int(hashlib.sha1(char["id"].encode()).hexdigest()[:8], 16))
        spec["top"] = list(COLOURS.values())[int(r.integers(0, 10))]
    if spec.get("glasses") and look and not re.search(r"glass|spectacle", look) and base == "old_man":
        spec["glasses"] = False
    kind = f"story_{char['id']}"
    CAST[kind] = spec
    return kind


def action_for(beat, speaking: bool) -> str:
    """The action of the speaker: the screenplay's, else one that fits the feeling. Listeners just react with the face."""
    if not speaking:
        return "idle"
    a = getattr(beat, "action", "")
    return a if a in POSES else DEFAULT_ACTION.get(beat.emotion, "idle")


def _filter(emotion: str, dim: bool) -> tuple:
    """(saturation, brightness) with the same meaning as render._grade."""
    return 0.45 if emotion == "sad" else 0.8 if emotion in ("fear", "tense") else 1.0, 0.62 if dim else 1.0


class PuppetActor:
    WIDE, TALL, BELOW = 230, 250, 14                                # canvas in puppet units (feet at BELOW from the bottom)
    STEP = 1 / 15                                                  # redrawn 15 times a second; frames between reuse it

    def __init__(self, kind: str):
        self.kind, self.graded, self.last = kind, {}, (None, None)
        self.units = 200 * CAST[kind]["size"]                      # standing height

    def place(self, ppu: float):
        """Fix the size on screen: ppu = pixels per puppet unit. Returns (width, height, feet from top, head from feet)."""
        self.ppu = ppu
        size = CAST[self.kind]["size"]
        self.up = self.TALL * size * ppu                           # feet, from the top of the canvas
        self.w, self.h = int(self.WIDE * size * ppu), int(self.up + self.BELOW * ppu)
        self.surface = skia.Surface(self.w, self.h)
        self.tmp = np.zeros((self.h, self.w, 4), np.uint8)
        self.last = (None, None)
        return self.w, self.h, int(self.up), self.units * ppu

    def _puppet(self, sat: float, bri: float) -> Puppet:
        """The character with its colours already faded or dimmed: far quicker than filtering every frame."""
        if (sat, bri) not in self.graded:
            def fade(c):
                g = c[0] * .299 + c[1] * .587 + c[2] * .114
                return tuple(int(g + (v - g) * sat) for v in c)
            kind = f"{self.kind}|{sat}"
            CAST[kind] = {k: fade(v) if isinstance(v, tuple) else v for k, v in CAST[self.kind].items()}
            self.graded[sat, bri] = Puppet(kind, (bri,) * 3)
        return self.graded[sat, bri]

    def frame(self, t: float, since: float, action: str, prev: str, emotion: str, openness: float, face: int,
              dim: bool, walk: float | None = None, talk_edge: float = 0.0) -> Image.Image:
        """walk: distance walked in pixels (entering the scene); talk_edge 0..1: how much the hands join in the talking."""
        key = (int(t / self.STEP + 1e-6), action, prev, emotion, face, dim)
        if key == self.last[0]:
            return self.last[1]
        if walk is not None:
            stride = 2 * 86 * math.sin(math.radians(27)) * self.ppu * CAST[self.kind]["size"]
            p = pose("walk", t, walk / stride * math.pi)
        else:
            k = min(max(since / 0.4, 0), 1)
            p = lerp_pose(pose(prev, t), pose(action, t), k * k * (3 - 2 * k))
            if talk_edge and action in ("idle", "sit"):
                p["a1n"] += talk_edge * (14 + 12 * math.sin(t * 2.6))
                p["a2n"] += talk_edge * (34 + 20 * math.sin(t * 3.4 + 1))
                p["hn"] = lerp_hand(p["hn"], SHAPES["soft"], talk_edge)
        emo = "cry" if action in ("cry", "kneel") and emotion == "sad" else FEEL.get(emotion, "neutral")
        cv = self.surface.getCanvas()
        cv.clear(skia.ColorTRANSPARENT)
        sat, bri = _filter(emotion, dim)
        self._puppet(sat, bri).draw(cv, self.w / 2, self.up, self.ppu, face, p, emo, openness, t,
                                    "letter" if action == "read" else None, nod=3.2 * openness * math.sin(t * 5))
        self.surface.readPixels(skia.ImageInfo.Make(self.w, self.h, skia.kRGBA_8888_ColorType, skia.kUnpremul_AlphaType),
                                self.tmp, self.w * 4, 0, 0)
        self.last = (key, Image.fromarray(self.tmp, "RGBA").copy())
        return self.last[1]


class PictureActor:
    """Pictures of one character, swapped by action, feeling and speech. Every picture is scaled to the same height."""

    def __init__(self, char_id: str):
        self.id, self.info = char_id, library.info(char_id)
        self.files = library.pictures(char_id)
        self.units = 200 * {"child": 0.68, "old": 0.95}.get(self.info.get("age"), 1.0) * float(self.info.get("size", 1))

    def place(self, ppu: float):
        self.ppu, target = ppu, self.units * ppu
        ref = Image.open(self.files["idle"])
        scale = target / ref.height
        self.imgs = {}
        for name, path in self.files.items():
            im = Image.open(path).convert("RGBA")
            k = scale * ref.height / im.height
            if name in ("sit", "kneel") and not self.info.get("same_canvas"):
                k *= 0.75
            self.imgs[name] = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
        self.w, self.h = max(i.width for i in self.imgs.values()) + 8, max(i.height for i in self.imgs.values()) + 24
        self.cache: dict[tuple, Image.Image] = {}
        return self.w, self.h, self.h, target

    @cached_property
    def mouths(self) -> dict[tuple, Image.Image]:
        """(picture, shape) -> that picture with an open mouth painted on. info.yaml says where the lips are: `mouths` for
        several pictures, or `mouth` for idle.png only (used when there is no talk.png)."""
        boxes = self.info.get("mouths") or {}
        if not boxes and library.mouth(self.id) and "talk" not in self.imgs:
            boxes = {"idle": library.mouth(self.id)}
        # one skin colour for all pictures: in some poses the clothes are too near the lips to measure it
        skin = lipsync.skin_colour(self.imgs["idle"], tuple(boxes["idle"])) if "idle" in boxes else None
        return {(name, shape): im for name, box in boxes.items() if name in self.imgs
                for shape, im in lipsync.mouth_sprites(self.imgs[name], tuple(box), skin).items()}

    def frame(self, t: float, since: float, action: str, prev: str, emotion: str, openness: float, face: int,
              dim: bool, walk: float | None = None, talk_edge: float = 0.0) -> Image.Image:
        steps = sum(f"walk{i}" in self.imgs for i in range(8)) if walk is not None else 0
        wanted = (f"walk{int(walk / (0.12 * self.h)) % steps}" if steps else "walk" if walk is not None else "",
                  "" if action == "idle" else action,
                  # whoever only listens keeps a calm pose, but does not smile at bad news
                  emotion if not dim else "sad" if emotion in ("sad", "fear", "shock", "angry", "tense") else "")
        look = next((n for n in wanted if n in self.imgs), "idle")
        painted = any(n == look for n, _ in self.mouths)
        if look == "idle" and talk_edge > 0 and painted and "talk" in self.imgs and int(t / 0.9) % 2:
            look = "talk"                                           # the hand joins in now and then; the lips are painted
            painted = any(n == "talk" for n, _ in self.mouths)
        shape = ""
        if openness > 0.3 and not painted:
            if f"{look}_talk" in self.imgs:
                look = f"{look}_talk"
            elif look == "idle" and "talk" in self.imgs:
                look = "talk"
        if painted and openness > 0.1:
            shape = "D" if openness > 0.8 else "C" if openness > 0.4 else "B"
        sat, bri = _filter(emotion, dim)
        flip = face * (-1 if self.info.get("faces") == "left" else 1) < 0
        key = (look, shape, sat, bri, flip)
        if key not in self.cache:
            im = self.mouths[look, shape] if shape else self.imgs[look]
            rgb, a = im.convert("RGB"), im.getchannel("A")
            rgb = ImageEnhance.Brightness(ImageEnhance.Color(rgb).enhance(sat)).enhance(bri)
            rgb.putalpha(a)
            out = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
            out.paste(rgb, ((self.w - im.width) // 2, self.h - im.height))
            self.cache[key] = out.transpose(Image.FLIP_LEFT_RIGHT) if flip else out
        out = self.cache[key]
        if (walk is not None and not steps) or (talk_edge and walk is None):                           # a small hop, since a picture cannot move its legs
            hop = int(abs(math.sin(walk / 60 if walk is not None else t * 7.5)) * (12 if walk is not None else 5))
            moved = Image.new("RGBA", out.size, (0, 0, 0, 0))
            moved.paste(out, (0, -hop))
            return moved
        return out


def cast_story(sp: dict) -> tuple[dict, list[str]]:
    """character id -> actor, plus the characters nobody can play offline (animals without a saved picture)."""
    for i in library.ids():
        used_by = [c["id"] for c in sp["characters"] if c.get("actor") == i]
        for c in sp["characters"]:                                  # one saved character cannot play two roles
            if c["id"] in used_by[1:]:
                c["actor"] = ""
    actors, missing, used = {}, [], {}
    taken: set[str] = set()
    for c in sp["characters"]:
        saved = library.find(c, taken)
        if saved:
            taken.add(saved)
            actors[c["id"]] = PictureActor(saved)
        elif is_animal(c):
            missing.append(c["id"])
        else:
            actors[c["id"]] = PuppetActor(puppet_kind(c, used))
    return actors, missing
