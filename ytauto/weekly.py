"""Weekly learning loop, every Sunday (.github/workflows/weekly-report.yml).

Reads state/stats.csv (views/likes/comments 24h after each Short went public), finds the week's top 3 and
bottom 3, and nudges the weights the newsroom ranks topics with (state/weights.json):
top performers' format and category x1.15, bottom performers' x0.87, kept between 0.5 and 2.0.
Writes state/weekly_report.md (also shown on the run's Summary page).
"""
import os
from datetime import datetime, timedelta, timezone

from ytauto.newsroom import state
from ytauto.runtime import IST

UP, DOWN, LO, HI = 1.15, 0.87, 0.5, 2.0


def _num(x) -> int:
    try:
        return int(float(x or 0))
    except ValueError:
        return 0


def _subscribers() -> int | None:
    try:
        from ytauto.publish.uploader import youtube
        ch = youtube().channels().list(part="statistics", mine=True).execute()["items"][0]
        return int(ch["statistics"].get("subscriberCount", 0))
    except (Exception, SystemExit) as e:  # noqa: BLE001
        print(f"  ! subscriber count unavailable: {e}")
        return None


def run_weekly(days: int = 7) -> int:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = [r for r in state.stats() if (state.when(r.get("logged_at", "")) or since) >= since]
    for r in rows:
        r["views"], r["likes"], r["comments"] = _num(r["views"]), _num(r["likes"]), _num(r["comments"])
    w = state.weights()
    lines = [f"# Finance Talk weekly report ({datetime.now(IST):%d %b %Y})", ""]

    if len(rows) < 2:
        lines.append(f"Only {len(rows)} Short(s) with 24-hour stats this week: not enough to learn from yet. "
                     "Weights unchanged.")
    else:
        rank = lambda r: (r["views"], r["comments"], r["likes"])  # noqa: E731
        ordered = sorted(rows, key=rank, reverse=True)
        top = ordered[:3]
        bottom = [r for r in reversed(ordered) if r not in top][:3]
        changes = []
        for group, factor in ((top, UP), (bottom, DOWN)):
            for r in group:
                for kind in ("format", "category"):
                    name = r.get(kind) or ""
                    if not name:
                        continue
                    old = float(w[kind].get(name, 1.0))
                    w[kind][name] = round(min(HI, max(LO, old * factor)), 3)
                    changes.append(f"{kind} {name}: {old:.2f} -> {w[kind][name]:.2f}")

        avg_views = sum(r["views"] for r in rows) / len(rows)
        avg_comments = sum(r["comments"] for r in rows) / len(rows)
        avg_likes = sum(r["likes"] for r in rows) / len(rows)
        baseline = next((h.get("avg_views") for h in w["history"] if h.get("avg_views")), None)
        table = lambda rs: ["| Views | Likes | Comments | Format | Title |", "|---:|---:|---:|---|---|"] + [  # noqa: E731
            f"| {r['views']} | {r['likes']} | {r['comments']} | {r.get('format', '')} | {r['title'].replace('|', '/')} |"
            for r in rs]
        lines += [f"Shorts measured this week (24h after going public): **{len(rows)}**", "",
                  "## Success metrics", "",
                  "| Metric | This week | Target |", "|---|---:|---|",
                  f"| Average views per Short | {avg_views:.0f} | 3x the first week"
                  + (f" ({3 * baseline:.0f})" if baseline else " (this week is the baseline)") + " |",
                  f"| Comments per Short | {avg_comments:.1f} | at least 3 |",
                  f"| Likes per Short | {avg_likes:.1f} | - |",
                  "| Engaged views rate | see YouTube Studio > Analytics | above 50% (not in the Data API) |"]
        subs = _subscribers()
        prev = next((h.get("subscribers") for h in reversed(w["history"]) if h.get("subscribers") is not None), None)
        if subs is not None:
            gained = f"{subs - prev:+d}" if prev is not None else "first measurement"
            lines.append(f"| Subscribers | {subs} ({gained} this week) | steady upward trend |")
        lines += ["", "## Top 3", "", *table(top), "", "## Bottom 3", "", *table(bottom), "",
                  "## Weights changed (the newsroom ranks topics by trend score x these)", ""]
        lines += [f"- {c}" for c in changes] or ["- none"]
        w["history"].append({"date": datetime.now(IST).date().isoformat(), "shorts": len(rows),
                             "avg_views": round(avg_views, 1), "avg_comments": round(avg_comments, 2),
                             "subscribers": subs})
        state.write_json(state.WEIGHTS, w)

    text = "\n".join(lines) + "\n"
    state.STATE.mkdir(exist_ok=True)
    state.REPORT.write_text(text, encoding="utf-8")
    print(text)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(text)
    return 0
