"""One-off: the same Hindi words drawn in several ways on this machine."""
import shutil
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont, features

from ytauto.film.film import caption_font

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
font, files = caption_font()
(out / "fonts").mkdir(exist_ok=True)
for f in files:
    shutil.copy2(f, out / "fonts" / f.name)
T = "बिटिया विनती किताब हिम्मत स्थिति क्यों"
log = [font, *map(str, files), f"raqm {features.check('raqm')}"]


def ass(name, exe, extra="", bold=-1):
    (out / f"{name}.ass").write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1300
PlayResY: 130
{extra}
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: T,{font},76,&H00FFFFFF,&H00201018,&H80000000,{bold},1,4,2,5,10,10,10,1
[Events]
Format: Layer, Start, End, Style, Text
Dialogue: 0,0:00:00.00,0:00:09.00,T,{T}
""", encoding="utf-8")
    r = subprocess.run([exe, "-y", "-hide_banner", "-f", "lavfi", "-i", "color=c=0x406080:s=1300x130:d=1", "-vf", f"subtitles={name}.ass:fontsdir=fonts", "-frames:v", "1", f"{name}.png"],
                       cwd=out, capture_output=True, text=True)
    log.append(f"{name}: {r.returncode} " + " | ".join(x for x in r.stderr.splitlines() if "ass" in x.lower() or "font" in x.lower())[:900])


apt, own = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe(), imageio_ffmpeg.get_ffmpeg_exe()
ass("1_system", apt)
ass("2_system_lang", apt, "Language: hi")
ass("3_system_regular", apt, bold=0)
ass("4_imageio", own)
im = Image.new("RGB", (1300, 130), (64, 96, 128))
try:
    ImageDraw.Draw(im).text((20, 10), T, font=ImageFont.truetype(str(files[-1]), 60, layout_engine=ImageFont.Layout.RAQM), fill="white")
except Exception as e:  # noqa: BLE001
    log.append(f"raqm failed {e}")
im.save(out / "5_raqm.png")
rows = [p for p in sorted(out.glob("[1-5]_*.png"))]
s = Image.new("RGB", (1300, 130 * len(rows)))
for i, p in enumerate(rows):
    s.paste(Image.open(p).convert("RGB"), (0, 130 * i))
    ImageDraw.Draw(s).text((4, 130 * i + 2), p.stem, fill="yellow")
s.save(out / "all.png")
(out / "log.txt").write_text("\n".join(log), encoding="utf-8")
print("\n".join(log))
