"""Newsroom: research today's buzz -> pick topics -> fact-checked scripts -> rendered Shorts + SEO metadata.

Each finished video lands in data/output/<date>_news<i>/ with short.mp4 + metadata.json, the same
layout the uploader and the daily run already use.
"""
import json
import os
import re
import traceback
from pathlib import Path

from ytauto.config import DATA_DIR, load_niche
from ytauto.newsroom import editor, facts, render, sources
from ytauto.runtime import today_ist
from ytauto.shorts.common import DISCLAIMER_TEXT
from ytauto.story import seo

MOODS = {"news_explainer": "tense", "stock_in_focus": "adventure", "market_pulse": "tense",
         "money_update": "mystery", "concept_from_news": "inspiring"}
BASE_TAGS = ["share market", "stock market news", "शेयर बाजार", "share market news hindi", "finance talk"]


def _youtube_reader():
    key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if key:
        from googleapiclient.discovery import build
        return build("youtube", "v3", developerKey=key, cache_discovery=False)
    from ytauto.publish.uploader import youtube
    return youtube()  # signed-in client (read scope) in GitHub Actions


def research(recent_titles: list[str] | None = None) -> dict:
    print("> Research: trending Shorts, news, market numbers")
    try:
        shorts = sources.trending_shorts(_youtube_reader())
    except Exception as e:  # noqa: BLE001
        print(f"  ! trending Shorts unavailable ({e})")
        shorts = []
    headlines = sources.news()
    snapshot = sources.market_snapshot()
    print(f"  {len(shorts)} trending Shorts, {len(headlines)} headlines")
    for v in shorts[:8]:
        print(f"    {v['views_per_hour']:>6}/h  {v['title'][:80]}")
    return {"shorts": shorts, "headlines": headlines, "snapshot": snapshot,
            "tags": sources.buzzing_tags(shorts), "recent": list(recent_titles or [])}


def _check(videos: list[dict], packs: list[dict]) -> tuple[dict[int, dict], dict[int, str]]:
    ok, bad = {}, {}
    td = today_ist()
    for v in videos:
        try:
            i = int(v.get("topic_index", -1))
        except (TypeError, ValueError):
            continue
        if not 0 <= i < len(packs) or len(v.get("beats") or []) < 5:
            continue
        wrong = editor.unsupported_numbers(editor.script_text(v), packs[i]["facts"], td.day, td.year)
        if wrong:
            bad[i] = f"Topic {i}: these numbers are not in the FACTS, remove or correct them: {wrong}"
        else:
            ok[i] = v
    return ok, bad


def make_videos(count: int, recent_titles: list[str] | None = None) -> list[tuple[str, Path | Exception]]:
    """Returns [(label, mp4 path or the exception)] for up to `count` videos."""
    cfg = load_niche()
    handle = cfg["channel"].get("handle", "")
    r = research(recent_titles)
    today = today_ist().strftime("%d %B %Y")

    print("> Editor: choosing today's topics")
    topics = editor.pick_topics(count, today, r["shorts"], r["headlines"], r["snapshot"], r["recent"])
    packs = []
    for t in topics:
        extra = sources.topic_news(t.get("search_query") or t["topic"], limit=6)
        packs.append(facts.build_fact_pack(t, r["headlines"], r["snapshot"], extra))
        print(f"  - [{t.get('format')}] {t['topic']}  (charts: {', '.join(packs[-1]['charts']) or '-'})")

    keywords = list(dict.fromkeys(r["tags"] + seo.GENERIC["hi"]))
    print("> Writer: scripts")
    ok, bad = _check(editor.write_scripts(today, packs, keywords), packs)
    if bad:
        print(f"  rewriting {len(bad)} script(s) with unverified numbers")
        retry_packs = [packs[i] for i in bad]
        redo = editor.write_scripts(today, retry_packs, keywords, feedback="\n".join(bad.values()))
        for v in redo:  # map back to the original topic numbers
            try:
                v["topic_index"] = list(bad)[int(v.get("topic_index", -1))]
            except (TypeError, ValueError, IndexError):
                continue
        ok2, bad2 = _check(redo, packs)
        ok.update(ok2)
        for i, msg in bad2.items():
            print(f"  ! dropped topic {i}: {msg}")

    results: list[tuple[str, Path | Exception]] = []
    date_tag = today_ist().isoformat()
    for n, i in enumerate(sorted(ok), start=1):
        v, pack = ok[i], packs[i]
        label = f"news{n}: {pack['topic'][:50]}"
        out_dir = DATA_DIR / "output" / f"{date_tag}_news{n}"
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            print(f"\n--- {label}")
            secs = render.render_video(v, pack, r["snapshot"], handle, out_dir / "short.mp4", out_dir / "_work",
                                       mood=MOODS.get(pack.get("format"), "tense"))
            _write_meta(out_dir, v, pack, keywords, secs)
            print(f"  done: {secs:.1f}s  {v.get('title')}")
            results.append((label, out_dir / "short.mp4"))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            results.append((label, e))
    (DATA_DIR / "output" / f"{date_tag}_research.json").write_text(
        json.dumps({"topics": topics, "trending": r["shorts"][:30], "headlines": r["headlines"],
                    "snapshot": r["snapshot"], "tags": r["tags"]}, ensure_ascii=False, indent=2), encoding="utf-8")
    return results


