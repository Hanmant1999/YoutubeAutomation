"""SEO metadata for each part: title, description, tags, hashtags, pinned comment.

Keywords come from YouTube's own search autocomplete (what people are typing right now,
free, no key), then Gemini writes the metadata using those real phrases.
"""
import json
import re

import requests

from ytauto.story.gemini import generate_json
from ytauto.story.screenplay import LANGUAGES

SUGGEST = "https://suggestqueries.google.com/complete/search"
GENERIC = {
    "hi": ["hindi kahani", "hindi kahaniya", "moral stories in hindi", "hindi story", "kahani"],
    "mr": ["marathi goshti", "marathi katha", "marathi story", "marathi goshta"],
    "en": ["story", "short story", "moral story", "story time", "animated story"],
}


def autocomplete(query: str, hl: str, ds: str = "yt") -> list[str]:
    """What the search box suggests. ds: "yt" = YouTube, "" = Google web search."""
    try:
        r = requests.get(SUGGEST, params={"client": "firefox", "ds": ds, "hl": hl, "gl": "IN", "q": query},
                         timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        return [s for s in r.json()[1] if isinstance(s, str)]
    except Exception:  # noqa: BLE001
        return []


def trending_keywords(sp: dict, language: str, limit: int = 40) -> list[str]:
    lang = LANGUAGES[language]
    seeds = list(sp.get("seed_queries") or []) + GENERIC[lang["code"]][:3] + [sp.get("genre", "")]
    seen, out = set(), []
    for q in seeds:
        q = q.strip()
        if not q:
            continue
        for s in [q] + autocomplete(q, lang["hl"]):
            k = s.lower().strip()
            if k and k not in seen:
                seen.add(k)
                out.append(s.strip())
    return out[:limit]


PROMPT = """You are a YouTube Shorts SEO expert for Indian audiences. Write upload metadata for every
part of this story series. Language of titles/descriptions: {language} (titles may mix in
romanized search words, e.g. "भूतिया हवेली का राज़ | Bhootiya Kahani Part 1").

SERIES: {title} ({title_en}) - genre: {genre}
PART SUMMARIES:
{summaries}

REAL SEARCH PHRASES people type on YouTube right now (use the most relevant ones naturally in
titles, descriptions and tags, do not stuff irrelevant ones):
{keywords}

Rules per part:
- title: 35-60 characters, written the way Indian viewers talk (romanized Hinglish works well): the
  conflict + outcome or a sharp question of THIS part with a character, so a stranger who never saw the
  other parts wants to watch (e.g. "Manager ne nahi suni, par is ladki ne chor pakad liya!"). End with
  " | Part {{n}}". No keyword prefixes like "Hindi Kahani:", no two languages joined with "|", max 1 emoji,
  no clickbait lies, no ALL CAPS sentences.
- description: 3 short paragraphs in {language}: (1) a 1-2 line hook about this part, (2) the series
  name + "Part n of N" + "Watch all parts in order in the playlist", (3) 5-8 relevant search phrases
  written as a natural sentence. Then a line "This is a fictional story. Visuals and voices are
  AI-assisted." Then 3-5 hashtags on the last line.
- tags: 6-12 tags that describe THIS story, most important first, mixing target-language and romanized
  phrases. Use search phrases only when they match the story: tags about other stories hurt.
- hashtags: 3-5, the first must be #shorts.
- pinned_comment: one friendly line asking which character viewers support / what happens next.

Return ONLY JSON: {{"playlist_title": "...", "playlist_description": "...",
 "parts": [{{"part": 1, "title": "...", "description": "...", "tags": ["..."], "hashtags": ["#shorts", "..."],
            "pinned_comment": "..."}}]}}
"""


def _summary(part: dict) -> str:
    lines = [b["text"] for sc in part["scenes"] for b in sc["beats"]]
    return " ".join(lines)[:500]


def _fallback(sp: dict, language: str, keywords: list[str]) -> dict:
    of = len(sp["parts"])
    parts = []
    for p in sp["parts"]:
        n = p["part"]
        title = f"{sp['series_title']} | Part {n}/{of} #shorts"
        hook = p.get("hook_text") or sp["series_title"]
        tags = [sp["series_title"], sp["series_title_en"]] + keywords[:20]
        parts.append({
            "part": n, "title": title[:100],
            "description": (f"{hook}\n\n{sp['series_title']} - Part {n} of {of}. Watch all parts in order "
                            f"in the playlist.\n\n{', '.join(keywords[:8])}\n\nThis is a fictional story. "
                            "Visuals and voices are AI-assisted.\n\n#shorts #story #kahani"),
            "tags": tags, "hashtags": ["#shorts", "#story", "#kahani"],
            "pinned_comment": "Aapko kya lagta hai, aage kya hoga? Comment karo!",
        })
    return {"playlist_title": sp["series_title"], "playlist_description": sp["series_title_en"], "parts": parts}


def _fit_tags(tags: list[str], limit: int = 480) -> list[str]:
    """YouTube allows 500 characters of tags in total (a tag with spaces counts its quotes too)."""
    out, used, seen = [], 0, set()
    for t in tags:
        t = re.sub(r"[<>,#]", "", str(t)).strip()
        if not t or t.lower() in seen or len(t) > 100:
            continue
        cost = len(t) + (2 if " " in t else 0) + (1 if out else 0)
        if used + cost > limit:
            continue
        seen.add(t.lower())
        out.append(t)
        used += cost
    return out


def make_metadata(sp: dict, language: str) -> dict:
    keywords = trending_keywords(sp, language)
    print(f"  {len(keywords)} search phrases from YouTube autocomplete")
    of = len(sp["parts"])
    summaries = "\n".join(f"Part {p['part']}/{of} (hook: {p.get('hook_text', '')}): {_summary(p)}" for p in sp["parts"])
    try:
        meta = generate_json(PROMPT.format(language=language, title=sp["series_title"],
                                           title_en=sp["series_title_en"], genre=sp.get("genre", ""),
                                           summaries=summaries, keywords="\n".join(keywords)), temperature=0.7)
        by_part = {int(p.get("part", i + 1)): p for i, p in enumerate(meta.get("parts") or [])}
        if len(by_part) < of:
            raise ValueError(f"metadata for {len(by_part)}/{of} parts")
    except Exception as e:  # noqa: BLE001
        print(f"  ! Gemini metadata failed ({e}); using a template")
        meta = _fallback(sp, language, keywords)
        by_part = {p["part"]: p for p in meta["parts"]}
    fb = {p["part"]: p for p in _fallback(sp, language, keywords)["parts"]}
    parts = []
    for p in sp["parts"]:
        n = p["part"]
        m = {**fb[n], **{k: v for k, v in by_part.get(n, {}).items() if v}}
        title = str(m["title"]).strip()
        if of == 1:                                    # a single video, not a series
            title = re.sub(r"\s*\|?\s*Part 1(/1)?\b", "", title).strip()
            m["description"] = re.sub(r"\s*[-–]?\s*Part 1 of 1\b[.,]?|\s*Watch all parts in order in the playlist\.?", "",
                                      str(m["description"]))
        m["title"] = title[:100]
        m["tags"] = _fit_tags(list(m.get("tags") or [])[:15])  # raw autocomplete is full of unrelated phrases
        tags_hash = [h if str(h).startswith("#") else f"#{h}" for h in (m.get("hashtags") or [])]
        m["hashtags"] = [h.replace(" ", "") for h in tags_hash][:5] or ["#shorts"]
        m["part"] = n
        parts.append(m)
    return {"playlist_title": meta.get("playlist_title") or sp["series_title"],
            "playlist_description": meta.get("playlist_description") or "",
            "keywords": keywords, "parts": parts}


def write_markdown(path, sp: dict, meta: dict, results: list[dict]) -> str:
    of = len(sp["parts"])
    secs = {r["part"]: r["seconds"] for r in results}
    out = [f"# {sp['series_title']} ({sp['series_title_en']})", "",
           f"**Parts:** {of}  |  **Genre:** {sp.get('genre', '')}  |  Upload them **in order**, one or more a day.", "",
           "## Once per series", "",
           f"- **Playlist title:** {meta['playlist_title']}",
           f"- **Playlist description:** {meta['playlist_description']}",
           "- In YouTube Studio for each Short: *Related video* = the next part (after you upload it).",
           "- *Altered or synthetic content*: answer **Yes** only if the style is realistic-looking people;"
           " for cartoon/anime styles answer **No**.",
           "- Category: **Film & Animation**.  Audience: **not made for kids** (unless the story is for children).",
           ""]
    for m in meta["parts"]:
        n = m["part"]
        out += [f"## Part {n} of {of}  —  `part{n:02d}.mp4` ({secs.get(n, '?')} s)", "",
                "**Title**", "```", m["title"], "```",
                "**Description**", "```", str(m["description"]).strip(), "```",
                "**Tags** (paste into the Tags box)", "```", ", ".join(m["tags"]), "```",
                "**Hashtags**", "```", " ".join(m["hashtags"]), "```",
                "**Pinned comment**", "```", str(m.get("pinned_comment", "")).strip(), "```", ""]
    text = "\n".join(out)
    path.write_text(text, encoding="utf-8")
    path.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return text
