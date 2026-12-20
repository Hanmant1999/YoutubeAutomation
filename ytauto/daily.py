"""One command for the whole daily routine: build the day's Shorts, upload each, report.

mode "newsroom" (default): research what is buzzing today (trending Shorts, news, market data), let
Gemini pick topics and write fact-checked scripts, render them. If that produces fewer than `count`
videos (Gemini down, a topic failed the fact check), the classic data formats fill the gap.
Passing --formats runs only the classic formats.

One video failing never stops the others. Exit code is 1 only if something actually failed.
"""
import json
import os
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ytauto.config import load_niche
from ytauto.runtime import IST, now_ist
from ytauto.shorts.common import Skip


def _builders():
    from ytauto.shorts import gold_silver, ipo_gmp, market_movers, market_wrap
    return {
        "wrap": lambda t: market_wrap.make_short(only_today=t),
        "gainers": lambda t: market_movers.make_short("gainers", only_today=t),
        "losers": lambda t: market_movers.make_short("losers", only_today=t),
        "gold": lambda t: gold_silver.make_short(only_today=t),
        "ipo": lambda t: ipo_gmp.make_short(only_today=t),
    }


def _publish_time(slot: str | None) -> str | None:
    """'19:30' (IST) -> RFC3339 UTC if that time is still >20 min away today, else None (publish now)."""
    if not slot:
        return None
    h, m = (int(x) for x in slot.split(":"))
    when = now_ist().replace(hour=h, minute=m, second=0, microsecond=0)
    if when - now_ist() < timedelta(minutes=20):
        return None
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _after_gap(first_public: datetime | None, released: int, gap_hours: float) -> str | None:
    """None (public now) for the run's first video, else `released` gaps after the first one went public."""
    if first_public is None or gap_hours <= 0:
        return None
    when = first_public + timedelta(hours=gap_hours * released)
    when = when.replace(second=0, microsecond=0)
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_daily(formats: list[str] | None = None, upload_videos: bool = True, privacy: str | None = None,
              only_today: bool = True, count: int | None = None) -> int:
    cfg = load_niche()
    daily_cfg = cfg.get("daily", {})
    mode = "classic" if formats else daily_cfg.get("mode", "newsroom")
    # morning and afternoon runs share one day's API quota (see niche.yaml)
    slot = "count_morning" if now_ist().hour < 12 else "count_afternoon"
    count = int(count or daily_cfg.get(slot) or daily_cfg.get("count", 5))
    fallback = daily_cfg.get("fallback_formats") or daily_cfg.get("formats") or ["gold", "wrap", "gainers", "losers", "ipo"]
    formats = formats or fallback
    slots = daily_cfg.get("publish_slots_ist") or []
    gap = float(daily_cfg.get("publish_gap_hours", 0) or 0)
    privacy = privacy or cfg["channel"].get("upload_privacy", "private")
    builders = _builders()
    unknown = [f for f in formats if f not in builders]
    if unknown:
        raise SystemExit(f"Unknown format(s): {unknown}. Choose from {list(builders)}")

    print(f"=== Daily run {now_ist():%Y-%m-%d %H:%M} IST | mode: {mode} | videos: {count} | "
          f"upload: {upload_videos} ({privacy})")

    existing: set[str] = set()
    recent: list[dict] = []
    if upload_videos:
        from ytauto.publish.uploader import ensure_right_channel, recent_uploads, upload
        ensure_right_channel()          # fail fast, before spending time rendering
        recent = recent_uploads()
        existing = {r["title"] for r in recent}

    results: list[tuple[str, str, str]] = []
    built: list[tuple[str, Path]] = []

    if mode == "newsroom":
        try:
            from ytauto.newsroom.run import make_videos
            for label, res in make_videos(count, recent):
                if isinstance(res, Exception):
                    results.append((label, "❌ build failed", f"{type(res).__name__}: {res}"))
                else:
                    built.append((label, res))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            results.append(("newsroom", "⚠️ research/writing failed, using classic formats", f"{type(e).__name__}: {e}"))

    for fmt in formats:
        if len(built) >= count:
            break
        print(f"\n--- {fmt}")
        if mode == "newsroom" and fmt == "gold":   # a filler video must not repeat a topic either
            from ytauto.newsroom.memory import last_covered
            old = last_covered({"subject": "gold"}, recent)
            if old and old["hours_ago"] < float(daily_cfg.get("topic_cooldown_hours", 48)):
                print(f"  skipped: gold/silver covered {old['hours_ago']:.0f}h ago")
                results.append((fmt, "⏭️ skipped", "gold/silver covered recently"))
                continue
        try:
            built.append((fmt, builders[fmt](only_today)))
        except Skip as e:
            print(f"  skipped: {e}")
            results.append((fmt, "⏭️ skipped", str(e)))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            results.append((fmt, "❌ build failed", f"{type(e).__name__}: {e}"))

    first_public: datetime | None = None   # when this run's first video went public
    released = 0
    for k, (label, mp4) in enumerate(built):
        if not upload_videos:
            results.append((label, "✅ built", str(mp4)))
            continue
        try:
            if slots:
                publish_at = _publish_time(slots[k] if k < len(slots) else None)
            else:
                publish_at = _after_gap(first_public, released, gap)
            vid = upload(mp4.parent, privacy=privacy, publish_at=publish_at, existing_titles=existing)
            meta = json.loads((mp4.parent / "metadata.json").read_text(encoding="utf-8"))
            if vid:
                if first_public is None:
                    first_public = now_ist()
                released += 1
                if publish_at:
                    at = datetime.fromisoformat(publish_at.replace("Z", "+00:00")).astimezone(IST)
                    when = f" (goes public {at:%H:%M} IST)"
                else:
                    when = " (public now)"
                results.append((label, "✅ uploaded", meta["youtube"]["url"] + when))
                existing.add(meta["title"])
            else:
                results.append((label, "⏭️ skipped", "already on the channel"))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            results.append((label, "❌ upload failed", f"{type(e).__name__}: {e}"))

    _report(results)
    failed = any("❌" in status for _, status, _ in results)
    return 1 if failed or not built else 0


def _report(results) -> None:
    lines = [f"## Finance Talk daily run ({now_ist():%d %b %Y %H:%M} IST)", "",
             "| Video | Result | Details |", "|---|---|---|"]
    lines += [f"| {f} | {s} | {d.replace('|', '/')} |" for f, s, d in results]
    text = "\n".join(lines) + "\n"
    print("\n" + text)
    summary = os.getenv("GITHUB_STEP_SUMMARY")  # shown on the GitHub Actions run page
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text)