def _title_with_hashtags(text: str, extra: list, fallback: str) -> str:
    """Playbook: title text + '#shorts' + one topic + one niche hashtag (max 3), within YouTube's 100 chars."""
    text = re.sub(r"\s*#[^\s#]+", "", text).strip() or fallback   # Gemini's own hashtags are re-added below
    tags = ["#shorts"]
    for h in extra:
        h = "#" + re.sub(r"[\s#]+", "", str(h)).lower()
        if len(h) > 1 and h not in tags:
            tags.append(h)
    tags = tags[:3]
    while len(tags) > 1 and len(f"{text} {' '.join(tags)}") > 100:
        tags.pop()
    text = text[:100 - len(" #shorts")].rstrip() if len(tags) == 1 else text
    return f"{text} {' '.join(tags)}".strip()[:100]


def _write_meta(out_dir: Path, v: dict, pack: dict, keywords: list[str], secs: float) -> None:
    hashtags = [h if str(h).startswith("#") else f"#{h}" for h in (v.get("hashtags") or ["#shorts"])][:5]
    desc = str(v.get("description") or "").strip()
    if not any(h in desc for h in hashtags):
        desc += "\n\n" + " ".join(h.replace(" ", "") for h in hashtags)
    options = [o for o in (v.get("title_options") or []) if isinstance(o, dict) and o.get("title")]
    title = _title_with_hashtags(str(v.get("title") or (options[0]["title"] if options else "") or pack["topic"]),
                                 v.get("title_hashtags") or hashtags[1:], pack["topic"])
    # Gemini's chosen tags plus the channel basics; raw autocomplete adds tags about other stocks/events.
    tags = seo._fit_tags(list(v.get("tags") or [])[:12] + BASE_TAGS[:2])
    credits = v.get("_credits") or []  # free licenses ask for this credit line
    photo_line = ("\n\nPhotos: " + "; ".join(credits)) if credits else ""
    meta = {
        "title": title[:100],
        "description": f"{desc}\n\n{DISCLAIMER_TEXT}{photo_line}",
        "tags": tags,
        "category_id": "25",                  # News & Politics
        "made_for_kids": False,
        # Charts, headlines and a narrated script are not "realistic synthetic" content under YouTube's
        # disclosure rules (that is for realistic people/places/events). Stays honest and unlabelled.
        "contains_synthetic_media": False,
        "pinned_comment": v.get("pinned_comment", ""),
        # the playbook's other options, kept for review / A-B testing titles later
        "title_options": options[:5],
        "hook_options": [str(h) for h in (v.get("hook_options") or [])][:3],
        "thumbnail_idea": v.get("thumbnail_idea", ""),
        "topic": pack["topic"], "format": pack.get("format"), "seconds": round(secs, 1),
        "script": [b.get("say") for b in v.get("beats", [])],
        "sources": [h["title"] for h in pack["headline_map"].values()],
    }
    (out_dir / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
