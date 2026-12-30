"""Turn (frame image + narration + word timings) segments into a finished MP4 with ffmpeg.

- each frame gets a slow Ken Burns zoom so the video never looks static
- narration segments are joined with short pauses
- word-by-word captions (current word highlighted) are burned in via libass
"""
import shutil
import subprocess
import wave
from dataclasses import dataclass, field
from pathlib import Path

from ytauto.assets.voice import SAMPLE_RATE, Word
from ytauto.media import ffmpeg_exe
from ytauto.runtime import caption_font

FPS = 30
PAUSE_S = 0.2
WORDS_PER_CAPTION = 3


@dataclass
class Segment:
    image: Path
    audio: Path
    duration: float
    words: list[Word] = field(default_factory=list)


def _run(args: list[str], cwd: Path | None = None) -> None:
    subprocess.run([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", *args], check=True, cwd=cwd)


def _concat_audio(segments: list[Segment], out: Path) -> None:
    silence = b"\x00\x00" * int(SAMPLE_RATE * PAUSE_S)
    with wave.open(str(out), "wb") as dst:
        dst.setnchannels(1)
        dst.setsampwidth(2)
        dst.setframerate(SAMPLE_RATE)
        for s in segments:
            with wave.open(str(s.audio)) as src:
                dst.writeframes(src.readframes(src.getnframes()))
            dst.writeframes(silence)


def _ass_time(t: float) -> str:
    cs = int(round(t * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _write_captions(segments: list[Segment], out: Path, width: int, height: int, font: str) -> None:
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,{font},86,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,7,3,2,"
        f"60,60,{int(height * 0.215)},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    offset = 0.0
    for seg in segments:
        words = [w for w in seg.words if w.text.strip()]
        chunks: list[list[Word]] = []
        for w in words:
            if chunks and len(chunks[-1]) < WORDS_PER_CAPTION and w.start - chunks[-1][-1].end < 0.35:
                chunks[-1].append(w)
            else:
                chunks.append([w])
        for k, chunk in enumerate(chunks):
            until = chunks[k + 1][0].start if k + 1 < len(chunks) else seg.duration + PAUSE_S     # never two captions at once
            for i, w in enumerate(chunk):
                start = w.start
                end = chunk[i + 1].start if i + 1 < len(chunk) else min(w.end + 0.25, until)
                text = " ".join(
                    ("{\\c&H15CCFA&}" + x.text.replace("{", "").replace("}", "") + "{\\c&HFFFFFF&}") if j == i
                    else x.text.replace("{", "").replace("}", "")
                    for j, x in enumerate(chunk))
                lines.append(f"Dialogue: 0,{_ass_time(offset + start)},{_ass_time(offset + end)},Cap,,0,0,0,,{text}")
        offset += seg.duration + PAUSE_S
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render(segments: list[Segment], out_mp4: Path, width: int = 1080, height: int = 1920) -> Path:
    work = out_mp4.parent / "_work"
    work.mkdir(parents=True, exist_ok=True)

    # 1. one zooming clip per frame
    clip_list = []
    for i, seg in enumerate(segments):
        dur = seg.duration + PAUSE_S
        frames = max(int(round(dur * FPS)), 1)
        zoom_in = i % 2 == 0  # alternate zoom direction between frames
        z = f"1+0.06*on/{frames}" if zoom_in else f"1.06-0.06*on/{frames}"
        vf = (f"scale={width * 2}:{height * 2},"
              f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={width}x{height}:fps={FPS},"
              "format=yuv420p")
        clip = work / f"clip_{i:02d}.mp4"
        _run(["-loop", "1", "-framerate", str(FPS), "-i", str(seg.image), "-frames:v", str(frames), "-vf", vf,
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(clip)])
        clip_list.append(f"file '{clip.name}'")
    (work / "clips.txt").write_text("\n".join(clip_list) + "\n", encoding="utf-8")

    # 2. narration + captions
    _concat_audio(segments, work / "narration.wav")
    font_name, font_files = caption_font()
    _write_captions(segments, work / "captions.ass", width, height, font_name)
    fonts = work / "fonts"
    fonts.mkdir(exist_ok=True)
    for f in font_files:
        shutil.copy2(f, fonts / f.name)

    # 3. final encode (run inside work/ so filter paths need no Windows escaping)
    _run(["-f", "concat", "-safe", "0", "-i", "clips.txt", "-i", "narration.wav",
          "-vf", "format=yuv420p,subtitles=captions.ass:fontsdir=fonts", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
          "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-shortest",
          "-movflags", "+faststart", str(out_mp4.resolve())], cwd=work)
    return out_mp4
