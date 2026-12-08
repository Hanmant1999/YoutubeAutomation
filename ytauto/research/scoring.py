"""Outlier scoring: find topics that are hot, not channels that are famous.

outlier  = views / subscribers   (a 5k-sub channel with 200k views is a strong topic signal)
velocity = views per hour since publish
score    = weighted log blend of outlier, velocity and engagement
"""
import math
from datetime import datetime, timezone
from statistics import median

MIN_SUB_BASE = 1000  # avoid tiny/hidden-sub channels producing absurd ratios


def score_video(v: dict, subs: int | None, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    published = datetime.fromisoformat(v["published_at"].replace("Z", "+00:00"))
    age_h = max((now - published).total_seconds() / 3600, 1.0)
    views = v["views"]
    outlier = views / max(subs or 0, MIN_SUB_BASE)
    velocity = views / age_h
    engagement = (v["likes"] + 3 * v["comments"]) / max(views, 1)
    score = (0.5 * math.log10(1 + outlier)
             + 0.4 * math.log10(1 + velocity)
             + 0.1 * min(engagement * 10, 1.0))
    return {**v, "subs": subs, "outlier": round(outlier, 3), "velocity": round(velocity, 1), "score": round(score, 4)}


def summarize_keywords(rows: list[dict]) -> list[dict]:
    """Per-keyword demand summary, sorted best-first."""
    by_kw: dict[str, list[dict]] = {}
    for r in rows:
        if r["source"] == "search":
            by_kw.setdefault(r["keyword"], []).append(r)
    out = []
    for kw, vids in by_kw.items():
        out.append({
            "keyword": kw,
            "videos": len(vids),
            "median_views": int(median(v["views"] for v in vids)),
            "median_outlier": round(median(v["outlier"] for v in vids), 2),
            "median_velocity": round(median(v["velocity"] for v in vids), 1),
            "shorts_share": round(sum(v["is_short"] for v in vids) / len(vids), 2),
            "top_score": max(v["score"] for v in vids),
        })
    return sorted(out, key=lambda k: (k["median_outlier"], k["median_velocity"]), reverse=True)
