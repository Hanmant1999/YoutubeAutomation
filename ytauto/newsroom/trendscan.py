"""24-hour trend scan: what our niche talked about since yesterday, analysed before the day's Shorts are picked.

1. Scrape: every headline of the last 24 hours from ~17 RSS feeds (Google News searches per content pillar in
   English and Hindi, Business Standard, NDTV Profit, BusinessLine, Economic Times, Livemint). About 600 headlines.
2. Cluster (Gemini): headlines about the same event/company become one story, across Hindi and English.
   Off-niche stories are dropped.
3. Measure (code, so no number is invented): headlines, distinct outlets, Hindi coverage, age of the newest
   headline, momentum (rising / steady / fading), how many fast-growing finance Shorts on YouTube already cover
   it, and whether we covered it.
4. Analyse (Gemini as strategist): why it is trending, the retail-investor angle, a verdict per story
   (cover_now / lesson_angle / watch / skip) and a plan for this run's slots.

The brief goes into the editor's topic pick (PICK_PROMPT) and is saved as state/trend_brief.md (the latest scan)
and state/trend_history.csv (one row per story per scan, for weekly strategy reviews).
A failed scan never stops the daily run: the editor then picks from the headlines alone, as before.
"""
import csv
import re
from datetime import datetime
from urllib.parse import quote

from ytauto.newsroom import memory, sources, state
from ytauto.runtime import now_ist
from ytauto.story.gemini import generate_json

HOURS = 24
MAX_HEADLINES = 650          # sent to Gemini for clustering (newest first)
TOP_STORIES = 15             # stories analysed and shown to the editor
BRIEF = state.STATE / "trend_brief.md"
HISTORY = state.STATE / "trend_history.csv"
HISTORY_FIELDS = ["scanned_at", "rank", "story", "subject", "category", "headlines", "outlets", "hindi",
                  "newest_hours", "momentum", "yt_shorts", "covered_by_us", "verdict"]
VERDICTS = ["cover_now", "lesson_angle", "watch", "skip"]
_DEVANAGARI = re.compile("[\u0900-\u097F]")


def _gnews(query: str, hindi: bool = False) -> tuple[str, str]:
    lang = "hl=hi&gl=IN&ceid=IN:hi" if hindi else "hl=en-IN&gl=IN&ceid=IN:en"
    return ("Google News हिंदी" if hindi else "Google News",
            f"https://news.google.com/rss/search?q={quote(query + ' when:1d')}&{lang}")


# One Google News search per content pillar (each returns up to 100 headlines), plus outlets whose RSS is fresh.
# Moneycontrol's RSS was tested and is stale (no item under 24h); Zee Business Hindi's RSS does not parse.
EXTRA_FEEDS = [
    _gnews("IPO GMP OR IPO subscription OR IPO listing India"),
    _gnews("Q3 results shares OR stock jumps OR stock falls NSE"),
    _gnews("mutual fund SIP OR fixed deposit rates OR income tax India"),
    _gnews("RBI OR SEBI OR FII DII"),
    _gnews("आईपीओ", hindi=True),
    _gnews("शेयर उछला OR शेयर गिरा", hindi=True),
    _gnews("म्यूचुअल फंड OR सोना चांदी भाव OR FD", hindi=True),
    ("Business Standard", "https://www.business-standard.com/rss/markets-106.rss"),
    ("NDTV Profit", "https://feeds.feedburner.com/ndtvprofit-latest"),
    ("BusinessLine", "https://www.thehindubusinessline.com/markets/feeder/default.rss"),
    ("Economic Times", "https://economictimes.indiatimes.com/markets/ipos/fpos/rssfeeds/14655708.cms"),
    ("Economic Times", "https://economictimes.indiatimes.com/wealth/rssfeeds/837555174.cms"),
]

