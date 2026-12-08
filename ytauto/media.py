"""Locate the ffmpeg binary: system install if present, else the one bundled with imageio-ffmpeg."""
import shutil
from functools import cache


@cache
def ffmpeg_exe() -> str:
    system = shutil.which("ffmpeg")
    if system:
        return system
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()
