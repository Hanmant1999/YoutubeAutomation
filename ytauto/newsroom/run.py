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
from collections import Counter

from ytauto.newsroom import demand, editor, facts, memory, render, rules, sources, state, trendscan
from ytauto.runtime import now_ist, today_ist
from ytauto.shorts.common import DISCLAIMER_TEXT
from ytauto.story import seo

MOODS = {"breaking_news": "tense", "lesson": "inspiring", "myth_vs_fact": "mystery", "poll": "adventure",
         "top_list": "adventure", "watching_week": "inspiring"}
DEFAULT_CTA = "ऐसे ही आसान market updates के लिए channel subscribe कर लीजिए।"
SPARE = 2   # extra topics written per run, used only when a script or render fails
BASE_TAGS = ["share market", "stock market news", "शेयर बाजार", "share market news hindi", "finance talk"]


def _youtube_reader():
    key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if key:
        from googleapiclient.discovery import build
        return build("youtube", "v3", developerKey=key, cache_discovery=False)
    from ytauto.publish.uploader import youtube
    return youtube()  # signed-in client (read scope) in GitHub Actions


def research() -> dict:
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
    searches = demand.search_demand()
    known = {h["title"] for h in headlines}
    for w in searches["why"]:      # the news behind a search can be picked (and quoted) like any other headline
        for h in w["headlines"]:
            if h["title"] not in known:
                known.add(h["title"])
                headlines.append({**h, "search": w["query"]})
    print(f"  searches: {len(searches['rising'])} rising, {len(searches['trending'])} trending today, "
          f"{len(searches['youtube'])} YouTube + {len(searches['google'])} Google suggestions")
    return {"searches": searches, "shorts": shorts, "headlines": headlines, "snapshot": snapshot,
            "tags": sources.buzzing_tags(shorts)}


def _check(videos: list[dict], packs: list[dict], need_value: bool = True) -> tuple[dict[int, dict], dict[int, str]]:
    ok, bad = {}, {}
    td = today_ist()
    for v in videos:
        try:
            i = int(v.get("topic_index", -1))
        except (TypeError, ValueError):
            continue
        if not 0 <= i < len(packs) or len(v.get("beats") or []) < 5:
            continue
        v["format"] = packs[i].get("format")          # the editor's choice, not the writer's
        problems = rules.script_problems(v)
        wrong = editor.unsupported_numbers(editor.script_text(v), packs[i]["facts"], td.day, td.year)
        if problems:
            bad[i] = "; ".join(problems)
        elif wrong:
            bad[i] = f"these numbers are not in the FACTS, remove or correct them: {wrong}"
        elif need_value and not (v.get("takeaway") and (v.get("impact") or {}).get("how")):
            bad[i] = "it does not tell a retail investor the impact on their money and one useful takeaway; add both"
        else:
            ok[i] = v
    try:
        for i, claims in editor.unsupported_claims(ok, packs).items():
            del ok[i]
            bad[i] = f"these claims are not in the FACTS, remove or correct them: {claims}"
    except Exception as e:  # noqa: BLE001 - numbers are still checked above
        print(f"  ! claim check unavailable, only numbers were checked: {e}")
    return ok, bad


def news_age(topic: dict, headlines: list[dict]) -> float | None:
    """Hours since the newest headline behind this topic (None = no headline at all)."""
    ages = [float(headlines[i - 1].get("hours_ago", 99)) for i in topic.get("headline_ids") or []]
    return min(ages) if ages else None


# How much the 24-hour trend scan's verdict moves a candidate. Topics outside every big story of the day
# (a niche angle the editor found on its own) rank lower: they got 5-8 views, the stories people
# are already reading about got 25-200+.
VERDICT_BOOST = {"cover_now": 1.4, "lesson_angle": 1.2, "watch": 1.0, "skip": 0.6}
OFF_SCAN = 0.8


def scan_story(t: dict, headlines: list[dict], stories: list[dict]) -> dict | None:
    """The trend-scan story this candidate is about: through its headlines, else by subject name."""
    tagged = {headlines[i - 1].get("story") for i in t.get("headline_ids") or []
              if isinstance(i, int) and 0 < i <= len(headlines)} - {None}
    for s in stories:
        if s["story"] in tagged:
            return s
    name = f"{t.get('subject') or ''} {t.get('topic') or ''}"
    return next((s for s in stories if memory.same_subject(s.get("subject") or s["story"], name)), None)


