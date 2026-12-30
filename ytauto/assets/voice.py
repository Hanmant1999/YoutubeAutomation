"""Free neural TTS via edge-tts, with per-word timings for captions.

edge-tts is unofficial (it uses Microsoft Edge's read-aloud service) and could stop working;
keep this module the only place that depends on it so it can be swapped (Kokoro, Piper, own voice).
Hindi voices: hi-IN-MadhurNeural (male), hi-IN-SwaraNeural (female).
"""
import asyncio
import subprocess
import time
import wave
from dataclasses import dataclass
from pathlib import Path

import edge_tts

from ytauto.media import ffmpeg_exe

DEFAULT_VOICE = "hi-IN-MadhurNeural"
SAMPLE_RATE = 44100
PAUSES = (3, 8, 20, 40, 60)     # seconds between tries: the free service drops about one request in five on bad days


@dataclass
class Word:
    start: float  # seconds
    end: float
    text: str


async def _synth(text: str, voice: str, rate: str, pitch: str, mp3: Path) -> list[Word]:
    comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, boundary="WordBoundary")
    words: list[Word] = []
    with open(mp3, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 1e7
                words.append(Word(start, start + chunk["duration"] / 1e7, chunk["text"]))
    return words


def synthesize(text: str, out_wav: Path, voice: str = DEFAULT_VOICE, rate: str = "+15%",
               pitch: str = "+0Hz") -> tuple[float, list[Word]]:
    """Speak `text` into a mono WAV. Returns (duration_seconds, word timings)."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    mp3 = out_wav.with_suffix(".mp3")
    for wait in (*PAUSES, None):
        try:
            words = asyncio.run(asyncio.wait_for(_synth(text, voice, rate, pitch, mp3), 90))
            break
        except Exception as e:  # noqa: BLE001 (dropped connection, no audio, hanging: all pass after a while)
            if wait is None or not text.strip():
                raise
            print(f"  ! voice service: {type(e).__name__}, again in {wait} s", flush=True)
            time.sleep(wait)
    subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(mp3), "-ac", "1", "-ar", str(SAMPLE_RATE),
                    str(out_wav)], check=True)
    mp3.unlink(missing_ok=True)
    with wave.open(str(out_wav)) as w:
        duration = w.getnframes() / w.getframerate()
    return duration, words