CLUSTER_PROMPT = """You sort news for "Finance Talk", a Hindi YouTube channel for Indian retail investors.
Below are the headlines of the last {hours} hours (English and Hindi), numbered, as "id. [source, age] title".

Group headlines that report the SAME story (same company, IPO, event or policy) into one story, whatever the
language or wording. Keep only stories that matter to Indian retail investors: Indian stocks and companies,
IPOs, Nifty/Sensex, sectors, mutual funds/SIP, FD/loan rates, tax, gold/silver, RBI/SEBI/government policy,
FII/DII flows, and global events that move Indian markets. Drop everything else (politics, sports, ads, generic
"stock market live" blogs with no single story, broker buy/sell recommendations).
Each headline id may belong to at most one story. A story may have one headline only if it is clearly big.
Return the {max_stories} biggest stories at most, biggest (most headlines) first.

{headlines}

Return ONLY JSON:
{{"stories":[{{"story":"short English description of the story","subject":"the one company/IPO/commodity/event
in English, e.g. Carlsberg India IPO, TCS, gold, RBI policy","category":"gold_silver|ipo|stock|market|rbi_macro|
personal_finance|global","headline_ids":[3,17,42]}}]}}"""

ANALYSE_PROMPT = """You are the strategist of "Finance Talk" (@financetalk-ft), a Hindi YouTube Shorts channel for
new Indian retail investors. It is {now} ({slot}). This run will publish {count} Short(s). Before the editor
picks topics, analyse what our niche talked about in the last {hours} hours.

STORIES (measured by code, trust these numbers): headlines = how many headlines in {hours}h; outlets = distinct
news sources; hindi = Hindi headlines; newest = hours since the newest headline (Shorts need news under
{max_age:g}h old); momentum = rising (more coverage in the last 6h than before) / steady / fading (nothing in the
last 6h); yt_shorts = fast-growing finance Shorts on YouTube about it in the last 48h (high = crowded, but also
proven demand); covered_by_us = our own uploads on the subject in the last 7 days.
{stories}

What India is searching right now:
{demand}

Our uploads of the last days (newest first, views so far):
{recent}

What works on our channel and how we position it:
{evidence}

For EACH story decide:
- why_trending: the CAUSE behind it, not a restatement of the story: what triggered it and why so many outlets
  and people care today (1 line, from the headlines only; "not stated in the headlines" if they give none).
- investor_angle: whose money it touches and how (holders, IPO applicants, SIP investors, borrowers ...).
- verdict: cover_now (big, fresh, we have an angle, not covered by us), lesson_angle (better as a durable lesson
  triggered by this news), watch (could become big; not yet or nothing fresh), skip (not our audience, too
  crowded with nothing to add, stale, or we covered it and nothing is new).
- angle: for cover_now / lesson_angle, the specific Short in one line (what the viewer learns), else "".
  Write it the way our channel speaks: calm and specific, no drama words ("बड़ा खेल", "बड़ा खतरा", "तूफानी",
  "धमाकेदार", "मेगा", "भूचाल"), and never "what should investors do / buy / sell": teach what to check instead.
- format: one of breaking_news, lesson, myth_vs_fact, poll, top_list, watching_week (for cover_now/lesson_angle).
Then plan this run: {count} slot(s), best first, each a different story and no two formats in a row, only
stories whose newest headline is under {max_age:g}h old.
Never recommend buying or selling anything.

Return ONLY JSON:
{{"mood":"2 sentences: the market mood of the last 24h and what retail investors are worried or excited about",
  "stories":[{{"id":1,"why_trending":"...","investor_angle":"...","verdict":"cover_now","angle":"...",
  "format":"breaking_news"}}],
  "plan":[{{"story_id":1,"format":"...","why":"one line"}}],
  "gaps":"1 line: a question many people search that no outlet answers simply (a lesson idea), or \\"\\""}}"""


def scrape(hours: int = HOURS) -> list[dict]:
    """All niche headlines of the last `hours`, de-duplicated, newest first."""
    return sources.news(max_age_hours=hours, limit=2000, feeds=sources.FEEDS + EXTRA_FEEDS)


def _is_hindi(text: str) -> bool:
    return len(_DEVANAGARI.findall(text)) > len(text) / 4


