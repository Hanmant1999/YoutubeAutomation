"""Optimize the title, description and tags of existing YouTube videos/Shorts for search.

For each link:
  1. read the video's current details (videos.list: 1 unit per 50 videos)
  2. Gemini watches the video (public videos; otherwise reads its current text) and lists the phrases
     a viewer would type to find it
  3. research what is being searched and what is winning right now:
       - YouTube search autocomplete for those phrases (free, no quota)
       - full mode: the most-viewed Shorts on the topic from the last 14 days (search.list: 100 units)
  4. Gemini rewrites title, description, tags and hashtags using those real phrases
  5. apply: videos.update (50 units). The old details are kept in backup.json and in the report.

Quota per video: ~51 units (light) or ~152 units (full). Only videos on the signed-in channel can be
changed; links to other channels get suggestions only.
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ytauto.config import DATA_DIR
from ytauto.publish.uploader import EDIT_SCOPES, PROFILES, SCOPES, youtube
from ytauto.runtime import now_ist
from ytauto.story.gemini import GeminiError, generate_json
from ytauto.story.seo import _fit_tags, autocomplete

_ID = re.compile(r"(?:v=|youtu\.be/|/shorts/|/live/|/embed/|/v/)([A-Za-z0-9_-]{11})")
_BARE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def parse_ids(text: str) -> list[str]:
    """Video ids from links separated by commas, spaces or new lines (order kept, duplicates dropped)."""
    ids, bad = [], []
    for tok in re.split(r"[,\s]+", text.strip()):
        if not tok:
            continue
        m = _ID.search(tok)
        vid = m.group(1) if m else (tok if _BARE.match(tok) else None)
        (ids if vid else bad).append(vid or tok)
    if bad:
        print(f"  ! not a YouTube video link, ignored: {', '.join(bad)}")
    return list(dict.fromkeys(ids))


# ---------- 1. understand ----------

UNDERSTAND = """You are a YouTube SEO researcher for Indian audiences. {source}

CURRENT TITLE: {title}
CURRENT DESCRIPTION: {description}
CURRENT TAGS: {tags}

