"""Render a newsroom script into a lively vertical Short (1080x1920, 30 fps).

Pictures are drawn with PIL (charts, bars, cards, illustrations); all words are drawn by libass
(it shapes Devanagari correctly). Every beat changes the visual; motion never stops:
animated chart lines, bars growing, number pops, kinetic text, punch-in / shake / colour flashes,
progress bar, whooshes and pops, a music bed ducked under the voice, word-by-word captions with
rise/fall words coloured green/red.
"""
import hashlib
import math
from collections import Counter
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from ytauto.assets.voice import VoiceDown, Word, speaker, synthesize, whole
from ytauto.config import DATA_DIR, load_niche
from ytauto.media import ffmpeg_exe
from ytauto.newsroom.facts import PERIOD_DAYS, series_for
from ytauto.runtime import caption_font
from ytauto.story import audio

W, H, FPS = 1080, 1920, 30
VOICE = "hi-IN-MadhurNeural"
_daily = (load_niche().get("daily") or {})
BASE_RATE = int(_daily.get("voice_rate_percent", 25))          # +25% = 1.25x: more knowledge per Short
MAX_RATE = max(int(_daily.get("max_voice_rate_percent", 40)), BASE_RATE)   # never re-voiced faster than this
GAP = 0.12
MAX_SECONDS = float(_daily.get("max_seconds", 58))
CARD = (60, 330, 1020, 1130)  # visual area
NAVY, NAVY2 = (9, 14, 28), (17, 27, 50)
TEAL, AMBER, GREEN, RED, WHITE = (32, 201, 151), (250, 204, 21), (34, 197, 94), (239, 68, 68), (240, 244, 250)
UP_WORDS = ("तेज", "उछ", "बढ़", "चढ़", "मुनाफ", "रिकॉर्ड", "rally", "profit", "high", "gain", "jump", "hike")
DOWN_WORDS = ("गिर", "गिराव", "टूट", "लुढ़", "घाट", "नुकसान", "crash", "loss", "fall", "low", "slump", "कमज़ोर")
# Colour schemes: the whole video (background, accents, first-frame text) changes with the scheme, so two
# Shorts in a row never look the same. bg = gradient top/bottom, glow = two soft light spots,
# box = the first-frame text box, ink = text on that box.
SCHEMES = {
    "navy_gold": {"bg": ((9, 14, 28), (17, 27, 50)), "glow": (TEAL, AMBER), "box": AMBER, "ink": (16, 16, 16)},
    "red_alert": {"bg": ((38, 6, 10), (88, 14, 22)), "glow": ((255, 90, 60), (255, 170, 40)), "box": RED,
                  "ink": WHITE},
    "emerald": {"bg": ((3, 28, 22), (6, 58, 44)), "glow": (GREEN, (190, 242, 100)), "box": (190, 242, 100),
                "ink": (8, 30, 20)},
    "purple_pop": {"bg": ((24, 10, 44), (58, 20, 92)), "glow": ((236, 72, 153), (34, 211, 238)),
                   "box": (34, 211, 238), "ink": (12, 10, 30)},
}
# First-frame layouts. Each needs something: a photo/logo, a number, or nothing.
THUMB_STYLES = ["big_text", "number_punch", "question_mark", "photo_face"]
ILLUSTRATION_STYLE = ("flat vector editorial illustration, dark navy background, teal and amber accents, "
                      "minimal clean shapes, soft gradients, no text, no letters, no logos, no real people")


@dataclass
class Beat:
    say: str
    visual: dict
    fx: str = "none"
    wav: Path | None = None
    dur: float = 0.0
    words: list[Word] = field(default_factory=list)
    start: float = 0.0
    end: float = 0.0


# ---------- helpers ----------

