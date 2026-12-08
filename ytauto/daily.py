"""One command for the whole daily routine: build every configured Short, upload each, report.

One format failing (a data site down, a layout change) never stops the others.
Exit code is 1 only if something actually failed, so GitHub emails you; skips are normal.
"""
import json
import os
import traceback
from pathlib import Path

from ytauto.config import load_niche
from ytauto.runtime import now_ist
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


def run_daily(formats: list[str] | None = None, upload_videos: bool = True, privacy: str | None = None,
              only_today: bool = True) -> int:
    cfg = load_niche()
    daily_cfg = cfg.get("daily", {})
    formats = formats or daily_cfg.get("formats", ["wrap", "gainers", "losers", "gold", "ipo"])
    privacy = privacy or cfg["channel"].get("upload_privacy", "private")
    builders = _builders()
    unknown = [f for f in formats if f not in builders]
    if unknown:
        raise SystemExit(f"Unknown format(s): {unknown}. Choose from {list(builders)}")

    print(f"=== Daily run {now_ist():%Y-%m-%d %H:%M} IST | formats: {', '.join(formats)} | "
          f"upload: {upload_videos} ({privacy})")

    existing: set[str] | None = None
    if upload_videos:
        from ytauto.publish.uploader import ensure_right_channel, recent_upload_titles, upload
        ensure_right_channel()          # fail fast, before spending 10 minutes rendering
        existing = recent_upload_titles()

    results: list[tuple[str, str, str]] = []
    for fmt in formats:
        print(f"\n--- {fmt}")
        try:
            mp4: Path = builders[fmt](only_today)
        except Skip as e:
            print(f"  skipped: {e}")
            results.append((fmt, "⏭️ skipped", str(e)))
            continue
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            results.append((fmt, "❌ build failed", f"{type(e).__name__}: {e}"))
            continue

        if not upload_videos:
            results.append((fmt, "✅ built", str(mp4)))
            continue
        try:
            vid = upload(mp4.parent, privacy=privacy, existing_titles=existing)
            meta = json.loads((mp4.parent / "metadata.json").read_text(encoding="utf-8"))
            if vid:
                results.append((fmt, "✅ uploaded", meta["youtube"]["url"]))
                existing.add(meta["title"])
            else:
                results.append((fmt, "⏭️ skipped", "already on the channel"))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            results.append((fmt, "❌ upload failed", f"{type(e).__name__}: {e}"))

    _report(results)
    return 1 if any("❌" in status for _, status, _ in results) else 0


def _report(results) -> None:
    lines = [f"## Finance Talk daily run ({now_ist():%d %b %Y %H:%M} IST)", "",
             "| Format | Result | Details |", "|---|---|---|"]
    lines += [f"| {f} | {s} | {d.replace('|', '/')} |" for f, s, d in results]
    text = "\n".join(lines) + "\n"
    print("\n" + text)
    summary = os.getenv("GITHUB_STEP_SUMMARY")  # shown on the GitHub Actions run page
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text)