Work out what this video really is and how viewers would search for it. Return ONLY JSON:
{{"summary": "2-3 sentences on what happens in the video / what it teaches",
  "language": "language of the video's speech and on-screen text, e.g. Hindi, Hinglish, English, Marathi",
  "hl": "two-letter code for YouTube search in that language: hi, en, mr, ta, te, bn, gu, kn, ml, pa",
  "topic": "the niche in 2-4 words, e.g. 'horror story', 'stock market news', 'moral story for kids'",
  "is_series": true or false (is it 'Part N' of a series),
  "seed_queries": ["6-8 short search phrases (2-4 words) a viewer would type to find this video,
                    most important first; mix the video's language and romanized words the way Indians
                    really type, e.g. 'bhoot ki kahani', 'horror story hindi', 'chudail wali kahani'"]}}
"""


def understand(v: dict) -> dict:
    sn = v["snippet"]
    fields = dict(title=sn.get("title", ""), description=sn.get("description", "")[:1500],
                  tags=", ".join(sn.get("tags", [])) or "(none)")
    url = f"https://www.youtube.com/watch?v={v['id']}"
    if v.get("status", {}).get("privacyStatus") == "public":
        try:
            return generate_json(UNDERSTAND.format(source="Watch the attached video carefully.", **fields),
                                 temperature=0.4, video_url=url)
        except GeminiError as e:
            print(f"  ! Gemini could not watch the video ({str(e)[:120]}); using its current text")
    return generate_json(UNDERSTAND.format(
        source="You cannot watch the video (it is not public): judge it from its current details.", **fields),
        temperature=0.4)


# ---------- 2. research ----------

def search_phrases(seeds: list[str], hl: str, limit: int = 60) -> list[str]:
    """Seeds plus what YouTube autocompletes for them: what people are typing right now."""
    seen, out = set(), []
    for q in seeds:
        for s in [q] + autocomplete(q, hl):
            k = s.lower().strip()
            if k and k not in seen:
                seen.add(k)
                out.append(s.strip())
    return out[:limit]


def winning_shorts(yt, query: str, hl: str, days: int = 14, n: int = 15) -> list[dict]:
    """The most-viewed Shorts for `query` published in the last `days` days in India (101 units)."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    r = yt.search().list(part="id", q=query, type="video", videoDuration="short", publishedAfter=since,
                         regionCode="IN", relevanceLanguage=hl, order="viewCount", maxResults=n).execute()
    ids = [i["id"]["videoId"] for i in r.get("items", []) if i.get("id", {}).get("videoId")]
    if not ids:
        return []
    now = datetime.now(timezone.utc)
    out = []
    for v in yt.videos().list(part="snippet,statistics", id=",".join(ids)).execute().get("items", []):
        sn = v["snippet"]
        age_h = max((now - datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00"))).total_seconds() / 3600, 1)
        views = int(v.get("statistics", {}).get("viewCount", 0) or 0)
        out.append({"title": sn["title"], "views": views, "views_per_hour": round(views / age_h),
                    "tags": sn.get("tags", [])[:15]})
    out.sort(key=lambda x: x["views_per_hour"], reverse=True)
    return out


# ---------- 3. rewrite ----------

WRITE = """You are a YouTube Shorts SEO expert for Indian audiences ({today}). Rewrite this video's
title, description and tags so it gets found in YouTube search and suggested next to the Shorts that
are winning right now. Stay truthful to the video: no clickbait lies, no fake claims.

VIDEO: {summary}
LANGUAGE: {language}   TOPIC: {topic}   PART OF A SERIES: {is_series}

CURRENT TITLE: {title}
CURRENT DESCRIPTION:
{description}
CURRENT TAGS: {tags}

WHAT PEOPLE ARE TYPING IN YOUTUBE SEARCH RIGHT NOW (autocomplete, most relevant first):
{phrases}

SHORTS ON THIS TOPIC WINNING THIS FORTNIGHT (title | views | views per hour | their tags):
{winners}

Rules:
- title: 40-70 characters (hard max 95). Put the strongest real search phrase in the first 3-4 words,
  then a curiosity hook. Write in the video's language the way Indians search (romanized words may be
  mixed in). Keep "Part N" / "भाग N" if the current title has it. No ALL-CAPS sentences, no emoji spam
  (max 1 emoji), no "#shorts" in the title, no < or > characters.
- description (in the video's language, max 1,200 characters):
  line 1-2: a hook that repeats the main search phrase naturally (this shows in search results);
  then 2-3 short lines on what the viewer gets, weaving in 4-6 of the search phrases naturally;
  KEEP every link, @mention, credit, disclaimer and "Part n of N"/playlist line from the current
  description, word for word;
  last line: 3-5 hashtags, the first is #shorts, the others are the main searched topics.
- tags: 15-25 tags, most important first: exact search phrases from the list above, the topic in the
  video's language and in romanized form, 2-3 broad tags. Only relevant ones. Under 450 characters total.
- hashtags: the 3-5 hashtags used on the last line of the description.
- why: one sentence in English on which search phrases you targeted and why.

Return ONLY JSON: {{"title": "...", "description": "...", "tags": ["..."], "hashtags": ["#shorts", "..."],
"why": "..."}}
"""


def _clean(text: str) -> str:
    return str(text).replace("<", "‹").replace(">", "›").strip()  # YouTube rejects < and >


def rewrite(v: dict, info: dict, phrases: list[str], winners: list[dict]) -> dict:
    sn = v["snippet"]
    win = "\n".join(f"- {w['title']} | {w['views']:,} | {w['views_per_hour']:,}/h | {', '.join(w['tags'][:8])}"
                    for w in winners[:12]) or "(not researched in light mode)"
    new = generate_json(WRITE.format(
        today=now_ist().strftime("%d %B %Y"), summary=info.get("summary", ""), language=info.get("language", ""),
        topic=info.get("topic", ""), is_series=info.get("is_series", False), title=sn.get("title", ""),
        description=sn.get("description", "") or "(empty)", tags=", ".join(sn.get("tags", [])) or "(none)",
        phrases="\n".join(phrases) or "(none found)", winners=win), temperature=0.6)

    title = _clean(new.get("title") or sn["title"])
    title = re.sub(r"\s*#shorts\b", "", title, flags=re.I).strip()[:100]
    hashtags = [h if str(h).startswith("#") else f"#{h}" for h in (new.get("hashtags") or [])]
    hashtags = [h.replace(" ", "") for h in hashtags][:5] or ["#shorts"]
    desc = _clean(new.get("description") or sn.get("description", ""))
    if not re.search(r"#\w", desc.splitlines()[-1] if desc else ""):
        desc += "\n\n" + " ".join(hashtags)
    # Never lose a link from the old description, even if Gemini dropped it.
    lost = [u for u in re.findall(r"https?://\S+", sn.get("description", "")) if u not in desc]
    if lost:
        desc += "\n\n" + "\n".join(lost)
    if len(desc.encode("utf-8")) > 4900:
        desc = desc.encode("utf-8")[:4900].decode("utf-8", "ignore")
    tags = _fit_tags([_clean(t) for t in (new.get("tags") or [])] + phrases[:10], limit=480)
    return {"title": title, "description": desc, "tags": tags, "hashtags": hashtags, "why": new.get("why", "")}


# ---------- run ----------

def run_optimize(links: str, profile: str = "story", apply: bool = True, research: str = "full") -> int:
    ids = parse_ids(links)
    if not ids:
        print("No YouTube video links given.")
        return 1
    yt = youtube(profile, tuple(EDIT_SCOPES if apply else SCOPES))
    units = 0
    me = yt.channels().list(part="id,snippet", mine=True).execute().get("items", [])
    units += 1
    my_id = me[0]["id"] if me else ""
    print(f"Signed in as: {me[0]['snippet']['title'] if me else 'no channel'} ({my_id}) [{profile}]")

    videos = []
    for i in range(0, len(ids), 50):
        videos += yt.videos().list(part="snippet,status,statistics", id=",".join(ids[i:i + 50])).execute()["items"]
        units += 1
    found = {v["id"] for v in videos}
    for vid in ids:
        if vid not in found:
            print(f"  ! {vid}: not found (deleted, or private on another channel)")

    out_dir = DATA_DIR / "optimize" / now_ist().strftime("%Y-%m-%d_%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    backup, results = [], []

    for n, v in enumerate(videos, 1):
        sn = v["snippet"]
        own = sn.get("channelId") == my_id
        print(f"\n[{n}/{len(videos)}] {v['id']}  {sn['title']}")
        r = {"id": v["id"], "url": f"https://youtube.com/shorts/{v['id']}", "own": own,
             "views": int(v.get("statistics", {}).get("viewCount", 0) or 0),
             "old": {"title": sn["title"], "description": sn.get("description", ""), "tags": sn.get("tags", [])}}
        try:
            info = understand(v)
            hl = str(info.get("hl") or "hi")[:2].lower()
            seeds = [s for s in (info.get("seed_queries") or []) if isinstance(s, str) and s.strip()][:8]
            print(f"  topic: {info.get('topic')} | language: {info.get('language')} | seeds: {', '.join(seeds)}")
            phrases = search_phrases(seeds, hl)
            print(f"  {len(phrases)} search phrases from YouTube autocomplete")
            winners = []
            if research == "full" and seeds:
                try:
                    winners = winning_shorts(yt, seeds[0], hl)
                    units += 101
                    print(f"  {len(winners)} winning Shorts for '{seeds[0]}' (last 14 days)")
                except Exception as e:  # noqa: BLE001
                    print(f"  ! competitor search failed: {e}")
            new = rewrite(v, info, phrases, winners)
            r.update(new=new, research={"seeds": seeds, "phrases": phrases[:25],
                                        "winners": [w["title"] for w in winners[:5]]})
            print(f"  new title: {new['title']}")
        except Exception as e:  # noqa: BLE001
            r["status"] = f"failed: {e}"
            print(f"  ! {r['status']}")
            results.append(r)
            continue

        if not own:
            r["status"] = "suggestion only (video is on another channel)"
        elif not apply:
            r["status"] = "preview (not applied)"
        else:
            body_sn = {"title": new["title"], "description": new["description"], "tags": new["tags"],
                       "categoryId": sn["categoryId"]}
            for k in ("defaultLanguage", "defaultAudioLanguage"):  # update replaces the whole snippet
                if sn.get(k):
                    body_sn[k] = sn[k]
            if not body_sn.get("defaultLanguage") and hl:
                body_sn["defaultLanguage"] = hl
            backup.append({"id": v["id"], "snippet": {k: sn.get(k) for k in
                           ("title", "description", "tags", "categoryId", "defaultLanguage", "defaultAudioLanguage")}})
            (out_dir / "backup.json").write_text(json.dumps(backup, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                yt.videos().update(part="snippet", body={"id": v["id"], "snippet": body_sn}).execute()
                units += 50
                r["status"] = "updated"
                print("  ✅ updated on YouTube")
            except Exception as e:  # noqa: BLE001
                r["status"] = f"update failed: {e}"
                print(f"  ! {r['status']}")
        results.append(r)

    (out_dir / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    report = _report(results, units, profile)
    (out_dir / "report.md").write_text(report, encoding="utf-8")
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(report)
    print(f"\nYouTube API units used: ~{units}. Report: {out_dir / 'report.md'}")
    return 0 if all(not str(r.get("status", "")).startswith(("failed", "update failed")) for r in results) else 1


def restore(backup_file: Path, profile: str = "story") -> None:
    """Put back the details saved in a backup.json (50 units per video)."""
    yt = youtube(profile, tuple(EDIT_SCOPES))
    for b in json.loads(backup_file.read_text(encoding="utf-8")):
        sn = {k: v for k, v in b["snippet"].items() if v}
        yt.videos().update(part="snippet", body={"id": b["id"], "snippet": sn}).execute()
        print(f"  restored {b['id']}: {sn['title']}")


def _report(results: list[dict], units: int, profile: str) -> str:
    done = sum(r.get("status") == "updated" for r in results)
    out = [f"# Shorts SEO optimizer — {now_ist():%d %b %Y %H:%M} IST", "",
           f"Channel: **{PROFILES[profile]['name']}** · videos: {len(results)} · updated: {done} · "
           f"YouTube API units used: ~{units} of 10,000", ""]
    for r in results:
        out += [f"## {r['old']['title']}", "", f"{r['url']} · {r['views']:,} views · **{r.get('status')}**", ""]
        new = r.get("new")
        if not new:
            continue
        out += [f"_{new['why']}_", "",
                "| | Before | After |", "|---|---|---|",
                f"| Title | {_cell(r['old']['title'])} | {_cell(new['title'])} |",
                f"| Tags | {_cell(', '.join(r['old']['tags']) or '—')} | {_cell(', '.join(new['tags']))} |", "",
                "<details><summary>New description</summary>", "", "```", new["description"], "```", "</details>",
                "<details><summary>Old description</summary>", "", "```", r["old"]["description"] or "(empty)",
                "```", "</details>", "",
                f"Search phrases used: {', '.join(r['research']['phrases'][:15])}", ""]
    return "\n".join(out) + "\n"


def _cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")