def cluster(headlines: list[dict]) -> list[dict]:
    """Stories with code-measured metrics, biggest first."""
    hs = headlines[:MAX_HEADLINES]
    listing = "\n".join(f"{i}. [{h['source']}, {h['hours_ago']:g}h] {h['title'][:150]}" for i, h in enumerate(hs, 1))
    reply = generate_json(CLUSTER_PROMPT.format(hours=HOURS, headlines=listing, max_stories=40),
                          temperature=0.2, expect="stories", lite=True)
    used: set[int] = set()
    stories = []
    for s in reply.get("stories") or []:
        ids = []
        for i in s.get("headline_ids") or []:
            try:
                i = int(i)
            except (TypeError, ValueError):
                continue
            if 1 <= i <= len(hs) and i not in used:
                used.add(i)
                ids.append(i)
        if not ids:
            continue
        items = sorted((hs[i - 1] for i in ids), key=lambda h: h["hours_ago"])
        ages = [float(h["hours_ago"]) for h in items]
        last6 = sum(a <= 6 for a in ages)
        before = len(ages) - last6
        momentum = ("fading" if last6 == 0 else
                    "rising" if last6 >= 2 and last6 / 6 > 1.5 * (before / max(HOURS - 6, 1)) else "steady")
        outlets = len({h["source"] for h in items})
        stories.append({
            "story": str(s.get("story") or "").strip(), "subject": str(s.get("subject") or "").strip(),
            "category": str(s.get("category") or "").strip(), "items": items,
            "headlines": len(items), "outlets": outlets, "hindi": sum(_is_hindi(h["title"]) for h in items),
            "newest_hours": min(ages), "momentum": momentum,
            "score": outlets + 0.5 * len(items) + (2 if momentum == "rising" else 0) - (2 if momentum == "fading" else 0),
        })
    stories.sort(key=lambda s: s["score"], reverse=True)
    return stories[:TOP_STORIES]


def _measure_against(stories: list[dict], shorts: list[dict], recent: list[dict]) -> None:
    for s in stories:
        subject = s["subject"] or s["story"]
        s["yt_shorts"] = sum(memory.same_subject(subject, v["title"]) for v in shorts)
        s["covered_by_us"] = sum(memory.same_subject(subject, r["title"]) for r in recent if r["hours_ago"] <= 168)


def _evidence_text() -> str:
    from ytauto.newsroom.editor import SKILLS_DIR
    parts = []
    for name in ("2-niche-positioning.md", "5-channel-evidence.md"):
        f = SKILLS_DIR / name
        if f.exists():
            parts.append(re.sub(r"<!--.*?-->", "", f.read_text(encoding="utf-8"), flags=re.S).strip())
    return "\n\n".join(parts) or "(none)"


def analyse(stories: list[dict], count: int, slot: str, demand_text: str, recent_text: str) -> dict:
    rows = []
    for k, s in enumerate(stories, 1):
        sample = "; ".join(f"[{h['source']}, {h['hours_ago']:g}h] {h['title'][:120]}" for h in s["items"][:4])
        rows.append(f"{k}. {s['story']} | subject {s['subject']} | {s['category']} | headlines {s['headlines']} | "
                    f"outlets {s['outlets']} | hindi {s['hindi']} | newest {s['newest_hours']:g}h | {s['momentum']} | "
                    f"yt_shorts {s['yt_shorts']} | covered_by_us {s['covered_by_us']}\n   headlines: {sample}")
    from ytauto.config import load_niche
    max_age = float(load_niche().get("daily", {}).get("max_news_age_hours", 6))
    reply = generate_json(ANALYSE_PROMPT.format(now=f"{now_ist():%A %d %B %Y, %H:%M} IST", slot=slot, count=count,
                                                hours=HOURS, max_age=max_age, stories="\n".join(rows),
                                                demand=demand_text, recent=recent_text, evidence=_evidence_text()),
                          temperature=0.4, expect="stories")
    by_id = {}
    for a in reply.get("stories") or []:
        try:
            by_id[int(a.get("id"))] = a
        except (TypeError, ValueError):
            continue
    for k, s in enumerate(stories, 1):
        a = by_id.get(k, {})
        s["verdict"] = a.get("verdict") if a.get("verdict") in VERDICTS else "watch"
        for key in ("why_trending", "investor_angle", "angle", "format"):
            s[key] = str(a.get(key) or "").strip()
    plan = []
    for p in reply.get("plan") or []:
        try:
            k = int(p.get("story_id"))
        except (TypeError, ValueError):
            continue
        if 1 <= k <= len(stories):
            plan.append({"story": k, "format": str(p.get("format") or ""), "why": str(p.get("why") or "")})
    return {"mood": str(reply.get("mood") or "").strip(), "plan": plan[:count], "gaps": str(reply.get("gaps") or "")}