def rank(candidates: list[dict], headlines: list[dict], recent: list[dict], n: int, cooldown: float,
         max_age: float, last_format: str, stories: list[dict] | None = None) -> list[dict]:
    """Fresh, non-repeated candidates ranked by trend score x learned weights x the trend scan's verdict;
    the top n, with no format used twice in a row (counting the channel's previous Short)."""
    fresh = []
    for t in candidates:
        age = news_age(t, headlines)
        t["news_age_hours"] = age
        name = t.get("subject") or t.get("topic")
        if age is None or age > max_age:
            print(f"  - skip '{name}': news is {age if age is not None else '?'}h old (limit {max_age:g}h)")
            continue
        if t.get("format") not in rules.FORMATS:
            print(f"  - skip '{name}': unknown format {t.get('format')!r}")
            continue
        try:
            trend = float(t.get("trend_score") or 50)
        except (TypeError, ValueError):
            trend = 50.0
        boost = 1.0
        if stories:
            s = scan_story(t, headlines, stories)
            boost = VERDICT_BOOST.get(s.get("verdict"), 1.0) if s else OFF_SCAN
            t["trend_story"] = s["story"] if s else ""
        t["score"] = round(trend * boost * state.weight_of("format", t["format"])
                           * state.weight_of("category", t.get("category", "")), 1)
        fresh.append(t)
    fresh.sort(key=lambda t: t["score"], reverse=True)
    pool = memory.choose(fresh, recent, len(fresh), cooldown)   # drops repeats, keeps the ranking
    out, prev = [], last_format
    while pool and len(out) < n:
        nxt = next((t for t in pool if t["format"] != prev), None)
        if nxt is None:
            print(f"  - no candidate left with a format other than {prev}")
            break
        pool.remove(nxt)
        out.append(nxt)
        prev = nxt["format"]
        print(f"  + score {nxt['score']:>5} [{nxt['format']}] {nxt.get('subject') or nxt['topic']} "
              f"(news {nxt['news_age_hours']}h old)")
    return out


def trend_brief(count: int = 3, save: bool = False) -> int:
    """`ytauto trends`: the 24-hour trend scan on its own (no videos), printed."""
    recent = []
    try:
        from ytauto.publish.uploader import recent_uploads
        recent = recent_uploads()
    except (Exception, SystemExit) as e:  # noqa: BLE001
        print(f"  ! our uploads unavailable ({e}); 'covered by us' will be 0")
    slot = "morning run, before the market opens" if now_ist().hour < 12 else "evening run, after the market closed"
    print(trendscan.scan(research(), recent, count, slot, save=save)["brief"])
    return 0


