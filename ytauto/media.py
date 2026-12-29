"""Locate the ffmpeg binary: system install if present, else the one bundled with imageio-ffmpeg."""
import os
import shutil
from functools import cache


@cache
def ffmpeg_exe() -> str:
    # Ubuntu 24.04's ffmpeg (libass 0.17.1) puts Hindi vowel signs on the wrong letter; the packaged one is right
    system = None if os.getenv("YTAUTO_FFMPEG") == "packaged" else shutil.which("ffmpeg")
    if system:
        return system
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()
