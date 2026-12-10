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

WRITE = """You are a YouTube Shorts growth expert for Indian audiences ({today}). Rewrite this Short's
title, description and tags. Stay truthful to the video: no clickbait lies, no fake claims.

How Shorts really get views (apply this):
- Almost all Shorts views come from the Shorts FEED, not search. The feed tests each new Short on a few
  viewers; it spreads if they watch instead of swiping. The title is read by viewers who pause, in
  search, and when the Short is shared, so it must read like a person talking, not a keyword list.
- Search phrases help a Short get found in search and suggested next to similar videos, but only when
  they sit naturally in the title and the first description line.
- Each Short is seen by strangers who never saw the earlier parts: the title must promise a complete,
  emotional mini-story on its own (conflict + outcome or a sharp question), with "Part N" at the end only.

VIDEO: {summary}
LANGUAGE: {language}   TOPIC: {topic}   PART OF A SERIES: {is_series}

CURRENT TITLE: {title}
CURRENT DESCRIPTION:
{description}
CURRENT TAGS: {tags}

WHAT WORKED AND WHAT DID NOT ON THIS CHANNEL (title | views | views per hour | tags):
{channel}

WHAT PEOPLE ARE TYPING IN YOUTUBE SEARCH RIGHT NOW (autocomplete: raw, many are unrelated, pick only
the ones that truly describe this video):
{phrases}

SHORTS ON THIS TOPIC WINNING THIS FORTNIGHT (title | views | views per hour | their tags):
{winners}

Rules:
- title: 35-60 characters (hard max 80). Conversational, the way Indian viewers talk and type:
  romanized Hinglish unless the channel's winners show Devanagari works better. Build it on the
  conflict and the outcome/question with a character ("Manager ne nahi suni, par is ladki ne chor pakad
  liya!"), include one real search phrase only if it fits naturally. Copy the STYLE (not the words) of
  this channel's best performer and of the winning Shorts. Never: a "Keyword Keyword:" prefix, two
  languages joined with "|", generic words like "रोमांचक हिंदी नैतिक कहानी", ALL CAPS, "#shorts" in the
  title, more than 1 emoji, < or >. If it is part of a series, end with " | Part N".
- description (in the video's language, max 800 characters):
  line 1: the hook, one sentence that contains the main search phrase (it shows in search results);
  lines 2-3: what happens / the lesson, weaving in 2-4 search phrases naturally (no lists of keywords);
  KEEP every link, @mention, credit, disclaimer and "Part n of N"/playlist line from the current
  description, word for word; for a series part add "Watch all parts on the channel.";
  last line: 3-4 hashtags, the first is #shorts, the others are the main topics.
- tags: 6-12 tags that describe THIS video, most important first. Use autocomplete phrases only when
  they match the video's actual content: a tag about a different story (other objects, characters,
  genres like horror or saas-bahu when the video is not that) hurts. Mix Hinglish and Devanagari forms.
- hashtags: the 3-4 hashtags used on the last line of the description.
- why: one sentence in English: the hook you chose and the search phrases you targeted.

Return ONLY JSON: {{"title": "...", "description": "...", "tags": ["..."], "hashtags": ["#shorts", "..."],
"why": "..."}}
"""


def _clean(text: str) -> str:
    return str(text).replace("<", "‹").replace(">", "›").strip()  # YouTube rejects < and >


def rewrite(v: dict, info: dict, phrases: list[str], winners: list[dict], channel: str = "") -> dict:
    sn = v["snippet"]
    win = "\n".join(f"- {w['title']} | {w['views']:,} | {w['views_per_hour']:,}/h | {', '.join(w['tags'][:8])}"
                    for w in winners[:12]) or "(not researched in light mode)"
    new = generate_json(WRITE.format(
        today=now_ist().strftime("%d %B %Y"), summary=info.get("summary", ""), language=info.get("language", ""),
        topic=info.get("topic", ""), is_series=info.get("is_series", False), title=sn.get("title", ""),
        description=sn.get("description", "") or "(empty)", tags=", ".join(sn.get("tags", [])) or "(none)",
        phrases="\n".join(phrases) or "(none found)", winners=win,
        channel=channel or "(no other videos yet)"), temperature=0.6)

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
    # Only Gemini's chosen tags: raw autocomplete is full of phrases about other videos.
    tags = _fit_tags([_clean(t) for t in (new.get("tags") or [])][:15], limit=480) or sn.get("tags", [])
    return {"title": title, "description": desc, "tags": tags, "hashtags": hashtags, "why": new.get("why", "")}


# ---------- 4. learn from the channel itself ----------

