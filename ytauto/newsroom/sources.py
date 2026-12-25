"""Today's raw material: what is buzzing (YouTube), what happened (news), what the numbers say (market).

Everything here is free:
- YouTube Data API: recent finance Shorts ranked by views per hour + their tags (~600 units)
- RSS: Google News (Hindi + English), Economic Times Markets, Livemint Markets
- yfinance / IBJA: index, global, gold and stock numbers used as the only allowed facts
"""
import html
import re
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests

from ytauto.runtime import retry, today_ist

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}

FEEDS = [
    ("Google News", "https://news.google.com/rss/search?q=share+market+OR+sensex+OR+nifty+when:1d&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Google News", "https://news.google.com/rss/search?q=stocks+India+company+shares+when:1d&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Google News हिंदी", "https://news.google.com/rss/search?q=%E0%A4%B6%E0%A5%87%E0%A4%AF%E0%A4%B0+%E0%A4%AC%E0%A4%BE%E0%A4%9C%E0%A4%BE%E0%A4%B0+when:1d&hl=hi&gl=IN&ceid=IN:hi"),
    ("Google News", "https://news.google.com/rss/search?q=gold+price+OR+RBI+OR+IPO+India+when:1d&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Economic Times", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
    ("Economic Times", "https://economictimes.indiatimes.com/markets/stocks/news/rssfeeds/2146842.cms"),
    ("Livemint", "https://www.livemint.com/rss/markets"),
    ("Livemint", "https://www.livemint.com/rss/companies"),
]

SEARCHES = ["share market news", "stock market news hindi", "शेयर बाजार", "stock news today", "gold price today"]


def _strip(s: str) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    return re.sub(r"\s+", " ", s).strip()


def news(max_age_hours: int = 30, limit: int = 60, feeds: list[tuple[str, str]] | None = None) -> list[dict]:
    """Recent market headlines, de-duplicated, newest first. feeds: (source, RSS url) pairs, default FEEDS."""
    now = datetime.now(timezone.utc)
    items, seen = [], set()
    for source, url in feeds or FEEDS:
        try:
            xml = retry(lambda: requests.get(url, headers=UA, timeout=20).content, attempts=2, what=f"feed {source}")
            root = ET.fromstring(xml)
        except Exception as e:  # noqa: BLE001
            print(f"  ! news feed {source} failed: {e}")
            continue
        for it in root.iter("item"):
            title = _strip(it.findtext("title"))
            src = source
            if source.startswith("Google News") and " - " in title:
                title, src = title.rsplit(" - ", 1)
            desc = _strip(it.findtext("description"))
            if desc.startswith(title[:30]) or source.startswith("Google News"):
                desc = ""  # Google News descriptions only repeat the title
            try:
                when = parsedate_to_datetime(it.findtext("pubDate"))
            except Exception:  # noqa: BLE001
                when = now
            if now - when > timedelta(hours=max_age_hours):
                continue
            key = re.sub(r"\W+", "", title.lower())[:60]
            if not title or key in seen:
                continue
            seen.add(key)
            items.append({"title": title, "summary": desc[:400], "source": src,
                          "hours_ago": round((now - when).total_seconds() / 3600, 1)})
    items.sort(key=lambda x: x["hours_ago"])
    return items[:limit]


def topic_news(query: str, limit: int = 8) -> list[dict]:
    """More headlines about one chosen topic (gives the script writer extra facts)."""
    url = ("https://news.google.com/rss/search?q=" + requests.utils.quote(f"{query} when:2d")
           + "&hl=en-IN&gl=IN&ceid=IN:en")
    out, now = [], datetime.now(timezone.utc)
    try:
        root = ET.fromstring(requests.get(url, headers=UA, timeout=20).content)
        for it in list(root.iter("item"))[:limit]:
            title = _strip(it.findtext("title"))
            title, _, src = title.rpartition(" - ") if " - " in title else (title, "", "")
            try:
                age = round((now - parsedate_to_datetime(it.findtext("pubDate"))).total_seconds() / 3600, 1)
            except Exception:  # noqa: BLE001
                age = 48.0
            out.append({"title": title, "summary": "", "source": src, "hours_ago": age})
    except Exception as e:  # noqa: BLE001
        print(f"  ! topic news '{query}' failed: {e}")
    return out


def trending_shorts(yt, hours: int = 48, per_query: int = 25) -> list[dict]:
    """Finance Shorts from the last `hours`, ranked by views per hour. yt = a youtube API client."""
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ids: set[str] = set()
    for q in SEARCHES:
        try:
            r = yt.search().list(part="id", q=q, type="video", videoDuration="short", publishedAfter=since,
                                 regionCode="IN", relevanceLanguage="hi", order="viewCount",
                                 maxResults=per_query).execute()
            ids |= {i["id"]["videoId"] for i in r.get("items", [])}
        except Exception as e:  # noqa: BLE001
            print(f"  ! YouTube search '{q}' failed: {e}")
    ids_l = list(ids)
    vids = []
    for i in range(0, len(ids_l), 50):
        vids += yt.videos().list(part="snippet,statistics,contentDetails", id=",".join(ids_l[i:i + 50])).execute()["items"]
    chans = list({v["snippet"]["channelId"] for v in vids})
    subs = {}
    for i in range(0, len(chans), 50):
        for c in yt.channels().list(part="statistics", id=",".join(chans[i:i + 50])).execute()["items"]:
            subs[c["id"]] = int(c["statistics"].get("subscriberCount", 0) or 0)
    now = datetime.now(timezone.utc)
    out = []
    for v in vids:
        age = max((now - datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00"))).total_seconds() / 3600, 1)
        st = v["statistics"]
        views = int(st.get("viewCount", 0))
        s = subs.get(v["snippet"]["channelId"], 0)
        out.append({
            "title": v["snippet"]["title"], "channel": v["snippet"]["channelTitle"], "subs": s,
            "views": views, "views_per_hour": round(views / age), "likes": int(st.get("likeCount", 0) or 0),
            "outlier": round(views / max(s, 1000), 2),  # views vs channel size: small channels winning
            "tags": v["snippet"].get("tags", []),
        })
    out.sort(key=lambda x: x["views_per_hour"], reverse=True)
    return out


def buzzing_tags(shorts: list[dict], limit: int = 40) -> list[str]:
    """Tags used by the fastest-growing Shorts, weighted by their views per hour."""
    score: Counter = Counter()
    for v in shorts[:40]:
        for t in v["tags"]:
            t = t.strip()
            if 2 < len(t) < 40:
                score[t.lower()] += v["views_per_hour"] ** 0.5
    return [t for t, _ in score.most_common(limit)]


def market_snapshot() -> dict:
    """Closing numbers we are allowed to quote. Missing pieces are simply left out."""
    from ytauto.shorts.market_wrap import GLOBAL, INDICES, SECTORS, _closes, _pct
    snap: dict = {"indices": {}, "sectors": {}, "global": {}}
    try:
        closes = _closes(list(INDICES) + list(SECTORS) + list(GLOBAL))
        for group, names in (("indices", INDICES), ("sectors", SECTORS), ("global", GLOBAL)):
            for sym, name in names.items():
                s = closes.get(sym)
                if s is None or len(s.dropna()) < 2:
                    continue
                last, pct, day = _pct(s, upto=today_ist() if group == "global" else None)
                snap[group][name] = {"close": round(float(last), 2), "change_pct": round(float(pct), 2),
                                     "date": str(day)}
    except Exception as e:  # noqa: BLE001
        print(f"  ! index data failed: {e}")
    try:
        from ytauto.config import load_niche
        from ytauto.research.market import market_movers
        movers = market_movers(load_niche()["market"]["universe"], top_n=5)
        pick = lambda kind: [{"symbol": m["symbol"], "change_pct": m["pct_change"], "close": m["close"],
                              "date": m["date"]} for m in movers if m["kind"] == kind]  # noqa: E731
        snap["top_gainers"] = [m for m in pick("gainer") if m["change_pct"] > 0]
        snap["top_losers"] = [m for m in pick("loser") if m["change_pct"] < 0]
        snap["volume_spikes"] = pick("volume_spike")
    except Exception as e:  # noqa: BLE001
        print(f"  ! movers failed: {e}")
    try:
        from ytauto.sources.web import ibja_rates
        r = ibja_rates()
        snap["gold_silver_ibja"] = {"date": str(r["dates"][-1]), "gold_24k_per_10g": r["gold24"][-1],
                                    "gold_22k_per_10g": r["gold22"][-1], "silver_per_kg": r["silver"][-1],
                                    "gold_24k_prev": r["gold24"][-2], "silver_prev": r["silver"][-2]}
    except Exception as e:  # noqa: BLE001
        print(f"  ! IBJA gold failed: {e}")
    return snap