def _ease(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def _t(t: float) -> str:
    cs = max(0, int(round(t * 100)))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _clean(s) -> str:
    return str(s).replace("{", "").replace("}", "").replace("\n", " ").replace("\\", "")


def _ass_color(rgb) -> str:
    r, g, b = rgb
    return f"&H00{b:02X}{g:02X}{r:02X}&"


def _background(scheme: dict | None = None) -> Image.Image:
    scheme = scheme or SCHEMES["navy_gold"]
    top, bottom = scheme["bg"]
    g1, g2 = scheme["glow"]
    yy = np.linspace(0, 1, int(H * 1.1))[:, None]
    grad = (np.array(top) * (1 - yy[..., None]) + np.array(bottom) * yy[..., None]).astype(np.uint8)
    img = Image.fromarray(np.broadcast_to(grad, (int(H * 1.1), int(W * 1.1), 3)).copy())
    d = ImageDraw.Draw(img, "RGBA")
    for x in range(0, img.width, 90):
        d.line([(x, 0), (x, img.height)], fill=(255, 255, 255, 10), width=1)
    for y in range(0, img.height, 90):
        d.line([(0, y), (img.width, y)], fill=(255, 255, 255, 10), width=1)
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    g.ellipse((-200, 200, 700, 1100), fill=(*g1, 55))
    g.ellipse((500, 1200, 1400, 2100), fill=(*g2, 35))
    glow = glow.filter(ImageFilter.GaussianBlur(160))
    img.paste(glow, (0, 0), glow)
    return img


def _card(draw: ImageDraw.ImageDraw, box=CARD, fill=(255, 255, 255, 14), outline=(255, 255, 255, 40)) -> None:
    draw.rounded_rectangle(box, radius=36, fill=fill, outline=outline, width=2)


# ---------- visuals: each returns draw(frame_img, t_in_beat) and ASS events ----------

class Visual:
    animated_until = 1.4  # seconds after which the drawing no longer changes (cached)
    fx_ok = True          # camera punch/shake allowed (no text pinned to drawn shapes)

    def __init__(self, spec: dict, beat: Beat):
        self.spec, self.beat = spec, beat

    def draw(self, img: Image.Image, t: float) -> None:  # noqa: B027
        pass

    def ass(self, start: float, end: float) -> list[str]:
        return []


class TextVisual(Visual):
    animated_until = 0.0

    def draw(self, img, t):
        d = ImageDraw.Draw(img, "RGBA")
        cx, cy = W // 2, (CARD[1] + CARD[3]) // 2
        r = 330
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(*AMBER, 60), width=6)

    def ass(self, start, end):
        txt = _clean(self.spec.get("text") or self.beat.say)[:60]
        return [f"Dialogue: 3,{_t(start)},{_t(end)},Big,,0,0,0,,{{\\pos(540,{(CARD[1] + CARD[3]) // 2})"
                f"\\fscx40\\fscy40\\t(0,220,\\fscx108\\fscy108)\\t(220,320,\\fscx100\\fscy100)}}{txt}"]


class NumberVisual(Visual):
    animated_until = 0.0

    def tone_color(self):
        return {"up": GREEN, "down": RED}.get(self.spec.get("tone"), AMBER)

    def draw(self, img, t):
        d = ImageDraw.Draw(img, "RGBA")
        _card(d)
        c = self.tone_color()
        d.rounded_rectangle((CARD[0] + 160, 790, CARD[2] - 160, 804), radius=7, fill=(*c, 220))

    def ass(self, start, end):
        col = _ass_color(self.tone_color())
        arrow = {"up": "▲ ", "down": "▼ "}.get(self.spec.get("tone"), "")
        val = _clean(self.spec.get("value", ""))[:24]
        label = _clean(self.spec.get("label", ""))[:40]
        return [f"Dialogue: 3,{_t(start)},{_t(end)},Num,,0,0,0,,{{\\pos(540,670)\\1c{col}"
                f"\\fscx30\\fscy30\\t(0,200,\\fscx115\\fscy115)\\t(200,300,\\fscx100\\fscy100)}}{arrow}{val}",
                f"Dialogue: 3,{_t(start + 0.15)},{_t(end)},Label,,0,0,0,,{{\\pos(540,880)\\fad(150,0)}}{label}"]


class HeadlineVisual(Visual):
    animated_until = 0.5

    def __init__(self, spec, beat, headline: dict | None):
        super().__init__(spec, beat)
        self.h = headline or {"title": beat.say, "source": "News"}

    def draw(self, img, t):
        d = ImageDraw.Draw(img, "RGBA")
        k = _ease(t / 0.4)
        y = int(60 * (1 - k))
        _card(d, (CARD[0], CARD[1] + 120 + y, CARD[2], CARD[3] - 120 + y), fill=(255, 255, 255, 235),
              outline=(255, 255, 255, 255))
        d.rectangle((CARD[0] + 40, CARD[1] + 170 + y, CARD[0] + 52, CARD[1] + 240 + y), fill=(*RED, 255))

    def ass(self, start, end):
        src = _clean(self.h.get("source", "News"))[:30].upper()
        title = _clean(self.h["title"])[:150]
        return [f"Dialogue: 3,{_t(start + 0.1)},{_t(end)},Src,,0,0,0,,{{\\an7\\pos(130,{CARD[1] + 168})\\fad(150,0)}}"
                f"BREAKING  |  {src}",
                f"Dialogue: 3,{_t(start + 0.15)},{_t(end)},Head,,0,0,0,,{{\\an7\\pos(120,{CARD[1] + 270})\\fad(150,0)}}"
                f"{title}"]