# YouTube's default category is 22 (People & Blogs); animated stories belong in Film & Animation.
DEFAULT_CATEGORY = {"story": "1"}


def _age_h(published: str) -> float:
    t = datetime.fromisoformat(published.replace("Z", "+00:00"))
    return max((datetime.now(timezone.utc) - t).total_seconds() / 3600, 0.1)


def channel_uploads(yt, n: int = 25) -> list[dict]:
    """The channel's latest uploads with views per hour (2 units)."""
    ch = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]
    pl = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(part="contentDetails", playlistId=pl, maxResults=n).execute().get("items", [])
    ids = [i["contentDetails"]["videoId"] for i in items]
    if not ids:
        return []
    out = []
    for v in yt.videos().list(part="snippet,statistics", id=",".join(ids)).execute().get("items", []):
        sn = v["snippet"]
        views = int(v.get("statistics", {}).get("viewCount", 0) or 0)
        age = _age_h(sn["publishedAt"])
        out.append({"id": v["id"], "title": sn["title"], "views": views, "age_h": age,
                    "published": sn["publishedAt"], "views_per_hour": round(views / age, 1),
                    "tags": sn.get("tags", [])})
    return out


def channel_context(uploads: list[dict]) -> str:
    """Best and worst of the channel's own Shorts, so the rewrite copies what already works here."""
    old = [u for u in uploads if u["age_h"] >= 6]  # younger ones have not been tested by the feed yet
    if len(old) < 2:
        return ""
    old.sort(key=lambda u: u["views_per_hour"], reverse=True)
    row = lambda u: f"{u['title']} | {u['views']:,} | {u['views_per_hour']}/h | {', '.join(u['tags'][:8]) or '-'}"  # noqa: E731
    best, worst = old[:3], [u for u in old[-3:] if u not in old[:3]]
    lines = ["Best performers:"] + [f"- {row(u)}" for u in best]
    if worst:
        lines += ["Weakest (avoid their style):"] + [f"- {row(u)}" for u in worst]
    if max(u["views"] for u in old) < 100:
        lines.append("(The channel is new and these numbers are small: treat them as a hint, not proof.)")
    return "\n".join(lines)


def diagnose(uploads: list[dict]) -> list[str]:
    """Things outside the metadata that hold views back: upload spacing, upload hour, untested Shorts."""
    tips = []
    times = sorted(datetime.fromisoformat(u["published"].replace("Z", "+00:00")) for u in uploads)
    close = sum(1 for a, b in zip(times, times[1:]) if (b - a).total_seconds() < 3 * 3600)
    if close:
        tips.append(f"{close + 1} Shorts went up less than 3 hours apart. A new channel's Shorts are tested one "
                    "at a time, so the later ones wait. Space uploads 4+ hours apart (1-2 a day).")
    ist = [(datetime.fromisoformat(u["published"].replace("Z", "+00:00")) + timedelta(hours=5, minutes=30)).hour
           for u in uploads[:10]]
    night = sum(1 for h in ist if h < 7)
    if night:
        tips.append(f"{night} recent upload(s) went public between midnight and 7 AM IST, when the Indian audience "
                    "is asleep. Publish around 12-2 PM or 6-9 PM IST.")
    zero = [u for u in uploads if u["views"] == 0 and u["age_h"] >= 12]
    if zero:
        tips.append(f"{len(zero)} Short(s) still have 0 views after 12+ hours: the feed has not tested them yet. "
                    "Don't delete or re-upload (duplicates get suppressed); retitle them and give them 48 hours.")
    return tips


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

    uploads, channel, tips = [], "", []
    try:
        uploads = channel_uploads(yt)
        units += 3
        channel = channel_context(uploads)
        tips = diagnose(uploads)
        if channel:
            print("What works on this channel:\n" + channel)
    except Exception as e:  # noqa: BLE001
        print(f"  ! could not read the channel's uploads: {e}")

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
            new = rewrite(v, info, phrases, winners, channel)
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
            if sn["categoryId"] == "22" and DEFAULT_CATEGORY.get(profile):
                body_sn["categoryId"] = DEFAULT_CATEGORY[profile]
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
    report = _report(results, units, profile, tips)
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


def _report(results: list[dict], units: int, profile: str, tips: list[str] | None = None) -> str:
    done = sum(r.get("status") == "updated" for r in results)
    out = [f"# Shorts SEO optimizer — {now_ist():%d %b %Y %H:%M} IST", "",
           f"Channel: **{PROFILES[profile]['name']}** · videos: {len(results)} · updated: {done} · "
           f"YouTube API units used: ~{units} of 10,000", ""]
    if tips:
        out += ["### Beyond titles and tags", ""] + [f"- {t}" for t in tips] + [""]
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
