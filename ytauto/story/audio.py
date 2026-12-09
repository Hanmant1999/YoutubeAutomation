"""Voices for each character, plus copyright-free background music and sound effects.

edge-tts has only one male and one female neural voice per Indian language, so characters
are told apart by pitch and speed (child = higher and quicker, elderly = lower and slower).

Music is synthesised here (no licence questions). To use your own tracks instead, put
royalty-free files in assets/music/ named after a mood (e.g. assets/music/mystery-1.mp3).
"""
import subprocess
import wave
from pathlib import Path

import numpy as np

from ytauto.config import ROOT
from ytauto.media import ffmpeg_exe
from ytauto.story.screenplay import LANGUAGES

SR = 44100
MUSIC_DIR = ROOT / "assets" / "music"

_AGE = {"child": (28, 8), "young": (6, 4), "adult": (0, 0), "old": (-14, -10)}  # (pitch Hz, rate %)
_SPREAD = [0, -9, 9, -16, 16, -4]  # separates same-gender, same-age characters


def cast_voices(sp: dict, language: str) -> dict[str, dict]:
    """speaker id -> {voice, pitch, rate}. The narrator uses the voice least used by characters."""
    base = LANGUAGES[language]["voices"]
    cast, used = {}, {"male": 0, "female": 0}
    for c in sp["characters"]:
        g = c["gender"]
        p, r = _AGE[c["age"]]
        p += _SPREAD[used[g] % len(_SPREAD)]
        used[g] += 1
        cast[c["id"]] = {"voice": base[g], "pitch": p, "rate": r}
    g = "female" if used["male"] > used["female"] else "male"
    cast["narrator"] = {"voice": base[g], "pitch": -4 if g == "male" else -2, "rate": 0}
    return cast


def fmt_pitch(hz: int) -> str:
    return f"{hz:+d}Hz"


def fmt_rate(pct: int) -> str:
    return f"{pct:+d}%"


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        if w.getnchannels() == 2:
            data = data.reshape(-1, 2).mean(axis=1)
    return data


def write_wav(path: Path, data: np.ndarray) -> None:
    pcm = (np.clip(data, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


# ---------- music ----------
_PROGRESSIONS = {  # semitone roots relative to A2 (110 Hz) + minor/major flag
    "mystery": [(0, "m"), (-4, "M"), (-2, "M"), (-5, "m")],
    "horror": [(0, "m"), (1, "M"), (0, "m"), (6, "m")],
    "tense": [(0, "m"), (0, "m"), (1, "M"), (-2, "M")],
    "emotional": [(3, "M"), (-2, "M"), (0, "m"), (-4, "M")],
    "happy": [(3, "M"), (8, "M"), (10, "M"), (8, "M")],
    "funny": [(3, "M"), (5, "m"), (8, "M"), (10, "M")],
    "adventure": [(0, "m"), (-4, "M"), (-2, "M"), (3, "M")],
    "inspiring": [(3, "M"), (10, "M"), (0, "m"), (8, "M")],
}


def _note(freq: float, n: int, t: np.ndarray) -> np.ndarray:
    # soft pad: a few detuned harmonics
    out = np.zeros(n, dtype=np.float32)
    for mult, amp in ((1, 1.0), (2, 0.35), (3, 0.12)):
        for det in (-0.6, 0.6):
            out += amp * np.sin(2 * np.pi * (freq * mult + det) * t)
    return out


def synth_music(mood: str, seconds: float) -> np.ndarray:
    prog = _PROGRESSIONS.get(mood, _PROGRESSIONS["emotional"])
    chord_s = 4.0
    n_chord = int(SR * chord_s)
    t = np.arange(n_chord) / SR
    env = np.minimum(1, np.minimum(t / 1.2, (chord_s - t) / 1.2)).astype(np.float32)
    chords = []
    for root, kind in prog:
        f0 = 110 * 2 ** (root / 12)
        third = 4 if kind == "M" else 3
        tone = sum(_note(f0 * 2 ** (iv / 12), n_chord, t) for iv in (0, third, 7, 12))
        tone += 0.6 * np.sin(2 * np.pi * f0 / 2 * t)  # bass
        if mood in ("tense", "horror", "adventure", "mystery"):
            pulse = (np.sin(2 * np.pi * (2.0 if mood != "mystery" else 1.0) * t) > 0.6).astype(np.float32)
            tone += 0.5 * pulse * np.sin(2 * np.pi * f0 / 2 * t)
        if mood in ("happy", "funny", "inspiring"):
            pluck_t = np.mod(t, 0.5)
            tone += 0.5 * np.exp(-pluck_t * 9) * np.sin(2 * np.pi * f0 * 4 * 2 ** (7 / 12) * t)
        chords.append(tone * env)
    loop = np.concatenate(chords)
    reps = int(np.ceil(seconds * SR / len(loop))) + 1
    music = np.tile(loop, reps)[: int(seconds * SR)]
    music /= np.max(np.abs(music)) + 1e-6
    fade = int(SR * 1.5)
    music[-fade:] *= np.linspace(1, 0, fade)
    return music.astype(np.float32)


def load_music(mood: str, seconds: float) -> np.ndarray:
    files = sorted(MUSIC_DIR.glob(f"{mood}*")) if MUSIC_DIR.exists() else []
    if files:
        tmp = MUSIC_DIR / ".decoded.wav"
        subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(files[0]), "-ac", "1",
                        "-ar", str(SR), str(tmp)], check=True)
        data = read_wav(tmp)
        tmp.unlink(missing_ok=True)
        data = np.tile(data, int(np.ceil(seconds * SR / max(len(data), 1))) + 1)[: int(seconds * SR)]
        data /= np.max(np.abs(data)) + 1e-6
        return data
    return synth_music(mood, seconds)