class ChartVisual(Visual):
    fx_ok = False
    animated_until = 1.4

    def __init__(self, spec, beat):
        super().__init__(spec, beat)
        key = str(spec.get("key", "NIFTY")).upper()
        self.name, s, self.unit = series_for(key)
        n = PERIOD_DAYS.get(spec.get("period", "1mo"), 23)
        s = s.iloc[-(n + 1):]
        self.vals = s.to_numpy(dtype=float)
        self.first_date, self.last_date = s.index[0].date(), s.index[-1].date()
        self.change = (self.vals[-1] / self.vals[0] - 1) * 100
        self.day = (self.vals[-1] / self.vals[-2] - 1) * 100 if len(self.vals) > 1 else 0.0
        self.color = GREEN if self.change >= 0 else RED
        self.box = (CARD[0] + 40, CARD[1] + 260, CARD[2] - 40, CARD[3] - 70)
        lo, hi = self.vals.min(), self.vals.max()
        pad = (hi - lo) * 0.08 or 1
        x0, y0, x1, y1 = self.box
        xs = np.linspace(x0, x1, len(self.vals))
        ys = y1 - (self.vals - (lo - pad)) / ((hi + pad) - (lo - pad)) * (y1 - y0)
        self.pts = list(zip(xs.tolist(), ys.tolist()))

    def draw(self, img, t):
        d = ImageDraw.Draw(img, "RGBA")
        _card(d)
        k = _ease(t / 1.2)
        n = max(2, int(len(self.pts) * k))
        pts = self.pts[:n]
        x0, y0, x1, y1 = self.box
        for i in range(1, 4):
            yy = y0 + (y1 - y0) * i / 4
            d.line([(x0, yy), (x1, yy)], fill=(255, 255, 255, 18), width=2)
        d.polygon(pts + [(pts[-1][0], y1), (pts[0][0], y1)], fill=(*self.color, 45))
        d.line(pts, fill=(*self.color, 255), width=8, joint="curve")
        px, py = pts[-1]
        r = 14 + 6 * abs(math.sin(t * 5))
        d.ellipse((px - r, py - r, px + r, py + r), fill=(*self.color, 255))

    def ass(self, start, end):
        col = _ass_color(self.color)
        last = self.vals[-1]
        price = f"{self.unit}{last:,.2f}" if last < 1000 else f"{self.unit}{last:,.0f}"
        period = {"1mo": "1 Month", "3mo": "3 Months", "6mo": "6 Months", "1y": "1 Year"}.get(
            self.spec.get("period", "1mo"), "1 Month")
        sign = "+" if self.change >= 0 else ""
        dsign = "+" if self.day >= 0 else ""
        dcol = _ass_color(GREEN if self.day >= 0 else RED)
        return [
            f"Dialogue: 3,{_t(start)},{_t(end)},ChartName,,0,0,0,,{{\\an7\\pos(110,{CARD[1] + 40})}}{_clean(self.name)}",
            f"Dialogue: 3,{_t(start + 0.2)},{_t(end)},ChartPrice,,0,0,0,,{{\\an7\\pos(110,{CARD[1] + 120})\\fad(150,0)}}"
            f"{price}  {{\\1c{dcol}\\fs52}}{dsign}{self.day:.2f}% today",
            f"Dialogue: 3,{_t(start + 1.2)},{_t(end)},Label,,0,0,0,,{{\\an9\\pos(985,{CARD[3] - 24})\\1c{col}\\fad(200,0)}}"
            f"{period}: {sign}{self.change:.1f}%",
        ]


class BarsVisual(Visual):
    fx_ok = False

    def __init__(self, spec, beat, items: list[tuple[str, float]], unit: str = "%"):
        super().__init__(spec, beat)
        self.items = items[:5]
        self.unit = unit
        n = len(self.items)
        self.rows = [CARD[1] + 120 + i * ((CARD[3] - CARD[1] - 180) / max(n, 1)) for i in range(n)]
        self.row_h = min(110, (CARD[3] - CARD[1] - 180) / max(n, 1) - 30)
        self.maxv = max(abs(v) for _, v in self.items) or 1

    def draw(self, img, t):
        d = ImageDraw.Draw(img, "RGBA")
        _card(d)
        mid = 560
        half = 400
        for i, ((_, v), y) in enumerate(zip(self.items, self.rows)):
            k = _ease((t - i * 0.12) / 0.7)
            w = half * abs(v) / self.maxv * k
            c = GREEN if v >= 0 else RED
            y0 = y + 60
            if v >= 0:
                d.rounded_rectangle((mid, y0, mid + max(w, 6), y0 + self.row_h * 0.55), radius=12, fill=(*c, 230))
            else:
                d.rounded_rectangle((mid - max(w, 6), y0, mid, y0 + self.row_h * 0.55), radius=12, fill=(*c, 230))
        d.line([(mid, CARD[1] + 120), (mid, CARD[3] - 50)], fill=(255, 255, 255, 80), width=3)

    def ass(self, start, end):
        out = []
        for i, ((label, v), y) in enumerate(zip(self.items, self.rows)):
            s = start + i * 0.12
            sign = "+" if v >= 0 else ""
            col = _ass_color(GREEN if v >= 0 else RED)
            out.append(f"Dialogue: 3,{_t(s)},{_t(end)},BarLabel,,0,0,0,,{{\\an7\\pos(110,{int(y) - 4})\\fad(150,0)}}"
                       f"{_clean(label)[:22]}")
            out.append(f"Dialogue: 3,{_t(s + 0.5)},{_t(end)},BarValue,,0,0,0,,{{\\an9\\pos(1000,{int(y) - 4})"
                       f"\\1c{col}\\fad(150,0)}}{sign}{v:.2f}{self.unit}")
        return out


class IllustrationVisual(Visual):
    animated_until = 999  # slow zoom the whole time

    def __init__(self, spec, beat):
        super().__init__(spec, beat)
        self.img = illustration(spec.get("prompt") or "stock market chart arrows and coins")
        w, h = CARD[2] - CARD[0], CARD[3] - CARD[1]
        self.base = _cover(self.img, int(w * 1.12), int(h * 1.12))
        self.mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(self.mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=36, fill=255)

    def draw(self, img, t):
        w, h = self.mask.size
        k = min(t / max(self.beat.dur, 1), 1)
        dx = int((self.base.width - w) * (0.2 + 0.6 * k))
        dy = int((self.base.height - h) * 0.5)
        img.paste(self.base.crop((dx, dy, dx + w, dy + h)), (CARD[0], CARD[1]), self.mask)


