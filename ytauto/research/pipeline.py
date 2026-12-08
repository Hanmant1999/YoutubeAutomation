"""Daily research run: trending + keyword search + market movers + Google Trends -> DB + markdown report."""
from datetime import datetime, timedelta, timezone

from ytauto import db
from ytauto.config import REPORTS_DIR, load_niche, youtube_api_key
from ytauto.research.market import market_movers
from ytauto.research.scoring import score_video, summarize_keywords
from ytauto.research.trends import rising_queries
from ytauto.research.youtube import YouTubeResearch


def run_research(skip_search: bool = False, max_keywords: int | None = None) -> str:
    cfg = load_niche()
    ch, rc = cfg["channel"], cfg["research"]
    yt = YouTubeResearch(youtube_api_key())
    conn = db.connect()
    run_id = db.start_run(conn)
    now = datetime.now(timezone.utc)
    published_after = (now - timedelta(days=rc["lookback_days"])).strftime("%Y-%m-%dT%H:%M:%SZ")

    raw: list[tuple[str, str, dict]] = []  # (source, keyword, video)

    print("> Trending charts")
    for cat in rc.get("trending_categories", [None]):
        for v in yt.trending(ch["region"], cat):
            raw.append(("trending", f"category:{cat or 'all'}", v))

    if not skip_search:
        keywords = rc["keywords"][: max_keywords or rc["max_keywords_per_run"]]
        print(f"> Keyword search ({len(keywords)} keywords, ~{len(keywords) * 100} units)")
        for kw in keywords:
            ids = yt.search_ids(kw, ch["region"], ch["language"], published_after, rc["results_per_keyword"])
            for v in yt.videos(ids):
                raw.append(("search", kw, v))
            print(f"  - {kw}: {len(ids)} videos")

    print("> Channel subscriber counts")
    subs = yt.channel_subscribers([v["channel_id"] for _, _, v in raw])
    rows = [{**score_video(v, subs.get(v["channel_id"]), now), "source": src, "keyword": kw}
            for src, kw, v in raw]
    db.save_videos(conn, run_id, rows)

    movers = []
    if cfg.get("market", {}).get("enabled"):
        print("> NSE market movers")
        try:
            movers = market_movers(cfg["market"]["universe"], cfg["market"].get("top_n", 5))
            db.save_market(conn, run_id, movers)
        except Exception as e:  # noqa: BLE001
            print(f"  ! market data skipped: {e}")

    trends = []
    if cfg.get("trends", {}).get("enabled"):
        print("> Google Trends")
        trends = rising_queries(cfg["trends"]["seeds"], cfg["trends"].get("geo", "IN"))
        db.save_trends(conn, run_id, trends)

    db.finish_run(conn, run_id, yt.units)
    report = write_report(run_id, now, rows, movers, trends, yt.units, rc.get("idea_max_subs", 1_000_000))
    print(f"\nDone. API units used: {yt.units}. Report: {report}")
    return str(report)


def _fmt(n: float) -> str:
    for div, suf in ((1e7, "Cr"), (1e5, "L"), (1e3, "K")):
        if n >= div:
            return f"{n / div:.1f}{suf}"
    return str(int(n))


def write_report(run_id, now, rows, movers, trends, units, idea_max_subs=1_000_000):
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORTS_DIR / f"{now.astimezone().strftime('%Y-%m-%d')}_run{run_id}.md"
    search = [r for r in rows if r["source"] == "search"]
    seen, top = set(), []
    for r in sorted(search, key=lambda r: r["score"], reverse=True):
        if r["video_id"] not in seen and (r["subs"] or 0) <= idea_max_subs:
            seen.add(r["video_id"])
            top.append(r)

    L = [f"# Research report: run {run_id} ({now.astimezone():%Y-%m-%d %H:%M})", f"API units used: {units}", ""]

    L += ["## Keyword demand (best first)", "",
          "| Keyword | Median views | Median outlier | Views/hr | Shorts share |", "|---|---|---|---|---|"]
    for k in summarize_keywords(rows):
        L.append(f"| {k['keyword']} | {_fmt(k['median_views'])} | {k['median_outlier']}x | "
                 f"{_fmt(k['median_velocity'])} | {int(k['shorts_share'] * 100)}% |")

    for label, want_short in (("Top outlier Shorts", 1), ("Top outlier long videos", 0)):
        L += ["", f"## {label} (topic ideas, channels under {_fmt(idea_max_subs)} subs)", "",
              "| Score | Views | Subs | Outlier | Title | Channel |", "|---|---|---|---|---|---|"]
        for r in [r for r in top if r["is_short"] == want_short][:15]:
            title = r["title"].replace("|", "/")
            L.append(f"| {r['score']:.2f} | {_fmt(r['views'])} | {_fmt(r['subs'] or 0)} | {r['outlier']:.1f}x | "
                     f"[{title}](https://youtu.be/{r['video_id']}) | {r['channel_title']} |")

    if movers:
        L += ["", "## NSE movers (last session)", "", "| Type | Symbol | Close | % chg | Vol vs 20d |", "|---|---|---|---|---|"]
        for m in movers:
            L.append(f"| {m['kind']} | {m['symbol']} | {m['close']} | {m['pct_change']:+.2f}% | {m['vol_ratio']}x |")

    if trends:
        L += ["", "## Google Trends: rising queries (7 days, India)", ""]
        L += [f"- **{t['query']}** ({t['seed']}, {t['value']})" for t in trends]

    trending = sorted({r["video_id"]: r for r in rows if r["source"] == "trending"}.values(),
                      key=lambda r: r["views"], reverse=True)[:15]
    if trending:
        L += ["", "## What India is watching (trending charts)", ""]
        L += [f"- {_fmt(r['views'])} views: {r['title']} ({r['channel_title']})" for r in trending]

    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    return path