# ---------- sound effects ----------

def _noise(n: int, seed: int = 0) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal(n).astype(np.float32)


def sfx(kind: str) -> np.ndarray:
    if kind == "whoosh":  # scene change
        n = int(SR * 0.45)
        t = np.arange(n) / SR
        x = _noise(n, 1)
        # crude moving low-pass: running mean with changing window
        out = np.convolve(x, np.ones(24) / 24, mode="same") * np.sin(np.pi * t / t[-1]) ** 2
        return 0.9 * out / (np.max(np.abs(out)) + 1e-6)
    if kind == "hit":  # shock / reveal
        n = int(SR * 0.9)
        t = np.arange(n) / SR
        boom = np.sin(2 * np.pi * (70 - 30 * t) * t) * np.exp(-t * 4)
        crack = _noise(n, 2) * np.exp(-t * 30) * 0.5
        return (boom + crack).astype(np.float32)
    if kind == "riser":  # before the cliffhanger
        n = int(SR * 1.6)
        t = np.arange(n) / SR
        tone = np.sin(2 * np.pi * (200 * t + 300 * t ** 2)) * (t / t[-1]) ** 2
        return (0.6 * tone + 0.15 * _noise(n, 3) * (t / t[-1]) ** 3).astype(np.float32)
    if kind == "ding":  # happy moment
        n = int(SR * 0.8)
        t = np.arange(n) / SR
        return (np.sin(2 * np.pi * 1318 * t) * np.exp(-t * 6) * 0.6).astype(np.float32)
    raise ValueError(kind)


def mix(voice: np.ndarray, music: np.ndarray, effects: list[tuple[float, str, float]]) -> np.ndarray:
    """voice at full level, music low and ducked under speech, effects at given (time, kind, gain)."""
    n = len(voice)
    music = np.resize(music, n)
    # ducking: music drops further while someone is speaking
    win = int(SR * 0.25)
    csum = np.concatenate([[0.0], np.cumsum(np.abs(voice), dtype=np.float64)])
    idx = np.arange(n)
    lo, hi = np.clip(idx - win // 2, 0, n), np.clip(idx + win // 2, 0, n)
    env = ((csum[hi] - csum[lo]) / win).astype(np.float32)  # moving average, O(n)
    speaking = np.clip(env * 25, 0, 1)
    out = voice + music * (0.11 - 0.06 * speaking)
    for at, kind, gain in effects:
        fx = sfx(kind) * gain
        i = int(at * SR)
        if i >= n:
            continue
        j = min(n, i + len(fx))
        out[i:j] += fx[: j - i]
    peak = np.max(np.abs(out))
    return out / peak * 0.95 if peak > 0.95 else out
