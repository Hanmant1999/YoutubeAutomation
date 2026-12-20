"""What people in India are searching right now, on YouTube and Google (free, no API key or quota).

- Google Trends rising queries: searches growing fastest over the last 7 days (value = growth in %,
  not search volume)
- Google Trends "trending now" feed: today's biggest searches in India, finance ones only
- search autocomplete on YouTube and Google: the popular ways people complete a phrase

None of these publish exact search counts. Every source may fail (rate limits) without stopping the run.
"""
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest

import requests

from ytauto.config import load_niche
from ytauto.newsroom.sources import topic_news
from ytauto.research.trends import rising_queries
from ytauto.story.seo import autocomplete

TRENDING_RSS = "https://trends.google.com/trending/rss?geo={geo}"
_NS = {"ht": "https://trends.google.com/trending/rss"}
_FINANCE = re.compile(
    r"\b(shares?|stocks?|nifty|sensex|ipos?|gmp|gold|silver|rupee|rbi|fed|sebi|bse|nse|dividend|mutual fund|sip|"
    r"market|bank|budget|gst|income tax|crude|inflation|interest rates?|quarterly results|q[1-4] results)\b"
    r"|शेयर|बाजार|निफ्टी|सेंसेक्स|आईपीओ|सोना|सोने|चांदी|रुपया|बैंक|बजट|महंगाई"
    r"|ಚಿನ್ನ|ಷೇರು|బంగారం|షేర్|தங்க|பங்கு|സ്വർണ|ഓഹരി|সোনার দাম|শেয়ার|સોના|શેર બજાર", re.I)
DEFAULT_SEEDS = ["share market", "stock market", "nifty", "ipo", "gold price"]


def trending_now(geo: str = "IN") -> list[dict]:
    """Today's trending Google searches that are about money/markets (judged by the search or its news)."""
    try:
        r = requests.get(TRENDING_RSS.format(geo=geo), timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception as e:  # noqa: BLE001 - best-effort signal
        print(f"  ! Google trending feed skipped: {type(e).__name__}: {e}")
        return []
    out = []
    for it in root.iter("item"):
        query = (it.findtext("title") or "").strip()
        news = [(n.text or "").strip() for n in it.findall(".//ht:news_item_title", _NS)]
        about = sum(bool(_FINANCE.search(t)) for t in news)
        # the search itself, or most of its news stories, must be about finance
        if query and (_FINANCE.search(query) or (news and about * 2 > len(news))):
            out.append({"query": query, "traffic": (it.findtext("ht:approx_traffic", "", _NS) or "").strip(),
                        "news": news[0] if news else ""})
    return out


def suggestions(seeds: list[str], per_seed: int = 8) -> dict[str, list[str]]:
    """{"youtube": [...], "google": [...]}: autocomplete phrases, taking turns between the seeds."""
    seeds = [s.strip() for s in seeds if s and s.strip()]
    jobs = [(site, ds, s) for site, ds in (("youtube", "yt"), ("google", "")) for s in seeds]
    if not jobs:
        return {"youtube": [], "google": []}
    with ThreadPoolExecutor(max_workers=6) as pool:
        found = list(pool.map(lambda j: autocomplete(j[2], "en", j[1])[:per_seed], jobs))
    out: dict[str, list[str]] = {"youtube": [], "google": []}
    for rank in range(per_seed):
        for (site, _, _), phrases in zip(jobs, found):
            if rank < len(phrases) and phrases[rank] not in out[site]:
                out[site].append(phrases[rank])
    return out


def _core(query: str) -> str:
    """'anjali labtech limited ipo gmp today' -> 'anjali labtech ipo': near-identical searches are one story."""
    return re.sub(r"\s+", " ", re.sub(r"\b(gmp|today|live|limited|ltd|news|allotment|status|latest|in india)\b", " ",
                                      query.lower())).strip()


def _rising_mixed(d: dict) -> list[str]:
    """Rising searches, seeds taking turns, so one busy seed doesn't fill the list."""
    by_seed: dict[str, list[str]] = {}
    for r in d["rising"]:
        by_seed.setdefault(r["seed"], []).append(r["query"])
    return list(dict.fromkeys(q for group in zip_longest(*by_seed.values()) for q in group if q))


def why_trending(d: dict, limit: int = 10) -> list[dict]:
    """The news behind the top searches: [{"query", "headlines": [...]}]. Searches with no news are left out."""
    queries: dict[str, str] = {}
    for q in [t["query"] for t in d["trending"]][:4] + _rising_mixed(d):
        core = _core(q)
        if core and "holiday" not in core and "tradingview" not in core:
            queries.setdefault(core, q)
    picked = list(queries.items())[:limit]
    with ThreadPoolExecutor(max_workers=5) as pool:
        found = list(pool.map(lambda kv: topic_news(kv[0], limit=3), picked))
    return [{"query": q, "headlines": h} for (_, q), h in zip(picked, found) if h]


def search_demand() -> dict:
    cfg = load_niche()
    d = cfg.get("demand") or {}
    if not d.get("enabled", True):
        return {"rising": [], "trending": [], "youtube": [], "google": [], "why": []}
    geo = cfg["channel"].get("region", "IN")
    seeds = d.get("seeds") or DEFAULT_SEEDS
    with ThreadPoolExecutor(max_workers=3) as pool:
        rising = pool.submit(rising_queries, seeds[:5], geo)   # Google Trends takes 5 per request
        trending = pool.submit(trending_now, geo)
        suggest = pool.submit(suggestions, seeds)
        d = {"rising": rising.result(), "trending": trending.result(), **suggest.result()}
    d["why"] = why_trending(d)
    return d


def phrases(d: dict, limit: int = 40) -> list[str]:
    """Flat list for tags/SEO: rising and trending searches first, then autocomplete."""
    rising = _rising_mixed(d)[:15]
    mixed = [p for pair in zip(d["youtube"], d["google"]) for p in pair]
    return list(dict.fromkeys(rising + [t["query"] for t in d["trending"]] + mixed))[:limit]


def as_text(d: dict) -> str:
    parts = []
    if d["trending"]:
        parts.append("Trending on Google in India today:\n" + "\n".join(
            f"- {t['query']} ({t['traffic'] or '?'} searches): {t['news'][:110]}" for t in d["trending"][:12]))
    if d["rising"]:
        parts.append("Rising on Google, last 7 days (growth, not volume):\n" + "\n".join(
            f"- {r['query']} (+{r['value']}%)" for r in d["rising"][:30]))
    if d["why"]:
        parts.append("Why they are searching (latest news for each search):\n" + "\n".join(
            f"- {w['query']}: " + " / ".join(h["title"][:110] for h in w["headlines"]) for w in d["why"]))
    for site, name in (("youtube", "YouTube"), ("google", "Google")):
        if d[site]:
            parts.append(f"Popular {name} searches (autocomplete): " + ", ".join(d[site][:30]))
    return "\n".join(parts) or "(not available today)"
