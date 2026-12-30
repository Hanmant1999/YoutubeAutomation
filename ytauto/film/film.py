"""Film script (YAML, see stories/*.film.yaml) -> one full-length 1920x1080 video.

Script: cast (id -> kind + voice) and scenes (set, time, music, amb, fx, trans, actors, beats). A beat is a spoken line
or a pause, plus what the camera and the actors do:
  say / who / emo      line, speaker (default "narrator"), feeling
  pause                silent seconds (instead of say); hold = extra seconds after a line
  cam                  wide[:x] | mid:<actor> | close:<actor> | two:<a>,<b>;  move: true glides there instead of cutting
  push                 slow zoom while the shot lasts (0.06 = 6% in, negative = out)
  do                   {actor: {pose, emo, x, to, gait: walk|run|slow, face: 1|-1, hold: letter|envelope|.., after: seconds}}
  insert               {bird, official, shaky, full}: close-up of a letter
  sfx                  [[name, seconds after the beat starts, volume], ...];  flash: [seconds, ...] lightning;  shake: [...]
Poses, feelings and characters: puppet.py. Places: sets.py. Music, ambience and sounds: sound.py.
"""
import hashlib
import json
import shutil
import subprocess
import time as clock
import wave
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
import skia
import yaml

from ytauto.assets.voice import synthesize
from ytauto.config import DATA_DIR
from ytauto.film import sound
from ytauto.film.scene import FPS, SCALE, H, W, actor_state, draw_frame
from ytauto.film.puppet import CAST
from ytauto.media import ffmpeg_exe
from ytauto.runtime import caption_font
from ytauto.story.audio import read_wav

LEAD, GAP, TAIL = 0.75, 0.35, 0.5


# ---------- timeline ----------

def _speak(wav: Path, job: tuple) -> dict:
    meta = wav.with_suffix(".json")
    if not (wav.exists() and meta.exists()):
        for attempt in range(6):
            try:
                dur, words = synthesize(job[0], wav, voice=job[1], rate=job[2], pitch=job[3], patient=True)
                break
            except Exception:  # noqa: BLE001 (edge-tts drops connections now and then)
                if attempt == 5:
                    raise
                clock.sleep(min(60, 3 * 2 ** attempt))
        meta.write_text(json.dumps({"dur": dur, "words": [w.start for w in words]}), encoding="utf-8")
    return json.loads(meta.read_text(encoding="utf-8"))


def _mouth(wav: str) -> list[float]:
    """Mouth opening for every frame of a line, from its loudness."""
    x, n = read_wav(Path(wav)), int(sound.SR / FPS)
    r = np.array([np.sqrt((x[i:i + n] ** 2).mean()) for i in range(0, max(len(x) - n, 1), n)])
    r = np.clip((r / (np.percentile(r, 92) + 1e-6) - 0.12) * 1.1, 0, 1)
    return [round(float(v), 2) for v in np.convolve(r, [0.2, 0.6, 0.2], "same")]


def load_film(path: Path, work: Path) -> dict:
    """Read the script, voice every line, and work out when everything happens."""
    film = yaml.safe_load(path.read_text(encoding="utf-8"))
    (work / "tts").mkdir(parents=True, exist_ok=True)
    jobs = {}
    for i, sc in enumerate(film["scenes"]):
        sc["i"], last = i, "wide"
        for b in sc["beats"]:
            last = b["cam"] = b.get("cam", last)
            b.setdefault("who", "narrator")
            if b.get("say"):
                v = film["cast"][b["who"]]
                job = (b["say"], v["voice"], f"{v.get('rate', 0):+d}%", f"{v.get('pitch', 0):+d}Hz")
                b["wav"] = str(work / "tts" / (hashlib.sha1("|".join(job).encode()).hexdigest()[:16] + ".wav"))
                jobs[b["wav"]] = job
    with ThreadPoolExecutor(2) as pool:
        voiced = dict(zip(jobs, pool.map(lambda kv: _speak(Path(kv[0]), kv[1]), jobs.items())))

    from ytauto.film import art
    start, n_art = 0.0, 0
    for sc in film["scenes"]:
        sc["start"], at = start, sc.get("lead", LEAD)
        sc["actors"] = sc.get("actors") or {}
        ev = {a: [(0.0, dict(s or {}))] for a, s in sc["actors"].items()}
        for b in sc["beats"]:
            b["t0"] = at
            if b.get("wav"):
                b.update(voiced[b["wav"]], mouth=[] if b.get("voice_over") else _mouth(b["wav"]))
                if b.get("emo") and b["who"] in ev:
                    ev[b["who"]].append((at, {"emo": b["emo"]}))
            for a, ch in (b.get("do") or {}).items():
                ev[a].append((at + ch.get("after", 0), ch))
            at += b.get("dur", 0) + b.get("pause", 0) + b.get("hold", 0) + (GAP if b.get("wav") else 0)
            b["t1"] = at
            if b.get("art") and (file := art.find(path, film, sc, b["art"])):
                n_art += 1
                b["art_file"], b["art_n"] = str(file), n_art
                b["art_at"] = b["t0"] + (0.0 if b["who"] not in sc["actors"] else min(1.8, 0.35 * b["dur"]))
        sc["events"] = {a: sorted(e, key=lambda x: x[0]) for a, e in ev.items()}
        sc["dur"] = at + sc.get("tail", TAIL)
        start += sc["dur"]
    film["total"] = start
    return film