class CoverVisual(Visual):
    """Beat 1 as a thumbnail: a real photo of the person in the news, the company logo and the key number.

    Pictures come only from Wikimedia Commons (freely licensed, credited in the description). Without a
    free photo the logo is shown large; without a free logo, the company name is written instead.
    """
    animated_until = 0.45
    fx_ok = False

    def __init__(self, spec, beat, photo: dict | None, logo: dict | None):
        super().__init__(spec, beat)
        self.credits = [x["credit"] for x in (photo, logo) if x]
        self.tone = {"up": GREEN, "down": RED}.get(spec.get("tone"), AMBER)
        self.photo = self.logo = None
        if photo:
            img = Image.open(photo["path"]).convert("RGB")
            side = min(img.width, img.height)
            top = int(img.height * 0.06) if img.height > img.width * 1.1 else (img.height - side) // 2
            top = min(top, img.height - side)
            d = 470
            self.photo = img.crop(((img.width - side) // 2, top, (img.width + side) // 2, top + side)).resize(
                (d, d), Image.LANCZOS)
            self.mask = Image.new("L", (d, d), 0)
            ImageDraw.Draw(self.mask).ellipse((0, 0, d - 1, d - 1), fill=255)
        if logo:
            lg = Image.open(logo["path"]).convert("RGBA")
            box = (520, 120) if self.photo else (720, 260)
            lg.thumbnail(box, Image.LANCZOS)
            self.logo = lg
        # layout: photo circle on top with the logo badge overlapping its bottom, number below
        self.cy = 600 if self.photo else 640
        self.badge_y = (self.cy + 235 - 40) if self.photo else self.cy - 40
        self.value_y = 1040 if self.photo else 960

    def draw(self, img, t):
        d = ImageDraw.Draw(img, "RGBA")
        k = _ease(t / 0.4)
        if self.photo is not None:
            r = 235
            ring = r + 16
            d.ellipse((540 - ring, self.cy - ring, 540 + ring, self.cy + ring), fill=(*self.tone, 255))
            ph = self.photo
            if k < 1:  # pop in
                s = int(ph.width * (0.85 + 0.15 * k))
                ph, mask = ph.resize((s, s)), self.mask.resize((s, s))
            else:
                mask = self.mask
            img.paste(ph, (540 - ph.width // 2, self.cy - ph.height // 2), mask)
        if self.logo is not None:
            lw, lh = self.logo.size
            pad = 28
            y0 = self.badge_y - (0 if self.photo else lh // 2)
            d.rounded_rectangle((540 - lw // 2 - pad, y0 - pad // 2, 540 + lw // 2 + pad, y0 + lh + pad // 2),
                                radius=26, fill=(255, 255, 255, int(255 * k)), outline=(*self.tone, 255), width=4)
            img.paste(self.logo, (540 - lw // 2, y0), self.logo)

    def ass(self, start, end):
        out = []
        if self.logo is None and self.spec.get("name"):
            y = self.cy + 235 + 16 + 62 if self.photo is not None else self.cy  # below the photo ring
            out.append(f"Dialogue: 3,{_t(start)},{_t(end)},Big,,0,0,0,,{{\\pos(540,{y})\\fad(120,0)}}"
                       f"{_clean(self.spec['name'])[:24]}")
        val = _clean(self.spec.get("value", ""))[:20]
        if val:
            col = _ass_color(self.tone)
            arrow = {"up": "▲ ", "down": "▼ "}.get(self.spec.get("tone"), "")
            out.append(f"Dialogue: 3,{_t(start + 0.1)},{_t(end)},Num,,0,0,0,,{{\\pos(540,{self.value_y})\\1c{col}"
                       f"\\fscx30\\fscy30\\t(0,200,\\fscx112\\fscy112)\\t(200,300,\\fscx100\\fscy100)}}{arrow}{val}")
        return out


def cover_visual(spec: dict | None, beat: Beat) -> CoverVisual | None:
    """The opening cover, or None when there is no free photo and no free logo (normal beat-1 visual)."""
    if not isinstance(spec, dict):
        return None
    from ytauto.assets.wiki import commons_image
    photo = commons_image(str(spec.get("person") or ""), "photo")
    logo = commons_image(str(spec.get("company") or ""), "logo")
    if not photo and not logo:
        return None
    return CoverVisual(spec, beat, photo, logo)


class ThumbCard(Visual):
    """Beat 1 = the Short's thumbnail: 2-4 BIG words, fully drawn from the very first frame.

    Layouts rotate (big_text, number_punch, question_mark, photo_face) and so do the colour schemes,
    so the channel's grid never shows the same template more than twice in a row, and never a chart.
    """
    animated_until = 0.0
    fx_ok = False

    def __init__(self, beat, text: str, style: str, scheme: dict, cover: dict | None,
                 photo: CoverVisual | None):
        super().__init__({}, beat)
        self.text, self.style, self.scheme = text, style, scheme
        self.cover = cover if isinstance(cover, dict) else {}
        self.photo = photo
        self.credits = photo.credits if photo else []
        self.tone = {"up": GREEN, "down": RED}.get(self.cover.get("tone"), scheme["box"])

    def draw(self, img, t):
        d = ImageDraw.Draw(img, "RGBA")
        box = self.scheme["box"]
        if self.style == "big_text":     # a tilted colour band behind the words
            d.polygon([(0, 560), (W, 470), (W, 930), (0, 1020)], fill=(*box, 235))
            d.polygon([(0, 1040), (W, 950), (W, 975), (0, 1065)], fill=(255, 255, 255, 200))
        elif self.style == "number_punch":
            _card(d, (CARD[0], 640, CARD[2], 1060), fill=(255, 255, 255, 22), outline=(*self.tone, 255))
            d.rectangle((CARD[0] + 60, 1000, CARD[2] - 60, 1014), fill=(*self.tone, 255))
        elif self.style == "photo_face" and self.photo:
            self.photo.draw(img, 1.0)

    def ass(self, start, end):
        ink = _ass_color(self.scheme["ink"])
        box = _ass_color(self.scheme["box"])
        txt = _clean(self.text)[:44]
        out = []
        if self.style == "big_text":
            out.append(f"Dialogue: 6,{_t(0)},{_t(end)},Thumb,,0,0,0,,{{\\pos(540,750)\\frz4\\1c{ink}"
                       f"\\3c{box}\\bord0}}{txt}")
        elif self.style == "number_punch":
            val = _clean(self.cover.get("value", ""))[:16]
            arrow = {"up": "▲ ", "down": "▼ "}.get(self.cover.get("tone"), "")
            out.append(f"Dialogue: 6,{_t(0)},{_t(end)},ThumbBox,,0,0,0,,{{\\pos(540,500)\\1c{ink}\\3c{box}}}{txt}")
            out.append(f"Dialogue: 6,{_t(0)},{_t(end)},ThumbNum,,0,0,0,,{{\\pos(540,850)\\1c{_ass_color(self.tone)}}}"
                       f"{arrow}{val}")
        elif self.style == "question_mark":
            out.append(f"Dialogue: 5,{_t(0)},{_t(end)},ThumbQ,,0,0,0,,{{\\pos(540,760)\\1c{box}\\alpha&H90&}}?")
            out.append(f"Dialogue: 6,{_t(0)},{_t(end)},ThumbBox,,0,0,0,,{{\\pos(540,760)\\1c{ink}\\3c{box}}}{txt}")
        else:  # photo_face: the photo + logo, the words in a box under them
            out.append(f"Dialogue: 6,{_t(0)},{_t(end)},ThumbBox,,0,0,0,,{{\\pos(540,1060)\\1c{ink}\\3c{box}}}{txt}")
        return out


def choose_template(script: dict, has_photo: bool, recent: list[tuple[str, str]]) -> tuple[str, str]:
    """(layout, colour scheme) for this Short's first frame. Never the previous Short's layout or scheme,
    so no template appears more than twice in a row (it never appears twice in a row at all)."""
    cover = script.get("cover") if isinstance(script.get("cover"), dict) else {}
    last_style, last_scheme = recent[-1] if recent else ("", "")
    used = Counter(st for st, _ in recent)
    can = {"photo_face": has_photo, "number_punch": bool(str(cover.get("value") or "").strip()),
           "question_mark": "?" in str(script.get("hook_text") or ""), "big_text": True}
    styles = [st for st in THUMB_STYLES if can[st] and st != last_style]
    styles.sort(key=lambda st: (used[st], THUMB_STYLES.index(st)))   # least used lately first
    style = styles[0] if styles else ("big_text" if last_style != "big_text" else "question_mark")
    tone = str(script.get("hook_tone") or cover.get("tone") or "").lower()
    want = {"warning": "red_alert", "down": "red_alert", "up": "emerald"}.get(tone)
    schemes = [k for k in SCHEMES if k != last_scheme]
    scheme = want if want in schemes else schemes[(len(recent) + len(str(script.get("hook_text")))) % len(schemes)]
    return style, scheme


def save_cover(mp4: Path, at: float) -> None:
    """Thumbnail = a frame of the finished video (with its burned-in hook text and number)."""
    subprocess.run([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(mp4),
                    "-frames:v", "1", "-q:v", "3", str(mp4.with_suffix(".cover.jpg"))], check=False)


def _cover(img: Image.Image, w: int, h: int) -> Image.Image:
    s = max(w / img.width, h / img.height)
    img = img.resize((math.ceil(img.width * s), math.ceil(img.height * s)), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def illustration(prompt: str) -> Image.Image:
    from ytauto.story.images import _fetch
    cache = DATA_DIR / "cache" / "illustrations"
    cache.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(prompt.encode()).hexdigest()[:16]
    path = cache / f"{key}.jpg"
    if not path.exists():
        img = _fetch(f"{ILLUSTRATION_STYLE}. {prompt}", 896, 832, int(key[:8], 16) % 2_000_000_000)
        img = img.crop((0, 0, img.width, img.height - 48))  # watermark strip on the anonymous tier
        img.save(path, quality=92)
    return Image.open(path).convert("RGB")


def make_visual(beat: Beat, headlines: dict[int, dict], snapshot: dict, allowed_charts: list[str]) -> Visual:
    v = beat.visual or {}
    kind = v.get("type")
    try:
        if kind == "chart" and str(v.get("key", "")).upper() in allowed_charts:
            return ChartVisual(v, beat)
        if kind == "headline":
            hid = int(v.get("id", 0)) if str(v.get("id", "")).isdigit() else 0
            if hid in headlines:
                return HeadlineVisual(v, beat, headlines[hid])
        if kind == "number" and v.get("value"):
            return NumberVisual(v, beat)
        if kind == "compare":
            items = [(str(i.get("label", "")), float(i.get("value"))) for i in v.get("items", [])
                     if isinstance(i, dict) and i.get("value") is not None]
            if len(items) >= 2:
                return BarsVisual(v, beat, items, str(v.get("unit", "%"))[:3])
        if kind == "movers":
            rows = snapshot.get("top_gainers" if v.get("kind") != "losers" else "top_losers") or []
            items = [(r["symbol"], float(r["change_pct"])) for r in rows[:5]]
            if len(items) >= 2:
                return BarsVisual(v, beat, items)
        if kind == "illustration":
            return IllustrationVisual(v, beat)
    except Exception as e:  # noqa: BLE001
        print(f"  ! visual {kind} failed ({e}); using kinetic text")
    return TextVisual({"text": v.get("text") or _short_text(beat.say)}, beat)


def _short_text(say: str) -> str:
    words = say.split()
    return " ".join(words[:5]) + ("…" if len(words) > 5 else "")


# ---------- audio ----------

def _tts(beats: list[Beat], extra_rate: int, cache: Path) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    voice = speaker(VOICE)
    rate = f"{BASE_RATE + extra_rate:+d}%"
    for b in beats:
        key = hashlib.sha1(f"{b.say}|{voice}|{rate}".encode()).hexdigest()[:16]
        b.wav = cache / f"{key}.wav"
        meta = b.wav.with_suffix(".txt")
        if b.wav.exists() and meta.exists():
            lines = meta.read_text(encoding="utf-8").splitlines()
            b.dur = float(lines[0])
            b.words = [Word(float(s), float(e), t) for s, e, t in (ln.split("\t", 2) for ln in lines[1:])]
            continue
        for attempt in range(3):
            try:
                b.dur, b.words = synthesize(b.say, b.wav, voice=voice, rate=rate)
                break
            except VoiceDown:
                raise
            except Exception as e:  # noqa: BLE001
                if attempt == 2:
                    raise
                print(f"  ! TTS retry ({e})")
        meta.write_text("\n".join([str(b.dur)] + [f"{w.start}\t{w.end}\t{w.text}" for w in b.words]), encoding="utf-8")


def _layout(beats: list[Beat]) -> float:
    t = 0.1
    for i, b in enumerate(beats):
        b.start = t
        t += b.dur + (GAP if i + 1 < len(beats) else 1.2)
        b.end = t
    return t


def _pop() -> np.ndarray:
    n = int(audio.SR * 0.18)
    tt = np.arange(n) / audio.SR
    return (np.sin(2 * np.pi * (900 - 2500 * tt) * tt) * np.exp(-tt * 28) * 0.7).astype(np.float32)


# ---------- captions / overlays ----------

def _styles(font: str) -> list[str]:
    def st(name, size, color="&H00FFFFFF", outline=6, shadow=2, align=2, mv=0, bold=-1, border=1,
           back="&H96000000", ml=70, mr=70, oc="&H00000000"):
        # with border=3 (opaque box) libass paints the box in the outline colour
        return (f"Style: {name},{font},{size},{color},{color},{oc},{back},{bold},0,0,0,100,100,0,0,"
                f"{border},{outline},{shadow},{align},{ml},{mr},{mv},1")
    return [
        st("Cap", 80, mv=int(H * 0.30), outline=7, shadow=3),
        st("Big", 104, color="&H00FFFFFF", align=5, outline=5),
        st("Num", 150, align=5, outline=5),
        st("Label", 56, color="&H00E6E6E6", align=5, outline=3, bold=0),
        st("Src", 38, color="&H002020D0", outline=0, shadow=0, align=7),
        st("Head", 60, color="&H00201A14", outline=0, shadow=0, align=7, ml=120, mr=120),
        st("ChartName", 64, align=7, outline=3),
        st("ChartPrice", 76, color="&H0015CCFA", align=7, outline=3),
        st("BarLabel", 50, align=7, outline=3),
        st("BarValue", 50, align=9, outline=3),
        st("Chip", 40, color="&H00101010", outline=12, shadow=0, align=8, mv=150, border=3, oc="&H0015CCFA"),
        st("Hook", 84, color="&H0015CCFA", outline=18, shadow=0, align=8, mv=175, border=3, oc="&H30000000"),
        # warning hooks (crash, fall, risk): white on a red box
        st("HookWarn", 84, color="&H00FFFFFF", outline=18, shadow=0, align=8, mv=175, border=3, oc="&H002828D8"),
        st("Handle", 36, color="&H00C8C8C8", outline=2, shadow=0, align=8, mv=78, bold=0),
        st("Disc", 30, color="&H00A0A0A0", outline=2, shadow=0, align=2, mv=int(H - CARD[3] - 64), bold=0),
        st("End", 70, color="&H0015CCFA", align=5, outline=6),
        # first frame (thumbnail): colours are set per Short with \\1c / \\3c
        st("Thumb", 150, align=5, outline=0, shadow=0, ml=60, mr=60),
        st("ThumbBox", 128, align=5, outline=22, shadow=0, border=3, ml=60, mr=60),
        st("ThumbNum", 190, align=5, outline=6, shadow=3),
        st("ThumbQ", 900, align=5, outline=0, shadow=0),
    ]


def _caption_events(beats: list[Beat]) -> list[str]:
    events = []
    for b in beats:
        words = [w for w in b.words if w.text.strip()]
        chunks: list[list[Word]] = []
        for w in words:
            if chunks and len(chunks[-1]) < 3 and w.start - chunks[-1][-1].end < 0.3:
                chunks[-1].append(w)
            else:
                chunks.append([w])
        for chunk in chunks:
            for i, w in enumerate(chunk):
                end = chunk[i + 1].start if i + 1 < len(chunk) else w.end + 0.2

                def word(x, active):
                    t = _clean(x.text)
                    low = t.lower()
                    if any(k in low for k in UP_WORDS):
                        col = "&H5EC522&"
                    elif any(k in low for k in DOWN_WORDS):
                        col = "&H4444EF&"
                    else:
                        col = "&H15CCFA&" if active else "&HFFFFFF&"
                    pop = "\\fscx112\\fscy112" if active else ""
                    return f"{{\\c{col}{pop}}}{t}{{\\c&HFFFFFF&\\fscx100\\fscy100}}"
                text = " ".join(word(x, j == i) for j, x in enumerate(chunk))
                events.append((b.start + w.start, min(b.start + end, b.end), text))
    out = []
    for k, (s, e, text) in enumerate(events):
        if k + 1 < len(events):
            e = min(e, events[k + 1][0])
        if e - s > 0.02:
            out.append(f"Dialogue: 0,{_t(s)},{_t(e)},Cap,,0,0,0,,{text}")
    return out


# ---------- main ----------

def render_video(script: dict, fact_pack: dict, snapshot: dict, handle: str, out_mp4: Path, work: Path,
                 mood: str = "tense", recent_templates: list[tuple[str, str]] | None = None) -> float:
    """Renders the Short. Sets script["_thumb"] (layout + colour scheme used), script["_hook_seconds"]
    and script["_credits"]."""
    work.mkdir(parents=True, exist_ok=True)
    beats = [Beat(str(b.get("say", "")).strip(), b.get("visual") or {}, str(b.get("fx") or "none"))
             for b in script["beats"] if str(b.get("say", "")).strip()]
    def speak() -> float:
        _tts(beats, 0, DATA_DIR / "cache" / "tts")
        if beats[0].dur > 2.9:   # the hook must land in the first 3 seconds: say it faster
            _tts(beats[:1], min(MAX_RATE + 5 - BASE_RATE, int(math.ceil((beats[0].dur / 2.9 - 1) * 110))),
                 DATA_DIR / "cache" / "tts")
        total = _layout(beats)
        if total > MAX_SECONDS and MAX_RATE > BASE_RATE:
            extra = min(MAX_RATE - BASE_RATE, int(math.ceil((total / MAX_SECONDS - 1) * 110)))
            print(f"  {total:.1f}s is long, re-voicing {extra:+d}% faster")
            _tts(beats[1:], extra, DATA_DIR / "cache" / "tts")   # beat 1 already has its own speed
            total = _layout(beats)
        return total
    total = whole(speak)

    headlines = {int(k): v for k, v in fact_pack.get("headline_map", {}).items()}
    visuals = [make_visual(b, headlines, snapshot, fact_pack.get("charts", [])) for b in beats]
    from ytauto.newsroom.rules import hook_words
    cover = cover_visual(script.get("cover"), beats[0])
    style, scheme_name = choose_template(script, cover is not None, recent_templates or [])
    scheme = SCHEMES[scheme_name]
    hook = hook_words(_clean(script.get("hook_text") or "") or _short_text(beats[0].say))
    if cover and style == "photo_face":   # the photo sits higher to leave room for the words
        cover.cy, cover.badge_y = 560, 560 + 235 - 40
    thumb = ThumbCard(beats[0], hook, style, scheme, script.get("cover"), cover if style == "photo_face" else None)
    visuals[0] = thumb
    script["_credits"] = thumb.credits
    script["_thumb"] = {"style": style, "scheme": scheme_name}
    script["_hook_seconds"] = round(beats[0].start + beats[0].dur, 2)   # when the spoken hook ends
    script["_hook_start"] = round(beats[0].start, 2)
    print(f"  thumbnail: {style} / {scheme_name}: {hook}")

    # audio
    voice = np.zeros(int(total * audio.SR) + audio.SR, dtype=np.float32)
    effects: list[tuple[float, str, float]] = []
    pops: list[float] = []
    for i, (b, v) in enumerate(zip(beats, visuals)):
        data = audio.read_wav(b.wav)
        s = int(b.start * audio.SR)
        voice[s:s + len(data)] += data
        if i:
            effects.append((b.start - 0.2, "whoosh", 0.22))
        if isinstance(v, NumberVisual | TextVisual):
            pops.append(b.start)
        if b.fx in ("shake", "flash_down"):
            effects.append((b.start, "hit", 0.4))
        elif b.fx == "flash_up":
            effects.append((b.start, "ding", 0.3))
    music = audio.load_music(mood, len(voice) / audio.SR)
    mixed = audio.mix(voice, music * 1.15, effects)
    pop = _pop()
    for p in pops:
        i = int(p * audio.SR)
        mixed[i:i + len(pop)] += pop[: len(mixed) - i] * 0.35
    audio.write_wav(work / "mix.wav", np.clip(mixed, -1, 1))

    # text layer
    font_name, font_files = caption_font()
    fonts = work / "fonts"
    fonts.mkdir(exist_ok=True)
    for f in font_files:
        shutil.copy2(f, fonts / f.name)
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "",
             "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
             "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
             "Alignment, MarginL, MarginR, MarginV, Encoding", *_styles(font_name), "",
             "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    hook_end = beats[0].end     # the first beat's big words are the hook; the topic chip follows
    chip = _clean(script.get("chip") or "MARKET NEWS").upper()[:28]
    lines.append(f"Dialogue: 4,{_t(hook_end)},{_t(total)},Chip,,0,0,0,,{{\\fad(200,0)}} {chip} ")
    lines.append(f"Dialogue: 4,{_t(0)},{_t(total)},Handle,,0,0,0,,{_clean(handle)}")
    lines.append(f"Dialogue: 4,{_t(0)},{_t(total)},Disc,,0,0,0,,Educational only. Not investment advice.")
    for b, v in zip(beats, visuals):
        lines += v.ass(b.start, b.end)
    lines += _caption_events(beats)
    (work / "captions.ass").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # pictures
    bg = _background(scheme)
    frames = int(round(total * FPS))
    cmd = [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", "mix.wav", "-vf", "format=yuv420p,subtitles=captions.ass:fontsdir=fonts",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
           "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "44100",
           "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(out_mp4.resolve())]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, cwd=work)
    rng = np.random.default_rng(7)
    cache: dict[int, Image.Image] = {}
    bi = 0
    try:
        for f in range(frames):
            t = f / FPS
            while bi + 1 < len(beats) and t >= beats[bi + 1].start - 0.06:
                bi += 1
            b, v = beats[bi], visuals[bi]
            tb = max(0.0, t - (b.start - 0.06))
            dx = int((bg.width - W) * (0.5 + 0.5 * math.sin(t * 0.21)))
            dy = int((bg.height - H) * (0.5 + 0.5 * math.cos(t * 0.17)))
            frame = bg.crop((dx, dy, dx + W, dy + H))
            if tb >= v.animated_until and bi in cache:
                layer = cache[bi]
            else:
                layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                v.draw(layer, tb)
                if tb >= v.animated_until:
                    cache[bi] = layer
            # beat entrance: slide up + fade (not the first beat: frame 0 is the thumbnail, fully drawn)
            k = _ease(tb / 0.25) if bi else 1.0
            if k < 1:
                shifted = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                shifted.paste(layer, (0, int(50 * (1 - k))))
                layer = Image.blend(Image.new("RGBA", (W, H), (0, 0, 0, 0)), shifted, k)
            frame.paste(layer, (0, 0), layer)

            # camera effects
            z, ox, oy = 1.0, 0.0, 0.0
            if v.fx_ok and b.fx == "punch" and tb < 0.5:
                z = 1 + 0.08 * (1 - tb / 0.5)
            if v.fx_ok and b.fx == "shake" and tb < 0.45:
                amp = 18 * (1 - tb / 0.45)
                ox, oy = rng.uniform(-amp, amp), rng.uniform(-amp, amp)
                z = max(z, 1.04)  # zoom in a little so the shake never shows the frame edge
            if z > 1.001 or ox or oy:
                cw, ch = W / z, H / z
                frame = frame.resize((W, H), Image.BILINEAR,
                                     box=(W / 2 - cw / 2 + ox, H / 2 - ch / 2 + oy, W / 2 + cw / 2 + ox, H / 2 + ch / 2 + oy))
            if b.fx in ("flash_up", "flash_down") and tb < 0.35:
                col = GREEN if b.fx == "flash_up" else RED
                frame = Image.blend(frame, Image.new("RGB", (W, H), col), 0.28 * (1 - tb / 0.35))

            d = ImageDraw.Draw(frame)
            d.rectangle((0, 0, int(W * t / total), 9), fill=scheme["box"])  # progress bar
            proc.stdin.write(frame.tobytes())
    finally:
        proc.stdin.close()
        rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg failed with exit code {rc}")
    save_cover(out_mp4, 0.2)
    return total
