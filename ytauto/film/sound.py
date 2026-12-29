"""Music, ambience and effects for films, synthesised with numpy (no licences, no downloads).
Melodies use two Indian pentatonic scales: Bhoopali (bright) and Shivranjani (longing)."""
import numpy as np

SR = 44100
ROOT = 146.83  # D3
BHOOPALI, SHIVRANJANI = [0, 2, 4, 7, 9], [0, 2, 3, 7, 9]

MOODS = {  # scale, beats per minute, pluck, flute, pad, chord roots (semitones)
    "warm": (BHOOPALI, 92, 0.85, 0.35, 0.30, [0, 0, -5, -5]),
    "lonely": (SHIVRANJANI, 56, 0.35, 0.65, 0.45, [0, -5, 0, -3]),
    "tense": (SHIVRANJANI, 66, 0.12, 0.0, 0.8, [0, 0, 1, 0]),
    "tender": (SHIVRANJANI, 62, 0.75, 0.6, 0.5, [0, -5, -3, -5]),
    "hope": (BHOOPALI, 74, 0.8, 0.6, 0.45, [0, -5, -3, -5]),
    "joy": (BHOOPALI, 100, 0.95, 0.7, 0.45, [0, -5, -3, -5]),
}


def _conv(x, h):
    n = 1 << int(np.ceil(np.log2(len(x) + len(h))))
    return np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(h, n), n)[:len(x)].astype(np.float32)


