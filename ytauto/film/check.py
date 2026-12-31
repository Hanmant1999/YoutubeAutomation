"""Watches a finished film before the owner is told about it: length, sound, black or frozen stretches, and a look at 30 frames."""
import re
import subprocess
from pathlib import Path

from ytauto.media import ffmpeg_exe


def check_film(mp4: Path, minutes: float, out: Path) -> bool:
    """Writes check.txt and frames.jpg into out; True = nothing wrong found."""
    out.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([ffmpeg_exe(), "-nostdin", "-hide_banner", "-nostats", "-i", str(mp4), "-vf", "scale=480:-2,blackdetect=d=2,freezedetect=d=8",
                        "-af", "silencedetect=n=-50dB:d=5,ebur128=framelog=quiet", "-f", "null", "-"], capture_output=True, text=True, errors="replace").stderr
    h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r).groups()
    total = int(h) * 3600 + int(m) * 60 + float(s)
    loud = re.findall(r"I:\s+(-?[\d.]+) LUFS", r)
    bad, notes = [], [f"length {total / 60:.1f} minutes", f"loudness {loud[-1] if loud else '?'} LUFS"]
    if minutes and total < 0.8 * minutes * 60:
        bad.append(f"shorter than asked ({minutes:g} minutes)")
    if "Audio:" not in r:
        bad.append("no sound")
    if loud and not -20 < float(loud[-1]) < -10:
        bad.append("too quiet or too loud")
    for word, name in (("black_start", "black picture"), ("freeze_start", "frozen picture"), ("silence_start", "silence")):
        at = [float(x) for x in re.findall(word + r"[:=] ?(-?[\d.]+)", r)]
        at = [t for t in at if 1 < t < total - 10]
        if at:
            bad.append(f"{name} at " + ", ".join(f"{int(t) // 60}:{int(t) % 60:02d}" for t in at[:8]))
    if re.search(r"Error while decoding|Invalid data found|corrupt", r):
        bad.append("damaged video data")
    frames = out / "frames.jpg"
    shots = []
    for i in range(30):                                              # seeking is much faster than decoding everything again
        f = out / f"f{i:02d}.jpg"
        subprocess.run([ffmpeg_exe(), "-nostdin", "-y", "-loglevel", "error", "-ss", f"{total * (i + 0.5) / 30:.2f}", "-i", str(mp4), "-frames:v", "1",
                        "-vf", "scale=480:-2", str(f)], check=True)
        shots.append(f)
    from PIL import Image
    sheet = Image.new("RGB", (5 * 480, 6 * 270))
    for i, f in enumerate(shots):
        with Image.open(f) as im:
            sheet.paste(im, (i % 5 * 480, i // 5 * 270))
        f.unlink()
    sheet.save(frames, quality=82)
    try:
        from ytauto.story.gemini import generate_json
        v = generate_json("""These are 30 frames, in order, of a cartoon film. Look only for clear picture faults a viewer would notice: a character torn apart or missing a
body part, a person standing in the air or inside furniture, text cut off, an empty scene. Style and story do not matter.
Return ONLY JSON: {"faults": [{"frame": 1, "what": "short"}]}, an empty list if there are none.""", temperature=0.1, images=[frames.read_bytes()], expect="faults")
        faults = v.get("faults") or []
        notes += [f"frame {x.get('frame')}: {x.get('what')}" for x in faults[:8]]
        if len(faults) >= 5:
            bad.append(f"picture faults in {len(faults)} of 30 frames")
    except Exception as e:  # noqa: BLE001
        notes.append(f"the frames were not looked at ({type(e).__name__})")
    (out / "check.txt").write_text(("NEEDS A LOOK: " + "; ".join(bad) if bad else "CHECK PASSED") + "\n" + "\n".join("- " + n for n in notes) + "\n", encoding="utf-8", newline="\n")
    print((out / "check.txt").read_text(encoding="utf-8"))
    return not bad
