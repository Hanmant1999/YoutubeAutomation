"""One command for the whole daily routine: build the day's Shorts, upload each, report.

mode "newsroom" (default): research what is buzzing today (trending Shorts, news, market data), let
Gemini pick topics and write fact-checked scripts, render them. If that produces no video at all
(Gemini down, no fresh news), one classic data format fills in. Passing --formats runs only the classic formats.

Growth rules (config/niche.yaml daily + ytauto/newsroom/rules.py): max_per_day Shorts a day, at least min_gap_hours
apart, and every video passes the output checklist before it is uploaded. Every upload is logged in state/.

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


def _rfc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_daily(formats: list[str] | None = None, upload_videos: bool = True, privacy: str | None = None,
              only_today: bool = True, count: int | None = None) -> int:
    from ytauto.newsroom import rules, state
    cfg = load_niche()
    daily_cfg = cfg.get("daily", {})
    mode = "classic" if formats else daily_cfg.get("mode", "newsroom")
    # Growth rules (niche.yaml): per-day limit and spacing; the first Short of a run goes public at once,
    # the rest are scheduled `gap` hours apart (morning 7/9/11 AM, evening 7/9 PM IST).
    max_per_day = int(daily_cfg.get("max_per_day", 2))
    min_gap = float(daily_cfg.get("min_gap_hours", 6))
    max_age = float(daily_cfg.get("max_news_age_hours", 6))
    slot = "count_morning" if now_ist().hour < 12 else "count_afternoon"
    count = int(count or daily_cfg.get(slot) or 1)
    fallback = daily_cfg.get("fallback_formats") or []
    slots = daily_cfg.get("publish_slots_ist") or []
    gap = max(float(daily_cfg.get("publish_gap_hours", min_gap) or 0), min_gap)
    privacy = privacy or cfg["channel"].get("upload_privacy", "private")
    builders = _builders()
    unknown = [f for f in (formats or fallback) if f not in builders]
    if unknown:
        raise SystemExit(f"Unknown format(s): {unknown}. Choose from {list(builders)}")

    existing: set[str] = set()
    recent: list[dict] = []
    if upload_videos:
        from ytauto.publish.uploader import ensure_right_channel, post_comment, recent_uploads, upload
        ensure_right_channel()          # fail fast, before spending time rendering
        recent = recent_uploads()
        existing = {r["title"] for r in recent}

    today = now_ist().date()
    on_youtube = sum(1 for r in recent if r["uploaded"].astimezone(IST).date() == today)
    uploads_today = max(state.uploads_on(today), on_youtube)
    count = max(0, min(count, max_per_day - uploads_today))
    last_public = max(state.public_times() + [r["uploaded"] for r in recent[:1]], default=None)
    print(f"=== Daily run {now_ist():%Y-%m-%d %H:%M} IST | mode: {mode} | videos: {count} "
          f"({uploads_today} of {max_per_day} already today) | upload: {upload_videos} ({privacy})")
    results: list[tuple[str, str, str]] = []
    if count == 0:
        results.append(("-", "⏭️ skipped", f"daily limit reached: {uploads_today} of {max_per_day} Shorts today"))
        _report(results)
        return 0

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
            results.append(("newsroom", "⚠️ research/writing failed", f"{type(e).__name__}: {e}"))

    # The data formats only fill in when the newsroom made nothing (they are the most templated videos).
    to_try = formats if mode == "classic" else (fallback[:] if not built else [])
    want = count if mode == "classic" else 1
    for fmt in to_try:
        if len(built) >= want:
            break
        print(f"\n--- {fmt}")
        if f"data_{fmt}" == state.last_format():
            print("  skipped: same format as the previous Short")
            continue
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

    prev_format = state.last_format()
    for k, (label, mp4) in enumerate(built):
        meta_path = mp4.parent / "metadata.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        checks = rules.checklist(meta, previous_format=prev_format, uploads_today=uploads_today,
                                 max_per_day=max_per_day, max_news_age=max_age)
        failed = [f"{item} ({detail})" for item, (ok, detail) in checks.items() if not ok]
        meta["checklist"] = {item: ok for item, (ok, _) in checks.items()}
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n--- checklist {label}")
        for item, (ok, detail) in checks.items():
            print(f"  [{'x' if ok else ' '}] {item}: {detail}")
        if failed:
            results.append((label, "⚠️ not uploaded: checklist", "; ".join(failed)))
            continue
        if not upload_videos:
            results.append((label, "✅ built", str(mp4)))
            prev_format, uploads_today = meta.get("format", ""), uploads_today + 1
            continue
        try:
            # at least `gap` hours after the channel's previous Short went public
            if slots:
                publish_at = _publish_time(slots[k] if k < len(slots) else None)
            else:
                due = last_public + timedelta(hours=gap) if last_public else None
                publish_at = _rfc(due) if due and due - datetime.now(timezone.utc) > timedelta(minutes=20) else None
            vid = upload(mp4.parent, privacy=privacy, publish_at=publish_at, existing_titles=existing)
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if not vid:
                results.append((label, "⏭️ skipped", "already on the channel"))
                continue
            public_at = (datetime.fromisoformat(publish_at.replace("Z", "+00:00")) if publish_at
                         else datetime.now(timezone.utc))
            comment_id, note = "", "question comment queued (engagement run posts it once public)"
            if not publish_at and meta.get("pinned_comment"):
                try:
                    comment_id = post_comment(vid, meta["pinned_comment"])
                    note = "question comment posted: pin it in YouTube Studio"
                except (Exception, SystemExit) as e:  # noqa: BLE001 - the video is up; the comment can wait
                    note = f"comment not posted yet ({e}); the engagement run retries"
            state.log_upload(meta, public_at, comment_id)
            last_public, prev_format, uploads_today = public_at, meta.get("format", ""), uploads_today + 1
            existing.add(meta["title"])
            when = f"goes public {public_at.astimezone(IST):%d %b %H:%M} IST" if publish_at else "public now"
            results.append((label, "✅ uploaded", f"{meta['youtube']['url']} ({when}); {note}"))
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
