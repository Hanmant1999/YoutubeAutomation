"""YouTube Data API v3 research client, with quota accounting.

Quota costs (default 10,000 units/day): search.list = 100, videos.list = 1, channels.list = 1.
A video upload later costs ~1,600, so keep research well under ~3,000 units/day.
"""
import re

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SHORT_MAX_SECONDS = 180  # Shorts can be up to 3 minutes; duration is an approximation of "is a Short"

_DURATION_RE = re.compile(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")


def parse_duration(iso: str) -> int:
    m = _DURATION_RE.fullmatch(iso or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def _chunks(items, n=50):
    for i in range(0, len(items), n):
        yield items[i:i + n]


class YouTubeResearch:
    def __init__(self, api_key: str):
        self.yt = build("youtube", "v3", developerKey=api_key, cache_discovery=False)
        self.units = 0

    def trending(self, region: str, category_id=None, max_results: int = 50) -> list[dict]:
        params = dict(part="snippet,statistics,contentDetails", chart="mostPopular",
                      regionCode=region, maxResults=min(max_results, 50))
        if category_id is not None:
            params["videoCategoryId"] = str(category_id)
        self.units += 1
        try:
            resp = self.yt.videos().list(**params).execute()
        except HttpError as e:  # some region/category combos have no chart
            print(f"  ! trending category {category_id}: {e.reason if hasattr(e, 'reason') else e}")
            return []
        return [self._parse_video(v) for v in resp.get("items", [])]

    def search_ids(self, query: str, region: str, language: str, published_after: str,
                   max_results: int = 25) -> list[str]:
        self.units += 100
        resp = self.yt.search().list(
            part="id", q=query, type="video", regionCode=region, relevanceLanguage=language,
            publishedAfter=published_after, order="viewCount", maxResults=min(max_results, 50),
        ).execute()
        return [it["id"]["videoId"] for it in resp.get("items", []) if it.get("id", {}).get("videoId")]

    def videos(self, ids: list[str]) -> list[dict]:
        out = []
        for chunk in _chunks(list(dict.fromkeys(ids))):
            self.units += 1
            resp = self.yt.videos().list(part="snippet,statistics,contentDetails", id=",".join(chunk)).execute()
            out.extend(self._parse_video(v) for v in resp.get("items", []))
        return out

    def channel_subscribers(self, channel_ids: list[str]) -> dict[str, int | None]:
        subs: dict[str, int | None] = {}
        for chunk in _chunks(list(dict.fromkeys(channel_ids))):
            self.units += 1
            resp = self.yt.channels().list(part="statistics", id=",".join(chunk)).execute()
            for c in resp.get("items", []):
                st = c.get("statistics", {})
                subs[c["id"]] = None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0))
        return subs

    @staticmethod
    def _parse_video(v: dict) -> dict:
        sn, st = v.get("snippet", {}), v.get("statistics", {})
        dur = parse_duration(v.get("contentDetails", {}).get("duration", ""))
        return {
            "video_id": v["id"],
            "title": sn.get("title", ""),
            "channel_id": sn.get("channelId", ""),
            "channel_title": sn.get("channelTitle", ""),
            "published_at": sn.get("publishedAt", ""),
            "duration_s": dur,
            "is_short": int(0 < dur <= SHORT_MAX_SECONDS),
            "views": int(st.get("viewCount", 0)),
            "likes": int(st.get("likeCount", 0)),
            "comments": int(st.get("commentCount", 0)),
        }