def make_videos(count: int, recent: list[dict] | None = None) -> list[tuple[str, Path | Exception]]:
    """Returns [(label, mp4 path or the exception)] for up to `count` videos.
    recent: our latest uploads (uploader.recent_uploads), so no topic is repeated."""
    cfg = load_niche()
    handle = cfg["channel"].get("handle", "")
    daily = cfg.get("daily", {})
    max_age = float(daily.get("topic_memory_days", 7)) * 24
    recent = [v for v in recent or [] if v["hours_ago"] <= max_age]
    r = research()
    today = today_ist().strftime("%A, %d %B %Y")   # the weekday picks the content pillar
    slot = "morning run, before the market opens" if now_ist().hour < 12 else "evening run, after the market closed"
    if today_ist().weekday() >= 5:
        slot = slot.split(",")[0] + ", market closed today (weekend)"

    landscape, stories = "", []
    try:  # 24-hour trend scan + strategist analysis; the editor still works without it
        scan = trendscan.scan(r, recent, count, slot)
        landscape, stories = scan["brief"], scan["stories"]
        known = {h["title"] for h in r["headlines"]}
        r["headlines"] += [h for h in scan["headlines"] if h["title"] not in known]
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
                fh.write(landscape + "\n")
    except Exception as e:  # noqa: BLE001
        print(f"  ! trend scan unavailable, picking from the headlines alone: {type(e).__name__}: {e}")

    print("> Editor: choosing today's topics")
    max_age = float(daily.get("max_news_age_hours", 6))
    last_format = state.recent_format()   # best topic first, unless the previous Short is under 6h old
    w = state.weights()
    weights = "\n".join(f"- {kind} {k}: {v:.2f}" for kind in ("format", "category") for k, v in w[kind].items())
    # spare candidates: stale news, repeats of our recent videos and back-to-back formats are dropped
    candidates = editor.pick_topics(count + 7, f"{today} ({slot})", r["shorts"], r["headlines"], r["snapshot"],
                                    memory.as_text(recent), demand=demand.as_text(r["searches"]),
                                    last_format=last_format, weights=weights, max_age=max_age,
                                    landscape=landscape)
    # SPARE extra topics are written too: a script dropped by the fact checks or a failed render is
    # replaced by the next one instead of leaving the run a video short.
    topics = rank(candidates, r["headlines"], recent, count + SPARE, float(daily.get("topic_cooldown_hours", 48)),
                  max_age, last_format, stories)
    packs = []
    for t in topics:
        extra = sources.topic_news(t.get("search_query") or t["topic"], limit=10)
        found = demand.suggestions([str(t.get("search_phrase") or "")])
        t["search_phrases"] = list(dict.fromkeys(found["youtube"] + found["google"]))[:14]
        packs.append(facts.build_fact_pack(t, r["headlines"], r["snapshot"], extra))
        print(f"  - [{t.get('format')}] {t['topic']}  (charts: {', '.join(packs[-1]['charts']) or '-'})")

    keywords = list(dict.fromkeys(demand.phrases(r["searches"], 25) + r["tags"]))
    titles = "\n".join(f"  {v['title'][:100]}" for v in recent[:20])
    used = state.title_patterns(7)
    patterns = ", ".join(p for p, k in used.items() if k >= 2)
    print("> Writer: scripts")
    ok, bad = _check(editor.write_scripts(today, packs, keywords, recent=titles, patterns=patterns), packs) \
        if packs else ({}, {})
    if bad:
        print(f"  rewriting {len(bad)} script(s): {'; '.join(bad.values())}")
        retry_packs = [packs[i] for i in bad]
        redo = editor.write_scripts(today, retry_packs, keywords, recent=titles, patterns=patterns,
                                    feedback="\n".join(f"Topic {j}: {m}" for j, m in enumerate(bad.values())))
        for v in redo:  # map back to the original topic numbers
            try:
                v["topic_index"] = list(bad)[int(v.get("topic_index", -1))]
            except (TypeError, ValueError, IndexError):
                continue
        ok2, bad2 = _check(redo, packs, need_value=False)
        ok.update(ok2)
        for i, msg in bad2.items():
            print(f"  ! dropped topic {i}: {msg}")

    results: list[tuple[str, Path | Exception]] = []
    errors: list[tuple[str, Exception]] = []
    date_tag = now_ist().strftime("%Y-%m-%d_%H%M")
    templates = state.recent_templates(2)      # thumbnails: no template more than twice in a row
    print(f"> {len(ok)} script(s) passed the checks for {count} video(s)")
    prev = last_format
    for n, i in enumerate(sorted(ok), start=1):   # topic order = rank order: the best first
        if len(results) >= count:
            break
        v, pack = ok[i], packs[i]
        if pack.get("format") == prev and len(ok) - n >= count - len(results):
            print(f"  - skipped (a spare takes its place): {pack['topic'][:50]} would repeat the {prev} format")
            continue
        label = f"#{len(results) + 1} (score {pack.get('score')}): {pack['topic'][:50]}"
        out_dir = DATA_DIR / "output" / f"{date_tag}_news{n}"
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            print(f"\n--- {label}")
            secs = render.render_video(v, pack, r["snapshot"], handle, out_dir / "short.mp4", out_dir / "_work",
                                       mood=MOODS.get(pack.get("format"), "tense"), recent_templates=templates)
            templates = (templates + [(v["_thumb"]["style"], v["_thumb"]["scheme"])])[-2:]
            _write_meta(out_dir, v, pack, keywords, secs, used)
            print(f"  done: {secs:.1f}s  {v.get('title')}")
            results.append((label, out_dir / "short.mp4"))
            prev = pack.get("format")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            errors.append((label, e))
    if len(results) < count:   # errors only matter when the spares could not cover them
        results += errors[:count - len(results)]
    (DATA_DIR / "output" / f"{date_tag}_research.json").write_text(
        json.dumps({"topics": topics, "trending": r["shorts"][:30], "headlines": r["headlines"],
                    "snapshot": r["snapshot"], "searches": r["searches"], "tags": r["tags"]}, ensure_ascii=False, indent=2), encoding="utf-8")
    return results