def _smooth(x, k):
    """Running average (a cheap low-pass), rescaled to keep its loudness."""
    c = np.concatenate([[0.0], np.cumsum(x, dtype=np.float64)])
    y = (c[k:] - c[:-k]) / np.sqrt(k)
    return np.pad(y, (k // 2, len(x) - len(y) - k // 2)).astype(np.float32)


def _reverb(x, seconds=2.2, wet=0.3, seed=0):
    n = int(SR * seconds)
    h = _smooth(np.random.default_rng(seed).standard_normal(n) * np.exp(-np.arange(n) / SR * 3.2), 6)
    h /= np.sqrt((h ** 2).sum())
    return x * (1 - wet) + _conv(x, h) * wet


def _pluck(f, seconds=1.8):
    """Soft plucked string: decaying harmonics, higher ones die first."""
    t = np.arange(int(SR * seconds)) / SR
    x = sum(np.sin(2 * np.pi * f * k * (1 + 0.0004 * k * k) * t) * np.exp(-t * (1.6 + 1.5 * k)) / k ** 1.25 for k in range(1, 8))
    return (x * np.minimum(t / 0.004, 1)).astype(np.float32)


def _flute(f, seconds):
    t = np.arange(int(SR * seconds)) / SR
    vib = 1 + 0.006 * np.sin(2 * np.pi * 5.1 * t) * np.minimum(t / 0.5, 1)
    ph = 2 * np.pi * np.cumsum(f * vib) / SR
    env = np.minimum(t / 0.14, 1) * np.minimum((seconds - t) / 0.25, 1)
    breath = _smooth(np.random.default_rng(int(f)).standard_normal(len(t)), 10) * 0.011
    return ((np.sin(ph) + 0.24 * np.sin(2 * ph) + 0.07 * np.sin(3 * ph) + breath) * np.clip(env, 0, 1)).astype(np.float32)


def add(buf, x, at, g):
    i = int(at * SR)
    if 0 <= i < len(buf):
        j = min(len(buf), i + len(x))
        buf[i:j] += (x[:j - i] * g).astype(np.float32)


def music(mood: str, seconds: float, seed: int = 0) -> np.ndarray:
    """(n, 2) stereo."""
    scale, bpm, gp, gf, gpad, roots = MOODS[mood]
    rng, n = np.random.default_rng(seed + 11), int(SR * seconds)
    beat = 60 / bpm

    def hz(st):
        return ROOT * 2 ** (st / 12)
    pl, fl, pad = (np.zeros(n + SR * 4, np.float32) for _ in range(3))
    bar, deg = 4 * beat, 7
    for b in range(int(seconds / bar) + 1):
        root, at = roots[(b // 2) % len(roots)], b * bar
        tt = np.arange(int((bar + 1) * SR)) / SR
        env = np.minimum(tt, 1) * np.clip(bar + 1 - tt, 0, 1)
        for iv, g in ((-12, 0.9), (0, 0.6), (7, 0.45), (12, 0.22)):
            f = hz(root + iv)
            add(pad, env * (np.sin(2 * np.pi * f * (tt + at)) + np.sin(2 * np.pi * (f + 0.5) * (tt + at))), at, g)
        if mood == "tense":                                     # heartbeat
            th = np.arange(int(SR * 0.3)) / SR
            for k in (0, 0.28, 2, 2.28):
                add(pad, np.sin(2 * np.pi * 52 * th) * np.exp(-th * 14), at + k * beat, 2.6)
            continue
        for k in np.arange(0, 4, 2 if mood == "lonely" else 0.5):   # broken chord
            iv = [0, 7, 12, 7, 14 if scale is BHOOPALI else 12, 7, 12, 7][int(k / 0.5) % 8]
            if rng.random() < 0.88:
                add(pl, _pluck(hz(root + iv)), at + k * beat, 0.34 if k % 1 else 0.5)
        k = 0.0
        while k < 4 and (b % 4 != 3 or k < 2):                  # melody wanders in small steps, rests every 4th bar
            ln = float(rng.choice([0.5, 1, 1, 1.5, 2] if bpm > 70 else [1, 2, 2, 3]))
            deg = int(np.clip(deg + rng.choice([-2, -1, -1, 1, 1, 2]), 4, 12))
            if k == 0 and b % 4 == 0:
                deg = 7 if b % 8 else 5
            f = hz(scale[deg % 5] + 12 * (deg // 5))
            if b % 8 < 4:
                add(pl, _pluck(f, 2.2), at + k * beat, 0.8)
            else:
                add(fl, _flute(f, min(ln * beat + 0.12, 4)), at + k * beat, 0.5)
            k += ln
    out = np.stack([_reverb(pl * gp + fl * gf + pad * gpad * 0.22, seed=s, wet=0.36)[:n] for s in (1, 2)], 1)
    return out / (np.abs(out).max() + 1e-6)


def ambience(kind: str, seconds: float) -> np.ndarray:
    n, rng = int(SR * seconds), np.random.default_rng(len(kind))
    t = np.arange(n) / SR
    noise = rng.standard_normal(n).astype(np.float32)
    if kind in ("rain", "rain_inside"):
        x = _smooth(noise, 3 if kind == "rain" else 22) * (0.075 + 0.015 * np.sin(t * 0.7)) + _smooth(noise, 160) * 0.03
    elif kind == "wind":
        x = _smooth(noise, 60) * (0.05 + 0.04 * np.sin(t * 0.8) * np.sin(t * 0.31))
    elif kind == "birds":
        x = _smooth(noise, 80) * 0.008
        tt = np.arange(int(SR * 0.09)) / SR
        for at in np.cumsum(rng.uniform(0.5, 2.2, int(seconds))):
            for j in range(rng.integers(2, 5)):
                add(x, np.sin(2 * np.pi * (rng.uniform(2600, 3900) * tt + 5000 * tt ** 2)) * np.sin(np.pi * tt / 0.09), at + j * 0.13, 0.03)
    elif kind == "crickets":
        chirp = (np.sin(2 * np.pi * 19 * t) > 0) * (np.sin(2 * np.pi * 0.9 * t) > 0.1)
        x = _smooth(noise, 120) * 0.006 + 0.012 * np.sin(2 * np.pi * 4300 * t) * chirp
    elif kind == "room":
        x = _smooth(noise, 100) * 0.008
        tt = np.arange(int(SR * 0.03)) / SR
        for at in np.arange(0.5, seconds, 1.0):                   # clock
            add(x, np.sin(2 * np.pi * 1900 * tt) * np.exp(-tt * 190), at, 0.06)
    else:
        raise ValueError(kind)
    return np.asarray(x, np.float32)


def sfx(kind: str) -> np.ndarray:
    rng = np.random.default_rng(3)

    def tt(s):
        return np.arange(int(SR * s)) / SR

    def nz(t, k=1):
        return _smooth(rng.standard_normal(len(t)), k)
    if kind == "thunder":
        t = tt(3.2)
        x = nz(t, 140) * np.exp(-t * 1.2) * (1 + 0.6 * np.sin(t * 9)) + nz(t, 5) * np.exp(-t * 12) * 0.5
    elif kind == "knock":
        x, t = np.zeros(int(SR * 0.9), np.float32), tt(0.16)
        for k in (0, 0.22, 0.44):
            add(x, np.sin(2 * np.pi * 165 * t) * np.exp(-t * 32) + nz(t, 8) * np.exp(-t * 70) * 0.4, k, 1)
    elif kind == "step":
        t = tt(0.12)
        x = nz(t, 24) * np.exp(-t * 40)
    elif kind == "paper":
        t = tt(0.5)
        x = nz(t, 2) * np.abs(np.sin(t * 34)) * np.exp(-t * 5) * 0.5
    elif kind == "whoosh":
        t = tt(0.6)
        x = nz(t, 20) * np.sin(np.pi * t / 0.6) ** 2
    elif kind == "chime":
        x = np.zeros(int(SR * 2.8), np.float32)
        for s, d in ((0, 0), (4, 0.12), (7, 0.24), (12, 0.36)):
            t = tt(2.4)
            add(x, np.sin(2 * np.pi * ROOT * 2 ** (s / 12) * 4 * t) * np.exp(-t * 2.6), d, 1)
    elif kind == "boom":
        t = tt(1.6)
        x = np.sin(2 * np.pi * (58 - 12 * t) * t) * np.exp(-t * 2.6)
    elif kind == "latch":
        t = tt(0.25)
        x = np.sin(2 * np.pi * 900 * t) * np.exp(-t * 50) + nz(t, 4) * np.exp(-t * 60) * 0.6
    else:
        raise ValueError(kind)
    x = np.asarray(x, np.float32)
    return x / (np.abs(x).max() + 1e-6)