def render(stories: list[dict], analysis: dict, scanned: int, slot: str) -> str:
    """The brief: for the editor's prompt, the run summary and state/trend_brief.md."""
    out = [f"# 24-hour trend brief ({now_ist():%d %b %Y %H:%M} IST, {slot})", "",
           f"{scanned} headlines scanned from the last {HOURS} hours, grouped into stories.", ""]
    if analysis.get("mood"):
        out += [f"**Mood:** {analysis['mood']}", ""]
    out += ["| # | Story | Category | Headlines | Outlets | Hindi | Newest | Momentum | YT Shorts | Ours (7d) | Verdict |",
            "|---:|---|---|---:|---:|---:|---:|---|---:|---:|---|"]
    for k, s in enumerate(stories, 1):
        out.append(f"| {k} | {s['story'].replace('|', '/')} | {s['category']} | {s['headlines']} | {s['outlets']} | "
                   f"{s['hindi']} | {s['newest_hours']:g}h | {s['momentum']} | {s['yt_shorts']} | {s['covered_by_us']} | "
                   f"{s.get('verdict', '')} |")
    out.append("")
    for k, s in enumerate(stories, 1):
        if s.get("verdict") in ("cover_now", "lesson_angle"):
            out += [f"**{k}. {s['story']}** ({s['verdict']}, {s.get('format') or '-'})",
                    f"- Why trending: {s.get('why_trending', '')}",
                    f"- Investor angle: {s.get('investor_angle', '')}",
                    f"- Short: {s.get('angle', '')}", ""]
    if analysis.get("plan"):
        out += ["**Plan for this run (best first):**"]
        out += [f"{n}. Story {p['story']} ({stories[p['story'] - 1]['subject'] or stories[p['story'] - 1]['story']}), "
                f"{p['format']}: {p['why']}" for n, p in enumerate(analysis["plan"], 1)]
        out.append("")
    if analysis.get("gaps"):
        out += [f"**Unanswered question (lesson idea):** {analysis['gaps']}", ""]
    return "\n".join(out)


def _save(brief: str, stories: list[dict]) -> None:
    state.STATE.mkdir(exist_ok=True)
    BRIEF.write_text(brief + "\n", encoding="utf-8")
    new = not HISTORY.exists()
    with open(HISTORY, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=HISTORY_FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        stamp = datetime.now(now_ist().tzinfo).isoformat(timespec="minutes")
        for k, s in enumerate(stories, 1):
            w.writerow({**s, "scanned_at": stamp, "rank": k})


def headlines_for_editor(stories: list[dict], per_story: int = 3) -> list[dict]:
    """The newest headlines of the stories worth covering, so the editor can cite them (and they get fact-checked)."""
    out = []
    for s in stories:
        if s.get("verdict") in ("cover_now", "lesson_angle", "watch"):
            out += [{**h, "story": s["story"]} for h in s["items"][:per_story]]
    return out


def scan(research: dict, recent: list[dict], count: int, slot: str, save: bool = True) -> dict:
    """{'brief': markdown, 'stories': [...], 'headlines': [...]}; raises on failure (the caller carries on)."""
    from ytauto.newsroom import demand
    print(f"> Trend scan: last {HOURS}h of niche news")
    heads = scrape()
    print(f"  {len(heads)} headlines from {len(sources.FEEDS) + len(EXTRA_FEEDS)} feeds")
    stories = cluster(heads)
    _measure_against(stories, research.get("shorts") or [], recent)
    searches = research.get("searches")
    demand_text = demand.as_text(searches) if searches else "(not available today)"
    analysis = analyse(stories, count, slot, demand_text, memory.as_text(recent))
    brief = render(stories, analysis, len(heads), slot)
    for k, s in enumerate(stories, 1):
        print(f"  {k:>2}. [{s['verdict']:<12}] {s['headlines']:>3} headlines, {s['outlets']:>2} outlets, "
              f"{s['momentum']:<7} {s['story'][:70]}")
    if save:
        _save(brief, stories)
    return {"brief": brief, "stories": stories, "headlines": headlines_for_editor(stories)}
