"""The channel's memory between runs, kept in state/ and committed back to the repo by the workflows
(GitHub's runners keep nothing between runs).

Each workflow writes its own files, so two runs never edit the same file at once:
- shorts_log.csv     daily run: one row per uploaded Short (format, title pattern, thumbnail style, question, ...)
- comments.json      engagement run: question comments posted
- stats.csv          engagement run: views / likes / comments of each Short 24 hours after it went public
- seen_comments.json engagement run: viewer comments already drafted a reply for
- reply_drafts.md    engagement run: reply drafts for review (nothing is posted automatically)
- weights.json       weekly run: topic + format weights learned from the stats
- weekly_report.md   weekly run: top 3 / bottom 3 and what changed
- trend_brief.md     daily run: the latest 24-hour trend scan (ytauto/newsroom/trendscan.py)
- trend_history.csv  daily run: every scanned story with its metrics and verdict, one row per story per scan
"""
import csv
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ytauto.config import ROOT
from ytauto.runtime import IST

STATE = ROOT / "state"
LOG = STATE / "shorts_log.csv"
STATS = STATE / "stats.csv"
COMMENTS = STATE / "comments.json"
SEEN = STATE / "seen_comments.json"
WEIGHTS = STATE / "weights.json"
DRAFTS = STATE / "reply_drafts.md"
REPORT = STATE / "weekly_report.md"

LOG_FIELDS = ["video_id", "url", "uploaded_at", "public_at", "format", "category", "subject", "title",
              "title_pattern", "thumb_style", "color_scheme", "comment_question", "comment_id", "news_age_hours"]
STATS_FIELDS = ["video_id", "logged_at", "hours_live", "views", "likes", "comments", "title", "format", "category"]


def _read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _append_csv(path: Path, fields: list[str], row: dict) -> None:
    STATE.mkdir(exist_ok=True)
    new = not path.exists()
    with open(path, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in fields})


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data) -> None:
    STATE.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def when(s: str) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ---------- upload log ----------

def log() -> list[dict]:
    """Every Short this system uploaded, oldest first."""
    return sorted(_read_csv(LOG), key=lambda r: r.get("uploaded_at", ""))


def log_upload(meta: dict, public_at: datetime, comment_id: str = "") -> None:
    yt = meta.get("youtube") or {}
    _append_csv(LOG, LOG_FIELDS, {
        "video_id": yt.get("id", ""), "url": yt.get("url", ""), "uploaded_at": yt.get("uploaded_at", ""),
        "public_at": public_at.astimezone(timezone.utc).isoformat(), "format": meta.get("format", ""),
        "category": meta.get("category", ""), "subject": meta.get("subject", ""), "title": meta.get("title", ""),
        "title_pattern": meta.get("title_pattern", ""), "thumb_style": meta.get("thumb_style", ""),
        "color_scheme": meta.get("color_scheme", ""), "comment_question": meta.get("pinned_comment", ""),
        "comment_id": comment_id,
        "news_age_hours": meta.get("news_age_hours", ""),
    })


def last_format() -> str:
    rows = log()
    return rows[-1]["format"] if rows else ""


FORMAT_GAP_HOURS = 6.0


def recent_format(hours: float = FORMAT_GAP_HOURS) -> str:
    """The previous Short's format, but only if it went public less than `hours` ago (or is still scheduled).
    Across a longer gap nobody notices a repeat, and the run's best topic must be allowed to go first."""
    rows = log()
    if not rows:
        return ""
    t = when(rows[-1].get("public_at", ""))
    if t and datetime.now(timezone.utc) - t > timedelta(hours=hours):
        return ""
    return rows[-1]["format"]


def title_patterns(days: int = 7) -> Counter:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    return Counter(r["title_pattern"] for r in log()
                   if r.get("title_pattern") and (when(r.get("public_at", "")) or since) >= since)


def recent_templates(n: int = 2) -> list[tuple[str, str]]:
    """(thumbnail style, colour scheme) of the last n uploads, newest last."""
    return [(r.get("thumb_style", ""), r.get("color_scheme", "")) for r in log()[-n:]]


def public_times() -> list[datetime]:
    return [t for t in (when(r.get("public_at", "")) for r in log()) if t]


def uploads_on(day) -> int:
    """Shorts that go public on this IST date."""
    return sum(1 for t in public_times() if t.astimezone(IST).date() == day)


# ---------- learning ----------

def weights() -> dict:
    w = read_json(WEIGHTS, {})
    return {"format": w.get("format", {}), "category": w.get("category", {}), "history": w.get("history", [])}


def weight_of(kind: str, name: str) -> float:
    return float(weights()[kind].get(name or "", 1.0))


def stats() -> list[dict]:
    return _read_csv(STATS)


def log_stats(row: dict) -> None:
    _append_csv(STATS, STATS_FIELDS, row)
