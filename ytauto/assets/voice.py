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
# Seconds between tries. Measured on GitHub on 30 Dec 2026: the male Hindi voice answered only 7 of 36 requests (the female one all 36),
# at random and on every machine, so many tries a few seconds apart get through where a few long waits do not.
PAUSES = (3,) * 24 + (20,) * 5
# Measured on GitHub on 30 Dec 2026: Madhur 22 of 30 (7 of 36 that morning), Brian 30 of 30. Brian is a man who speaks Hindi too, a little
# faster and quieter than Madhur: rate and volume are evened out below.
STANDIN = {"hi-IN-MadhurNeural": "en-US-BrianMultilingualNeural"}
STANDIN_RATE, STANDIN_VOLUME = -7, 1.28
TRIES_BEFORE_STANDIN = 6
_down: set[str] = set()                                    # voices given up for the rest of this run


class VoiceDown(RuntimeError):
    """The voice does not answer now; from here on speaker() gives its stand-in."""


def speaker(voice: str) -> str:
    """The voice to use now: the wanted one, or its stand-in if it stopped answering in this run."""
    return STANDIN.get(voice, voice) if voice in _down else voice


def whole(speak):
    """Runs speak(), which voices one whole video and asks speaker() for its voices. If a voice stops answering midway, the video
    is voiced again from its first line, so that nobody changes their voice in the middle."""
    while True:
        try:
            return speak()
        except VoiceDown as e:                             # each voice can go down only once, so this ends
            print(f"  ! {e}", flush=True)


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
               pitch: str = "+0Hz", patient: bool = False) -> tuple[float, list[Word]]:
    """Speak `text` into a mono WAV. Returns (duration_seconds, word timings).

    A voice with a stand-in raises VoiceDown after a few failed tries (see whole()). patient=True (films, where a character must keep
    their voice): many more tries, and only this one line is spoken by the stand-in if all fail.
    """
    pauses = PAUSES if patient or voice not in STANDIN else PAUSES[:TRIES_BEFORE_STANDIN - 1]
    stand_in = voice in STANDIN.values()
    said_rate = f"{int(rate.rstrip('%')) + STANDIN_RATE:+d}%" if stand_in else rate
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    mp3 = out_wav.with_suffix(".mp3")
    for wait in (*pauses, None):
        try:
            words = asyncio.run(asyncio.wait_for(_synth(text, voice, said_rate, pitch, mp3), 90))
            break
        except Exception as e:  # noqa: BLE001 (dropped connection, no audio, hanging: all pass after a while)
            if not text.strip():
                raise
            if wait is None:
                if voice not in STANDIN:
                    raise
                if patient:
                    print(f"  ! {voice} does not answer: this line is spoken by {STANDIN[voice]}", flush=True)
                    return synthesize(text, out_wav, STANDIN[voice], rate, pitch)
                _down.add(voice)
                raise VoiceDown(f"{voice} does not answer: the whole video is voiced by {STANDIN[voice]}") from e
            print(f"  ! voice service: {type(e).__name__}, again in {wait} s", flush=True)
            time.sleep(wait)
    subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(mp3), *(["-af", f"volume={STANDIN_VOLUME},alimiter=limit=0.95:level=0"] if stand_in else []), "-ac", "1", "-ar", str(SAMPLE_RATE),
                    str(out_wav)], check=True)
    mp3.unlink(missing_ok=True)
    with wave.open(str(out_wav)) as w:
        duration = w.getnframes() / w.getframerate()
    return duration, words
