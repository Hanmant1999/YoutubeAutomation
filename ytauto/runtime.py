"""Environment helpers so the same code runs on a Windows laptop and a Linux GitHub runner."""
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))  # India has no DST: a fixed offset is exact
IN_CI = os.getenv("CI", "").lower() == "true" or os.getenv("GITHUB_ACTIONS") == "true"


def now_ist() -> datetime:
    return datetime.now(IST)


def today_ist() -> date:
    return now_ist().date()


def retry(fn, *args, attempts: int = 3, wait: float = 5.0, what: str = "request", **kwargs):
    """Call fn with retries and growing waits. Data sites rate-limit cloud IPs now and then."""
    for i in range(1, attempts + 1):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001
            if i == attempts:
                raise
            print(f"  ! {what} failed ({type(e).__name__}: {e}); retry {i}/{attempts - 1} in {wait * i:.0f}s")
            time.sleep(wait * i)


# ---------- fonts ----------
# Windows ships Nirmala UI (Devanagari + Latin + ₹). On Linux the workflow installs Google's Noto fonts.
_FONT_CANDIDATES = [
    ("Nirmala UI", [Path("C:/Windows/Fonts/Nirmala.ttf"), Path("C:/Windows/Fonts/NirmalaB.ttf")]),
    ("Noto Sans Devanagari", [Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
                              Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf")]),
]
_LATIN_FALLBACKS = [Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
                    Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf")]


def caption_font() -> tuple[str, list[Path]]:
    """(font family name for captions, font files to hand to libass)."""
    for name, files in _FONT_CANDIDATES:
        found = [f for f in files if f.exists()]
        if found:
            return name, found + [f for f in _LATIN_FALLBACKS if f.exists()]
    if IN_CI or sys.platform != "win32":
        raise RuntimeError("No Devanagari font found. On Linux: sudo apt-get install fonts-noto-core")
    raise RuntimeError("Nirmala UI font not found in C:/Windows/Fonts")


def chart_font_files() -> list[Path]:
    files = [f for _, fs in _FONT_CANDIDATES for f in fs] + _LATIN_FALLBACKS
    return [f for f in files if f.exists()]