# ---------- sound ----------

def _fade(x: np.ndarray, seconds: float) -> np.ndarray:
    f = min(int(seconds * sound.SR), len(x) // 2)
    ramp = np.linspace(0, 1, f, dtype=np.float32).reshape((-1,) + (1,) * (x.ndim - 1))
    x[:f] *= ramp
    x[-f:] *= ramp[::-1]
    return x


def mix_audio(film: dict, out: Path) -> None:
    SR = sound.SR
    n = int(film["total"] * SR) + SR
    voice, fx, bed = np.zeros(n, np.float32), np.zeros(n, np.float32), np.zeros((n, 2), np.float32)
    cues: list[list] = []                                    # scenes in a row with the same music share one piece
    for sc in film["scenes"]:
        s0 = sc["start"]
        if cues and cues[-1][0] == sc["music"]:
            cues[-1][2] = s0 + sc["dur"]
        else:
            cues.append([sc["music"], s0, s0 + sc["dur"]])
        if sc.get("amb"):
            sound.add(fx, _fade(sound.ambience(sc["amb"], sc["dur"]), 0.5), s0, 1)
        if sc.get("trans") in ("slide", "zoom"):
            sound.add(fx, sound.sfx("whoosh"), s0, 0.25)
        for b in sc["beats"]:
            at = s0 + b["t0"]
            if b.get("wav"):                                  # every line at the same loudness
                x = read_wav(Path(b["wav"]))
                sound.add(voice, x / (np.sqrt((x[np.abs(x) > 0.01] ** 2).mean()) + 1e-6) * 0.13, at, 1)
            for name, d, g in b.get("sfx", []):
                sound.add(fx, sound.sfx(name), at + d, g)
            for f in b.get("flash", []):
                sound.add(fx, sound.sfx("thunder"), at + f + 0.15, 0.6)
        for a in sc["events"]:                                # footsteps
            kind, prev = film["cast"][a]["kind"], 0
            for k in range(int(sc["dur"] * 30)):
                q = actor_state(sc, a, kind, k / 30).get("step")
                if q and q != prev:
                    sound.add(fx, sound.sfx("step"), s0 + k / 30, 0.13)
                prev = q or 0
    for i, (mood, a, b) in enumerate(cues):
        m = _fade(sound.music(mood, b - a + 2.0, seed=i), 2.0)
        s = int(a * SR)
        bed[s:s + len(m)] += m[:n - s]
    win = int(SR * 0.4)                                        # the music steps back under speech
    c, idx = np.concatenate([[0], np.cumsum(np.abs(voice), dtype=np.float64)]), np.arange(n)
    env = np.clip((c[np.clip(idx + win, 0, n)] - c[np.clip(idx - win, 0, n)]) / (2 * win) * 30, 0, 1).astype(np.float32)
    mix = np.tanh((bed * (0.20 - 0.125 * env)[:, None] + (voice + fx * 0.8)[:, None]) * 1.1)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((mix * 32000).astype(np.int16).tobytes())


# ---------- captions ----------

def _ts(t: float) -> str:
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _phrases(text: str) -> list[list[int]]:
    """Word numbers grouped into caption phrases, split at punctuation."""
    toks, out, cur = text.split(), [], []
    for k, w in enumerate(toks):
        cur.append(k)
        if len(cur) >= 8 or w[-1] in "।?!" or (w[-1] in ",." and len(cur) >= 3):
            out.append(cur)
            cur = []
    if cur:
        if out and len(cur) < 2:
            out[-1] += cur
        else:
            out.append(cur)
    return out


def write_captions(film: dict, path: Path, font: str) -> None:
    style = "Style: {},{},{},{},&H00FFFFFF,{},&H80000000,-1,0,0,0,100,100,0,0,1,{},{},{},160,160,52,1"
    head = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "", "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
            "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            style.format("Say", font, 68, "&H00FFFFFF", "&H00201018", 4.5, 2, 2),
            style.format("Nar", font, 68, "&H00B4ECFF", "&H00201018", 4.5, 2, 2),
            style.format("Title", font, 168, "&H0060D8FF", "&H00301830", 9, 6, 5),
            style.format("Sub", font, 62, "&H00FFFFFF", "&H00301830", 5, 3, 5),
            "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    ev = []
    for sc in film["scenes"]:
        for b in sc["beats"]:
            at = sc["start"] + b["t0"]
            if b.get("title"):
                end = sc["start"] + sc["dur"] - 0.2
                ev.append((at, end, "Title", "{\\pos(960,430)\\fad(700,400)\\fscx86\\fscy86\\t(0,2500,\\fscx100\\fscy100)}" + b["title"]))
                ev.append((at + 0.6, end, "Sub", "{\\pos(960,590)\\fad(700,400)}" + b.get("subtitle", "")))
            if not b.get("wav"):
                continue
            toks, starts = b["say"].split(), b["words"] or [0.0]
            groups = _phrases(b["say"])
            begin = [at + starts[min(g[0] * len(starts) // len(toks), len(starts) - 1)] for g in groups] + [at + b["dur"] + 0.2]
            for g, a, e in zip(groups, begin, begin[1:]):
                ev.append((a, e, "Nar" if b["who"] == "narrator" else "Say", "{\\fad(80,60)}" + " ".join(toks[k] for k in g)))
    path.write_text("\n".join(head + [f"Dialogue: 0,{_ts(a)},{_ts(e)},{s},,0,0,0,,{x}" for a, e, s, x in ev]) + "\n", encoding="utf-8")


# ---------- rendering ----------

def render_chunk(job) -> None:
    film, f0, f1, out = job
    surf, tmp = skia.Surface(W, H), skia.Surface(W, H)
    cv = surf.getCanvas()
    proc = subprocess.Popen([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra",
                             "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12",
                             "-pix_fmt", "yuv420p", out], stdin=subprocess.PIPE)
    for f in range(f0, f1):
        draw_frame(cv, film, f / FPS, tmp)
        proc.stdin.write(surf.toarray(colorType=skia.kBGRA_8888_ColorType).tobytes())
    proc.stdin.close()
    if proc.wait():
        raise RuntimeError("ffmpeg failed")


def make_film(script: Path, workers: int = 3, out: Path | None = None) -> Path:
    out = out or DATA_DIR / "films" / script.name.split(".")[0]
    work, t0 = out / "_work", clock.time()
    film = load_film(script, work)
    frames, step = int(film["total"] * FPS), FPS * 10
    print(f"'{film['title']}': {len(film['scenes'])} scenes, {film['total'] / 60:.1f} min, {frames} frames", flush=True)
    mix_audio(film, work / "mix.wav")
    font, files = caption_font()
    (work / "fonts").mkdir(exist_ok=True)
    for f in files:
        shutil.copy2(f, work / "fonts" / f.name)
    write_captions(film, work / "captions.ass", font)
    print(f"  voices, music and captions ready ({clock.time() - t0:.0f}s); drawing with {workers} workers", flush=True)
    jobs = [(film, f, min(f + step, frames), str(work / f"chunk{f // step:03d}.mp4")) for f in range(0, frames, step)]
    with ProcessPoolExecutor(workers) as pool:
        for k, _ in enumerate(pool.map(render_chunk, jobs), 1):
            print(f"  {k}/{len(jobs)} ({clock.time() - t0:.0f}s)", flush=True)
    (work / "chunks.txt").write_text("".join(f"file '{Path(j[3]).name}'\n" for j in jobs), encoding="utf-8")
    mp4 = out / f"{out.name}.mp4"
    subprocess.run([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "chunks.txt",
                    "-i", "mix.wav", "-vf", "subtitles=captions.ass:fontsdir=fonts", "-c:v", "libx264", "-preset", "fast",
                    "-crf", "19", "-pix_fmt", "yuv420p", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-c:a", "aac",
                    "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(mp4.resolve())], cwd=work, check=True)
    for j in jobs:
        Path(j[3]).unlink()
    print(f"done in {(clock.time() - t0) / 60:.1f} min: {mp4}", flush=True)
    return mp4
