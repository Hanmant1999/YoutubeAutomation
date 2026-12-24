"""Finance Talk channel snapshot for the /channel-review skill.

Pulls every upload's public stats with the YouTube Data API key in .env (about 5 units) and prints markdown:
the channel totals, buckets (topic, title style, upload bursts, week) and every video, best first.

Run from the repo root:  uv run python .claude/skills/channel-review/scripts/channel_stats.py [--handle financetalk-ft]
Public stats only. Retention, CTR and traffic sources need the YouTube Analytics API (yt-analytics.readonly scope).
"""
import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from statistics import mean, median

from dotenv import load_dotenv

API = "https://www.googleapis.com/youtube/v3/"
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]")
# First match wins. Rough topic buckets from the title; state/shorts_log.csv has the real category for newer uploads.
TOPICS = [
    ("ipo", r"IPO|आईपीओ|GMP|जीएमपी|lock-in|listing|लिस्टिंग"),
    ("gold_silver", r"gold|silver|सोना|चांदी|bullion"),
    ("personal_finance", r"\bFD\b|\bSIP\b|loan|ETF|tax|EMI|credit card|insurance"),
    ("global", r"\bFed\b|\bUS\b|US-|China|Buffett|Nvidia|DeepSeek|crude|rupee|dollar|trade deal|trade war"),
    ("market_recap", r"nifty|sensex|बाज़ार|बाजार|गेनर्स|लूज़र्स|\bmarket\b"),
    ("stock", r"."),
]


def get(endpoint: str, key: str, **params) -> dict:
    params["key"] = key
    with urllib.request.urlopen(API + endpoint + "?" + urllib.parse.urlencode(params), timeout=30) as r:
        return json.load(r)


def topic_of(title: str) -> str:
    text = re.sub(r"#\S+", "", title)  # "#stockmarket" on every title would make everything a market recap
    return next(name for name, rx in TOPICS if re.search(rx, text, re.I))


def seconds(iso: str) -> int:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 0)
    return h * 3600 + mi * 60 + s


def bucket_table(title: str, rows: list[dict], key) -> list[str]:
    groups = defaultdict(list)
    for r in rows:
        groups[key(r)].append(r)
    out = [f"### {title}", "", "| Bucket | Videos | Median views | Mean views | Best | Likes/1k views |",
           "|---|---:|---:|---:|---:|---:|"]
    for name, rs in sorted(groups.items(), key=lambda kv: -median(r["views"] for r in kv[1])):
        v = [r["views"] for r in rs]
        likes = sum(r["likes"] for r in rs)
        out.append(f"| {name} | {len(rs)} | {median(v):.0f} | {mean(v):.0f} | {max(v)} | "
                   f"{1000 * likes / max(1, sum(v)):.0f} |")
    return out + [""]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--handle", default="financetalk-ft")
    ap.add_argument("--max", type=int, default=300, help="most recent uploads to read")
    args = ap.parse_args()
    load_dotenv(".env")
    key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not key:
        sys.exit("YOUTUBE_API_KEY missing from .env")

    ch = get("channels", key, part="snippet,statistics,contentDetails", forHandle=args.handle)["items"][0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, token = [], None
    while len(ids) < args.max:
        page = get("playlistItems", key, part="contentDetails", playlistId=uploads, maxResults=50,
                   **({"pageToken": token} if token else {}))
        ids += [i["contentDetails"]["videoId"] for i in page["items"]]
        token = page.get("nextPageToken")
        if not token:
            break

    now = datetime.now(timezone.utc)
    rows = []
    for i in range(0, len(ids), 50):
        for v in get("videos", key, part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50]))["items"]:
            s, sn = v["statistics"], v["snippet"]
            at = datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00"))
            rows.append({"id": v["id"], "at": at, "title": sn["title"], "views": int(s.get("viewCount", 0)),
                         "likes": int(s.get("likeCount", 0)), "comments": int(s.get("commentCount", 0)),
                         "secs": seconds(v["contentDetails"]["duration"]), "age_days": (now - at).days})
    rows.sort(key=lambda r: r["at"])
    # Upload bursts: videos published within 10 minutes of another one compete with each other.
    for i, r in enumerate(rows):
        near = [o for o in rows if o is not r and abs((o["at"] - r["at"]).total_seconds()) <= 600]
        r["burst"] = "burst (2+ within 10 min)" if near else "spaced out"
        r["topic"] = topic_of(r["title"])
        r["emoji"] = "emoji in title" if EMOJI.search(r["title"]) else "no emoji"
        r["hashtag"] = "#shorts in title" if "#shorts" in r["title"].lower() else "no #shorts in title"
        r["week"] = r["at"].strftime("%G-W%V")

    st = ch["statistics"]
    views = [r["views"] for r in rows]
    top = max(rows, key=lambda r: r["views"]) if rows else None
    out = [f"# Channel snapshot: {ch['snippet']['title']} (@{args.handle}), {now:%Y-%m-%d %H:%M} UTC", "",
           f"- Subscribers {st.get('subscriberCount')}, total views {st.get('viewCount')}, videos {st.get('videoCount')}",
           f"- Read {len(rows)} uploads: median {median(views) if views else 0:.0f} views, mean {mean(views) if views else 0:.0f}",
           ]
    if top and sum(views):
        out.append(f"- Biggest video has {100 * top['views'] / sum(views):.0f}% of all views: \"{top['title']}\" "
                   f"({top['views']} views). Read medians, not means: one outlier moves every mean.")
    out += ["- Newer videos have had less time: compare videos of similar age.", ""]
    out += bucket_table("By topic (guessed from title)", rows, lambda r: r["topic"])
    out += bucket_table("By week", rows, lambda r: r["week"])
    out += bucket_table("Upload bursts", rows, lambda r: r["burst"])
    out += bucket_table("Emoji in title", rows, lambda r: r["emoji"])
    out += bucket_table("#shorts in title", rows, lambda r: r["hashtag"])
    out += ["### Every video, best first", "", "| Views | Likes | Comments | Age (d) | Sec | Topic | Title |",
            "|---:|---:|---:|---:|---:|---|---|"]
    for r in sorted(rows, key=lambda r: -r["views"]):
        out.append(f"| {r['views']} | {r['likes']} | {r['comments']} | {r['age_days']} | {r['secs']} | {r['topic']} | "
                   f"[{r['title'].replace('|', '/')}](https://youtube.com/shorts/{r['id']}) |")
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
