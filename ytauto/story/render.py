"""Render one part of a screenplay into a vertical Short (1080x1920, 30 fps).

"Motion comic" staging, driven entirely by the screenplay beats:
- the scene's background fills the frame with slow camera drift
- the characters in the scene stand in fixed slots; the one speaking bounces and stays bright,
  the others dim slightly; on "close" beats the camera pushes in on the speaker
- emotions change the picture: shock/angry = camera shake + punch-in + hit sound,
  sad = desaturated, fear/tense = dark vignette, happy = soft chime
- hook text at the start, "Part n/N" badge throughout, word-by-word captions,
  and an end card that sends viewers to the next part
"""
import hashlib
import math
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance

from ytauto.assets.voice import VoiceDown, Word, speaker, synthesize, whole
from ytauto.media import ffmpeg_exe
from ytauto.runtime import caption_font
from ytauto.story import actors, audio, lipsync
from ytauto.story.screenplay import LANGUAGES

W, H, FPS = 1080, 1920, 30
GAP_BEAT, GAP_SCENE, LEAD_IN, TAIL = 0.18, 0.45, 0.15, 1.6
MAX_SECONDS = 40.0  # parts are written for ~30-35 s; shorter Shorts are watched to the end
FEET_Y = 0.85 * H
SLOTS = {1: [0.5], 2: [0.28, 0.72], 3: [0.19, 0.5, 0.81]}
ACT_SLOTS = {1: [0.5], 2: [0.25, 0.75], 3: [0.17, 0.5, 0.83]}  # actors need room for their arms
ACT_TALL = {1: 0.50, 2: 0.45, 3: 0.37}  # height of a grown-up actor as a share of the frame
WALK_IN = 0.9  # seconds an actor takes to walk to their place in a new scene
BASE_RATE = {"hi": 8, "mr": 5, "en": 5}


@dataclass
class Beat:
    scene: int
    speaker: str
    text: str
    emotion: str
    camera: str
    wav: Path | None = None
    dur: float = 0.0
    words: list[Word] = field(default_factory=list)
    start: float = 0.0
    end: float = 0.0  # start of the next beat
    switch: float = 0.0  # when the picture changes to this beat
    cta: bool = False
    action: str = ""
    cues: list = field(default_factory=list)  # timed mouth shapes (lip sync)


# ---------- voice ----------

def _tts(beats: list[Beat], cast: dict, lang_code: str, extra_rate: int, cache: Path) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    for b in beats:
        v = cast.get(b.speaker, cast["narrator"])
        voice = speaker(v["voice"])
        rate = audio.fmt_rate(BASE_RATE.get(lang_code, 5) + v["rate"] + extra_rate)
        pitch = audio.fmt_pitch(v["pitch"])
        key = hashlib.sha1(f"{b.text}|{voice}|{rate}|{pitch}".encode()).hexdigest()[:16]
        b.wav = cache / f"{key}.wav"
        meta = b.wav.with_suffix(".txt")
        if b.wav.exists() and meta.exists():
            lines = meta.read_text(encoding="utf-8").splitlines()
            b.dur = float(lines[0])
            b.words = [Word(float(s), float(e), t) for s, e, t in (ln.split("\t", 2) for ln in lines[1:])]
            continue
        for attempt in range(3):
            try:
                b.dur, b.words = synthesize(b.text, b.wav, voice=voice, rate=rate, pitch=pitch)
                break
            except VoiceDown:
                raise
            except Exception as e:  # noqa: BLE001  (edge-tts drops connections now and then)
                if attempt == 2:
                    raise
                print(f"  ! TTS retry ({e})")
        meta.write_text("\n".join([str(b.dur)] + [f"{w.start}\t{w.end}\t{w.text}" for w in b.words]),
                        encoding="utf-8")


def _layout_times(beats: list[Beat]) -> float:
    t = LEAD_IN
    for i, b in enumerate(beats):
        b.start = t
        nxt = beats[i + 1] if i + 1 < len(beats) else None
        gap = TAIL if nxt is None else (GAP_SCENE if nxt.scene != b.scene else GAP_BEAT)
        t += b.dur + gap
        b.end = t
    for i, b in enumerate(beats):
        new_scene = i == 0 or b.scene != beats[i - 1].scene
        b.switch = 0.0 if i == 0 else b.start - (0.3 if new_scene else 0.05)
    return t


# ---------- pictures ----------

