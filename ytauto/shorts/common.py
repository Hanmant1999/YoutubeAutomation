"""Shared plumbing for every Short format: voice, render, metadata."""
import json
from dataclasses import dataclass, field
from pathlib import Path

from ytauto.assets.voice import DEFAULT_VOICE, speaker, synthesize, whole
from ytauto.config import DATA_DIR, load_niche
from ytauto.video.assemble import Segment, render

DISCLAIMER_SPOKEN = "सिर्फ़ जानकारी के लिए, निवेश की सलाह नहीं।"
DISCLAIMER_TEXT = "Not SEBI registered. Educational only, not investment advice."


class Skip(Exception):
    """Not an error: nothing to publish today (market holiday, no IPOs, stale data)."""


def require_today(data_date, what: str) -> None:
    from ytauto.runtime import today_ist
    if data_date != today_ist():
        raise Skip(f"latest {what} data is from {data_date}, not today ({today_ist()}): holiday or not published yet")


@dataclass
class ShortPlan:
    slug: str                          # folder name, e.g. 2026-12-08_wrap
    script: list[tuple[str, str]]      # (frame key, Hindi narration)
    frames: dict[str, Path]            # frame key -> rendered PNG
    title: str
    description: str
    tags: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)


def channel() -> dict:
    return load_niche()["channel"]


def work_dir(slug: str) -> Path:
    return DATA_DIR / "output" / slug / "_work"


def build(plan: ShortPlan, voice: str = DEFAULT_VOICE) -> Path:
    out_dir = DATA_DIR / "output" / plan.slug
    work = out_dir / "_work"
    from ytauto.newsroom.rules import fit_title
    question = str(plan.extra.get("pinned_comment") or "").strip()
    if question:   # every Short ends on one direct comment question (rules.py)
        plan.script.append(("question", question))
        plan.frames["question"] = plan.frames[plan.script[-2][0]]
    print("> Generating voiceover")

    def speak() -> list[Segment]:
        said, segs = speaker(voice), []
        for key, text in plan.script:
            dur, words = synthesize(text, work / f"{key}.wav", voice=said)
            segs.append(Segment(plan.frames[key], work / f"{key}.wav", dur, words))
        return segs
    segments = whole(speak)
    print("> Assembling video")
    mp4 = render(segments, out_dir / "short.mp4")
    ch = channel()
    hashtags = [w for w in plan.title.split() if w.startswith("#") and w != "#shorts"]
    meta = {
        "title": fit_title(plan.title, hashtags),
        "hook_seconds": round(segments[0].duration, 2), "hook_start": 0.0,
        "description": plan.description + "\n\n" + DISCLAIMER_TEXT,
        "tags": [t for t in [ch.get("name", ""), "share market", "stock market hindi", *plan.tags] if t][:30],
        "category_id": "27",                 # Education
        "made_for_kids": False,
        # charts + narration are not "realistic altered or synthetic" content: no AI label needed
        "contains_synthetic_media": False,
        "script": [t for _, t in plan.script],
        **plan.extra,
    }
    (out_dir / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nDone: {mp4}")
    return mp4


def spoken(x: float, digits: int = 1) -> str:
    """Number formatted for TTS: 2.50 -> '2.5', 3.0 -> '3'."""
    return f"{x:.{digits}f}".rstrip("0").rstrip(".") if digits else str(round(x))


def inr(x: float) -> str:
    """Indian digit grouping: 128966 -> ₹1,28,966."""
    s = f"{round(x):d}"
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ",".join(groups + [tail]) if groups else "₹" + tail