def _description(v: dict, title: str, hashtags: list[str]) -> str:
    """2-3 original sentences (never a title again), one call to action, max 3 hashtags."""
    text = re.sub(r"#[^\s#]+", "", str(v.get("description") or "")).strip()
    plain = lambda x: re.sub(r"[\W_]+", "", rules.limit_emoji(x, 0).lower())  # noqa: E731
    titles = {plain(t) for t in [title, str(v.get("title") or "")]
              + [str(o.get("title") or "") for o in v.get("title_options") or [] if isinstance(o, dict)] if plain(t)}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and plain(ln) not in titles]
    sentences = re.split(r"(?<=[.!?।])\s+", " ".join(lines))
    body = " ".join(sentences[:3]).strip()
    cta = re.sub(r"#[^\s#]+", "", str(v.get("cta") or "")).strip() or DEFAULT_CTA
    return f"{body}\n\n{cta}\n\n{' '.join(hashtags[:3])}"


def _write_meta(out_dir: Path, v: dict, pack: dict, keywords: list[str], secs: float,
                used_patterns: Counter | None = None) -> None:
    used_patterns = used_patterns if used_patterns is not None else Counter()
    hashtags = ["#shorts"]
    for h in v.get("hashtags") or []:
        h = "#" + re.sub(r"[\s#]+", "", str(h)).lower()
        if len(h) > 1 and h not in hashtags:
            hashtags.append(h)
    options = [o for o in (v.get("title_options") or []) if isinstance(o, dict) and o.get("title")]
    text, pattern = rules.pick_title(options, str(v.get("title") or pack["topic"]), used_patterns)
    used_patterns[pattern] += 1
    title = rules.fit_title(text, v.get("title_hashtags") or hashtags[1:])
    # Gemini's chosen tags plus the channel basics; raw autocomplete adds tags about other stocks/events.
    tags = seo._fit_tags(list(v.get("tags") or [])[:12] + BASE_TAGS[:2])
    credits = v.get("_credits") or []  # free licenses ask for this credit line
    photo_line = ("\n\nPhotos: " + "; ".join(credits)) if credits else ""
    question = str(v.get("comment_question") or "").strip()
    meta = {
        "title": title,
        "description": f"{_description(v, text, hashtags)}\n\n{DISCLAIMER_TEXT}{photo_line}",
        "tags": tags,
        "category_id": "25",                  # News & Politics
        "made_for_kids": False,
        # Charts, headlines and a narrated script are not "realistic synthetic" content under YouTube's
        # disclosure rules (that is for realistic people/places/events). Stays honest and unlabelled.
        "contains_synthetic_media": False,
        "pinned_comment": question,
        "title_pattern": pattern,
        "title_options": options[:5],
        "hook_text": v.get("hook_text", ""),
        "hook_options": [str(h) for h in (v.get("hook_options") or [])][:3],
        "hook_seconds": v.get("_hook_seconds"), "hook_start": v.get("_hook_start"),
        "thumb_style": v["_thumb"]["style"], "color_scheme": v["_thumb"]["scheme"],
        "impact": v.get("impact"), "takeaway": v.get("takeaway", ""),
        "topic": pack["topic"], "format": pack.get("format"), "category": pack.get("category", ""),
        "subject": pack.get("subject", ""), "trend_score": pack.get("trend_score"), "score": pack.get("score"),
        "news_age_hours": pack.get("news_age_hours"), "seconds": round(secs, 1),
        "script": [b.get("say") for b in v.get("beats", [])],
        "sources": [h["title"] for h in pack["headline_map"].values()],
    }
    (out_dir / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