def _cover(img: Image.Image, w: int, h: int) -> Image.Image:
    scale = max(w / img.width, h / img.height)
    img = img.resize((math.ceil(img.width * scale), math.ceil(img.height * scale)), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def _vignette() -> Image.Image:
    yy, xx = np.mgrid[0:H, 0:W]
    d = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
    a = np.clip((d - 0.55) * 1.3, 0, 0.85) * 255
    over = np.zeros((H, W, 4), dtype=np.uint8)
    over[..., 3] = a.astype(np.uint8)
    return Image.fromarray(over, "RGBA")


def _grade(img: Image.Image, emotion: str, dim: bool = False) -> Image.Image:
    if emotion == "sad":
        img = ImageEnhance.Color(img).enhance(0.45)
    elif emotion in ("fear", "tense"):
        img = ImageEnhance.Color(img).enhance(0.8)
    if dim:
        img = ImageEnhance.Brightness(img).enhance(0.62)
    return img


@dataclass
class Placed:
    cid: str
    sprite: Image.Image | None  # RGBA at final size; None for an actor
    x: int  # top-left
    y: int
    slot_x: float
    head_y: float
    actor: object = None
    face: int = 1  # 1 = looks right


def _place(chars: list[str], sprites: dict[str, Image.Image], ages: dict[str, str],
           feet_cut: set[str], people: dict) -> list[Placed]:
    n = len(chars)
    if not n:
        return []
    out = []
    acting = any(c in people for c in chars)
    slots = ACT_SLOTS[n] if acting else SLOTS[n]
    target = H * (0.50 if n <= 2 else 0.43)
    for cid, sx in zip(chars, slots):
        if cid in people:
            w, _, feet, tall = people[cid].place(H * ACT_TALL[n] / 200)
            out.append(Placed(cid, None, int(sx * W - w / 2), int(FEET_Y - feet), sx * W, FEET_Y - tall * 1.04,
                              people[cid], -1 if sx > 0.5 else 1))
            continue
        sp = sprites[cid]
        h = target * {"child": 0.72, "old": 0.96}.get(ages.get(cid, ""), 1.0)
        cut = cid in feet_cut
        if cut:  # no feet in the drawing: stand them below the frame edge instead
            h *= 1.12
        scale = h / sp.height
        max_w = W / n * 1.05
        scale = min(scale, max_w / sp.width)
        img = sp.resize((max(1, int(sp.width * scale)), max(1, int(sp.height * scale))), Image.LANCZOS)
        x = int(sx * W - img.width / 2)
        y = int((H + 0.02 * H) - img.height) if cut else int(FEET_Y - img.height)
        out.append(Placed(cid, img, x, y, sx * W, y))
    return out


def _flat_bottom(sprite: Image.Image) -> bool:
    """True when the drawing was cut off at the bottom (a wide solid edge instead of feet)."""
    row = np.asarray(sprite.getchannel("A"))[-2]
    return (row > 128).sum() > 0.3 * sprite.width


def _ease(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def _camera_target(b: Beat, placed: list[Placed], opening: bool = False) -> tuple[float, float, float]:
    """opening=True: the first beat is always a close-up (speaker, else the first character), because the
    first frame is what viewers judge in the feed and what YouTube shows as the cover."""
    if (b.camera == "close" or opening) and not b.cta:
        p = next((p for p in placed if p.cid == b.speaker), None)
        if p is None and opening and placed:
            p = placed[0]
        if p:
            z = 1.65 if opening else 1.38  # the opening is tighter: a face reads as a thumbnail
            hv = H / z
            # head at 10% from the top; in the opening at 24%, below the on-screen hook text
            cy = p.head_y - (0.24 if opening else 0.10) * hv + hv / 2
            return z, p.slot_x, cy
    return 1.0, W / 2, H / 2


def _crop(stage: Image.Image, z: float, cx: float, cy: float) -> Image.Image:
    if z <= 1.001:
        return stage
    w, h = W / z, H / z
    cx = min(max(cx, w / 2), W - w / 2)
    cy = min(max(cy, h / 2), H - h / 2)
    box = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    return stage.resize((W, H), Image.BILINEAR, box=box)


# ---------- captions / overlays (libass shapes Devanagari correctly) ----------

def _t(t: float) -> str:
    cs = max(0, int(round(t * 100)))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _clean(s: str) -> str:
    return s.replace("{", "").replace("}", "").replace("\n", " ")


def _write_ass(path: Path, beats: list[Beat], total: float, font: str, lang: dict, n: int, of: int,
               hook: str) -> None:
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,{font},84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,7,3,2,"
        f"70,70,{int(H * 0.2)},1",
        f"Style: Badge,{font},50,&H00FFFFFF,&H00FFFFFF,&H64000000,&H64000000,-1,0,0,0,100,100,0,0,3,12,0,7,"
        "48,48,70,1",
        f"Style: Hook,{font},92,&H0015CCFA,&H0015CCFA,&H1E000000,&H1E000000,-1,0,0,0,100,100,0,0,3,22,0,8,"
        "70,70,250,1",
        f"Style: End,{font},96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H50000000,-1,0,0,0,100,100,0,0,1,8,4,8,"
        "70,70,430,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if of > 1:  # a single video is not "part 1/1"
        lines.append(f"Dialogue: 1,{_t(0)},{_t(total)},Badge,,0,0,0,,{_clean(lang['part'].format(n=n, N=of))}")
    if hook:
        hook_end = min(beats[0].end, 3.6)
        lines.append(f"Dialogue: 2,{_t(0.05)},{_t(hook_end)},Hook,,0,0,0,,"
                     "{\\fad(120,200)\\fscx125\\fscy125\\t(0,220,\\fscx100\\fscy100)}" + _clean(hook))
    events: list[tuple[float, float, str]] = []
    for b in beats:
        words = [w for w in b.words if w.text.strip()]
        chunks: list[list[Word]] = []
        for w in words:
            if chunks and len(chunks[-1]) < 3 and w.start - chunks[-1][-1].end < 0.35:
                chunks[-1].append(w)
            else:
                chunks.append([w])
        for chunk in chunks:
            for i, w in enumerate(chunk):
                end = chunk[i + 1].start if i + 1 < len(chunk) else w.end + 0.25
                text = " ".join(("{\\c&H15CCFA&}" + _clean(x.text) + "{\\c&HFFFFFF&}") if j == i else _clean(x.text)
                                for j, x in enumerate(chunk))
                events.append((b.start + w.start, min(b.start + end, b.end), text))
    for k, (start, end, text) in enumerate(events):
        if k + 1 < len(events):
            end = min(end, events[k + 1][0])
        if end - start > 0.02:
            lines.append(f"Dialogue: 0,{_t(start)},{_t(end)},Cap,,0,0,0,,{text}")
    cta = next((b for b in beats if b.cta), None)
    if cta:
        end_text = lang["end"] if n == of else lang["next"].format(n=n + 1)
        lines.append(f"Dialogue: 3,{_t(cta.start)},{_t(total)},End,,0,0,0,,"
                     "{\\fad(200,0)\\fscx80\\fscy80\\t(0,250,\\fscx100\\fscy100)}" + _clean(end_text))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _act(p: Placed, beats: list[Beat], bi: int, t: float, ts: float, speaking, talking) -> tuple:
    """(picture, x, y) of an actor at time t: walking in, acting out the line, or listening."""
    b = beats[bi]
    me = p.cid == speaking and not b.cta
    prev = beats[bi - 1] if bi and beats[bi - 1].scene == b.scene else None
    before = actors.action_for(prev, prev.speaker == p.cid) if prev else "idle"
    openness, edge = 0.0, 0.0
    if me and talking:
        openness = actors.OPENNESS.get(lipsync.shape_at(b.cues, t - b.start), 0.0)
        edge = min((t - b.start) / 0.35, (b.start + b.dur - t) / 0.35, 1.0)
    x, walk = p.x, None
    if bi and b.scene and ts < WALK_IN and p.slot_x != W / 2:  # never in the opening: its first frame is the cover
        k = 1 - ts / WALK_IN
        x += int((1 if p.slot_x > W / 2 else -1) * k * W * 0.45)
        walk = (1 - k) * W * 0.45
    img = p.actor.frame(t, t - b.switch, actors.action_for(b, me), before, b.emotion, openness, p.face,
                        b.cta or (speaking is not None and not me), walk, max(edge, 0.0))
    return img, x, p.y


# ---------- main ----------

def render_part(part: dict, sp: dict, n: int, of: int, language: str, cast: dict,
                sprites: dict[str, Path], backgrounds: dict[str, Path], out_mp4: Path, work: Path,
                lip_sync: bool = True, people: dict | None = None) -> dict:
    """people: characters played by actors.py (offline puppets, saved pictures); sprites: cut-outs from the online service."""
    people = people or {}
    lang = LANGUAGES[language]
    work.mkdir(parents=True, exist_ok=True)

    beats: list[Beat] = []
    for si, sc in enumerate(part["scenes"]):
        for b in sc["beats"]:
            beats.append(Beat(si, b["speaker"], b["text"], b["emotion"], b["camera"],
                              action=b.get("action", "")))
    if part.get("cta"):
        beats.append(Beat(len(part["scenes"]) - 1, "narrator", part["cta"], "neutral", "wide", cta=True))

    # voice, speeding up a little if the part runs long
    def speak() -> float:
        _tts(beats, cast, lang["code"], 0, work.parent / "tts")
        total = _layout_times(beats)
        if total > MAX_SECONDS:
            extra = min(20, int(math.ceil((total / MAX_SECONDS - 1) * 110)))  # faster than +20% is hard to follow
            print(f"  part {n}: {total:.1f}s is long, re-voicing {extra:+d}% faster")
            _tts(beats, cast, lang["code"], extra, work.parent / "tts")
            total = _layout_times(beats)
        return total
    total = whole(speak)

    # audio track
    voice = np.zeros(int(total * audio.SR) + audio.SR, dtype=np.float32)
    effects: list[tuple[float, str, float]] = []
    for i, b in enumerate(beats):
        data = audio.read_wav(b.wav)
        s = int(b.start * audio.SR)
        voice[s:s + len(data)] += data
        if i and b.scene != beats[i - 1].scene:
            effects.append((b.start - 0.35, "whoosh", 0.35))
        if b.emotion in ("shock", "angry") or (b.emotion == "fear" and i == 0):
            effects.append((max(0, b.start - 0.05), "hit", 0.55))
        elif b.emotion in ("happy", "funny") and not any(abs(e[0] - b.start) < 4 for e in effects if e[1] == "ding"):
            effects.append((b.start, "ding", 0.25))
    story_beats = [b for b in beats if not b.cta]
    if n < of and story_beats:
        last = story_beats[-1]
        effects.append((max(0, last.start - 1.4), "riser", 0.35))
        effects.append((last.start + last.dur + 0.05, "hit", 0.5))
    music = audio.load_music(part.get("mood") or sp.get("mood", "emotional"), len(voice) / audio.SR)
    audio.write_wav(work / "mix.wav", audio.mix(voice, music, effects))

    # captions
    font_name, font_files = caption_font()
    fonts = work / "fonts"
    fonts.mkdir(exist_ok=True)
    for f in font_files:
        shutil.copy2(f, fonts / f.name)
    _write_ass(work / "captions.ass", beats, total, font_name, lang, n, of, part.get("hook_text", ""))

    # pictures
    ages = {c["id"]: c["age"] for c in sp["characters"]}
    sprite_imgs = {cid: Image.open(p).convert("RGBA") for cid, p in sprites.items()}
    feet_cut = {cid for cid, im in sprite_imgs.items() if _flat_bottom(im)}
    bg_imgs: dict[str, Image.Image] = {}
    vignette = _vignette()
    scenes = []
    for sc in part["scenes"]:
        if sc["location"] not in bg_imgs:
            # 6% larger than the frame so the camera can drift without showing edges
            bg_imgs[sc["location"]] = _cover(Image.open(backgrounds[sc["location"]]).convert("RGB"),
                                             int(W * 1.06), int(H * 1.06))
        here = [c for c in sc["characters"] if c in sprite_imgs or c in people]
        scenes.append(_place(here, sprite_imgs, ages, feet_cut, people))

    # talking mouths: where each character's lips are, and the mouth shapes of every line they speak
    mouths: dict[tuple, dict[str, Image.Image]] = {}
    if lip_sync:
        boxes = {cid: lipsync.mouth_box(Path(p)) for cid, p in sprites.items()}
        for placed in scenes:
            for p in placed:
                k = (p.cid, p.sprite.size if p.sprite else 0)
                if boxes.get(p.cid) and p.sprite and k not in mouths:
                    mouths[k] = lipsync.mouth_sprites(p.sprite, boxes[p.cid])
        on_screen = {k[0] for k in mouths} | set(people)
        for b in beats:
            if b.speaker in on_screen and not b.cta:
                b.cues = lipsync.cues(b.wav)

    variant_cache: dict[tuple, Image.Image] = {}

    def variant(kind: str, key, emotion: str, dim: bool, base: Image.Image) -> Image.Image:
        k = (kind, key, emotion if emotion in ("sad", "fear", "tense") else "", dim)
        if k not in variant_cache:
            img = base
            if img.mode == "RGBA":
                rgb, a = img.convert("RGB"), img.getchannel("A")
                img = _grade(rgb, emotion, dim)
                img.putalpha(a)
            else:
                img = _grade(img, emotion, dim)
            variant_cache[k] = img
        return variant_cache[k]

    frames = int(round(total * FPS))
    cmd = [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", "mix.wav", "-vf", "format=yuv420p,subtitles=captions.ass:fontsdir=fonts",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
           "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "44100",
           "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(out_mp4.resolve())]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, cwd=work)
    rng = np.random.default_rng(n)
    bi = 0
    prev_cam = (1.0, W / 2, H / 2)
    cam_from, cam_to, cam_t0 = prev_cam, prev_cam, 0.0
    try:
        for f in range(frames):
            t = f / FPS
            while bi + 1 < len(beats) and t >= beats[bi + 1].switch:
                bi += 1
                cur = beats[bi]
                new = _camera_target(cur, scenes[cur.scene])
                if cur.scene != beats[bi - 1].scene:
                    cam_from = cam_to = new  # hard cut between scenes
                else:
                    cam_from = _cam_at(cam_from, cam_to, cam_t0, t)
                    cam_to = new
                cam_t0 = t
            if f == 0:
                cam_from = cam_to = _camera_target(beats[0], scenes[beats[0].scene], opening=True)
            b = beats[bi]
            placed = scenes[b.scene]
            loc = part["scenes"][b.scene]["location"]
            scene_start = next(x.switch for x in beats if x.scene == b.scene)
            ts = t - scene_start

            # background with slow drift
            bg = variant("bg", loc, b.emotion, b.cta, bg_imgs[loc])
            dx = (bg.width - W) * (0.5 + 0.45 * math.sin(ts * 0.18 + b.scene))
            dy = (bg.height - H) * (0.5 + 0.4 * math.cos(ts * 0.14))
            stage = bg.crop((int(dx), int(dy), int(dx) + W, int(dy) + H))

            speaking = b.speaker if any(p.cid == b.speaker for p in placed) else None
            talking = speaking and b.start <= t <= b.start + b.dur
            for idx, p in sorted(enumerate(placed), key=lambda q: q[1].cid == speaking):  # the speaker is in front
                if p.actor:
                    img, x, y = _act(p, beats, bi, t, ts, speaking, talking)
                    stage.paste(img, (x, y), img)
                    continue
                dim = b.cta or (speaking is not None and p.cid != speaking)
                shape = "X"
                if p.cid == speaking and talking and b.cues:
                    shape = lipsync.shape_at(b.cues, t - b.start)
                mouth = mouths.get((p.cid, p.sprite.size), {})
                base = mouth.get(shape, p.sprite)
                img = variant("ch", (p.cid, p.sprite.size, shape if shape in mouth else "X"), b.emotion, dim, base)
                x, y = p.x, p.y
                if ts < 0.45:  # entrance: slide in from the nearest side
                    k = 1 - _ease(ts / 0.45)
                    side = -1 if p.slot_x < W / 2 else (1 if p.slot_x > W / 2 else 0)
                    x += int(side * k * W * 0.6)
                    y += int((1 if side == 0 else 0) * k * H * 0.4)
                if p.cid == speaking and talking:  # a smaller bounce when the mouth moves
                    y -= int(abs(math.sin((t - b.start) * math.pi * 2.4)) * (5 if mouth else 14))
                else:  # idle breathing
                    y -= int(math.sin(t * 1.6 + idx) * 3)
                stage.paste(img, (x, y), img)
            if b.emotion in ("fear", "tense"):
                stage.paste(vignette, (0, 0), vignette)

            z, cx, cy = _cam_at(cam_from, cam_to, cam_t0, t)
            tb = t - b.start
            if b.emotion in ("shock", "angry") and 0 <= tb < 0.45:
                amp = 22 * (1 - tb / 0.45)
                cx += rng.uniform(-amp, amp)
                cy += rng.uniform(-amp, amp)
                z = max(z, 1.0) + 0.08 * (1 - tb / 0.45)
            frame = _crop(stage, z, cx, cy)

            fade_in = ts / 0.22 if 0 <= ts < 0.22 else 1.0
            fade_out = (total - t) / 0.4 if total - t < 0.4 else 1.0
            k = min(fade_in, fade_out)
            if k < 1:
                frame = Image.eval(frame, lambda v, k=k: int(v * k))
            proc.stdin.write(frame.tobytes())
    finally:
        proc.stdin.close()
        rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg failed with exit code {rc}")
    # cover = a frame of the finished video: close-up + hook text + "Part n/N" badge, all burned in
    subprocess.run([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-ss",
                    f"{min(1.0, max(beats[0].end - 0.2, 0.3)):.2f}", "-i", str(out_mp4), "-frames:v", "1",
                    "-q:v", "3", str(out_mp4.with_suffix(".cover.jpg"))], check=False)
    return {"part": n, "seconds": round(total, 1), "beats": len(beats), "file": out_mp4.name}


def _cam_at(a, b, t0, t, dur=0.5):
    k = _ease((t - t0) / dur)
    return tuple(x + (y - x) * k for x, y in zip(a, b))
