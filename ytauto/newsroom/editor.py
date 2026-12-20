"""The editorial brain (Gemini): pick today's best topics, then write scripts that use only real facts.

1. pick_topics: trending Shorts (views/hour, outliers) + today's headlines + market numbers
   -> the N topics most likely to pull views today, each with a different format.
2. write_scripts: one fact pack per topic (headlines + verified numbers) -> beat-by-beat script with
   a visual for every beat, plus title/description/tags.
3. check_numbers: every number in a script must exist in that topic's fact pack. Scripts with invented
   numbers are rewritten once, and dropped if they still fail.
"""
import json
import re

from ytauto.config import ROOT
from ytauto.story.gemini import generate_json

SKILL_FILE = ROOT / "config" / "shorts_skill.md"
SKILLS_DIR = ROOT / "config" / "skills"      # one skill per .md file, read in file-name order


def skill_guide() -> str:
    """The channel's playbook (config/shorts_skill.md + config/skills/*.md), given to Gemini on every run."""
    files = [f for f in (SKILL_FILE, *sorted(SKILLS_DIR.glob("*.md"))) if f.exists()]
    text = "\n\n".join(re.sub(r"<!--.*?-->", "", f.read_text(encoding="utf-8"), flags=re.S).strip() for f in files)
    if not text.strip():
        return ""
    return ("\n\nCHANNEL PLAYBOOK (follow it; where it clashes with the fact rules or the JSON format above, "
            "those win):\n" + text)

VISUALS = """Visual types (pick the one that best SHOWS what is being said; change visual every beat):
  {"type":"headline","id":<headline number>}            the real news headline as a card
  {"type":"chart","key":"<CHART KEY>","period":"1mo|3mo|6mo|1y"}   animated price chart
  {"type":"number","value":"<short text like ₹4,279 करोड़ or +0.25%>","label":"<2-5 words>","tone":"up|down|neutral"}
  {"type":"compare","items":[{"label":"IT","value":1.41},{"label":"Auto","value":-0.51}],"unit":"%"}  bars (2-5 items)
  {"type":"movers","kind":"gainers|losers"}              today's top Nifty 50 gainers/losers table
  {"type":"text","text":"<max 6 words>"}                big bold kinetic text (questions, punchlines)
  {"type":"illustration","prompt":"<English: flat editorial illustration of ...>"}  max 1 per video,
        symbolic only (buildings, coins, arrows, factories), never a real person or a logo"""

PICK_PROMPT = """You are the editor of "Finance Talk", a Hindi YouTube Shorts channel about the Indian stock
market and business news. Today is {today}. Propose {n} candidate Shorts for this run, BEST FIRST, that will get
the most views, likes and new subscribers by teaching the viewer something useful about their money.

What is pulling views on YouTube right now (finance Shorts from the last 48h, fastest first;
views_per_hour = speed, outlier = views / subscribers, high outlier = topic beats channel size):
{trending}

What people in India are SEARCHING right now on YouTube and Google:
{demand}

Today's news headlines (numbered):
{headlines}

Market numbers (closing data; use for market-wide topics):
{snapshot}

Already published by us in the last days (numbered, with views so far):
{recent}

Rules:
- CONNECT THE DOTS before choosing: what people search + the news that explains WHY they search it + whose money
  it touches + what we have not said yet. Learn from our own views which kinds of story our audience watches
  (older videos had more time to collect views).
- NO REPEATS. Searches stay high for days, our videos must not: trending again is not a reason to cover it again.
  subject = the one specific company, commodity, IPO or event. covered_before = numbers of ALL our videos above on
  the same subject, whatever their wording or language. whats_new = the specific new fact in the headlines since
  those videos, or "" if there is none (a price moving a bit further is not new).
- Prefer topics with proven demand right now (similar titles with high views_per_hour or outlier)
  AND fresh news (low hours_ago, ideally under 24h). A big event explained simply beats a generic market recap.
- Strongly prefer a story that answers something people are searching now (list above), when a headline or the
  market numbers give real facts for it. Never pick a search that has no facts behind it.
- Strong topics: gold/silver price, Fed/RBI rate decisions, upcoming IPOs, popular stock news, FII/DII moves,
  famous investors (Vijay Kedia, Shankar Sharma, ...), big Nifty/Sensex levels. Prefer events with a specific
  upcoming date (results day, IPO opening, policy meeting).
- Every candidate must be a different subject; vary the formats. Formats:
  news_explainer (what happened + why it matters to a common investor), stock_in_focus (one company's
  news + its price chart), market_pulse (how Nifty/Sensex/sectors moved and why), money_update (gold,
  silver, rupee, crude, interest rates), concept_from_news (explain one finance concept using today's news).
- Only pick a stock if a headline is about it. chart_keys may use: NIFTY, SENSEX, BANKNIFTY, GOLD, SILVER,
  USDINR, CRUDE, or the NSE symbol of a company named in a headline (e.g. SAIL, MPHASIS, COALINDIA).
- No buy/sell advice, no price targets, no predictions presented as facts.

Return ONLY JSON:
{{"topics":[{{"topic":"short English description","format":"...","headline_ids":[1,4],
  "chart_keys":["SAIL"],"search_query":"English Google News query for more facts",
  "search_phrase":"the 1-3 word phrase viewers type for this story, e.g. gold price, OYO IPO",
  "demand_evidence":"which searches or trending titles/numbers show demand","why_now":"1 line",
  "subject":"specific name in English, e.g. TCS, gold, OYO IPO, RBI policy","covered_before":[3,9],"whats_new":"...",
  "why_searching":"the event that makes people search this, from the headlines",
  "investor_impact":"positive|negative|mixed for whom, and how it reaches a retail investor's money"}}]}}
{skill}"""

WRITE_PROMPT = """You write viral Hindi YouTube Shorts scripts for "Finance Talk" (Indian stock market).
Write one script for EACH topic below. Today is {today}.

LANGUAGE: conversational Hinglish as spoken by young Indian investors: Hindi in Devanagari script with
common English finance words in Latin script (Nifty, Sensex, IPO, OFS, Fed, share, profit, rate hike).
Never write Hindi words in Latin script (the voice engine needs Devanagari).

WHAT MAKES PEOPLE WATCH TO THE END AND SUBSCRIBE:
- Beat 1 is the hook (0-2 sec, max 8 words, viewers swipe within 2 seconds): say the title's promise as a
  bold statement or sharp question about the viewer's money. Never start with greetings, "दोस्तों",
  "Hello friends", channel name or "आज हम बात करेंगे".
- hook_text (on screen while beat 1 is spoken; also the thumbnail) is 2-5 big words like "GOLD CRASH?",
  "2 STOCKS", "9 DEC ALERT", "MAKE OR BREAK DAY". It must NOT repeat beat 1 word for word: e.g. the screen
  shows the number, the voice asks what it means for the viewer. hook_tone "warning" (red) for a
  fall/crash/risk, else "normal" (yellow).
- Structure: HOOK -> WHAT happened (news, number, name) -> WHY it happened / why everyone is searching it ->
  IMPACT on a retail investor (good, bad or mixed, for whom, and how it reaches their money) -> WATCH: one
  thing to check next -> comment question -> like + subscribe line.
- VALUE: teach one thing the headline alone does not tell. The viewer must feel "this was useful for me".
- Speak to the viewer ("आपके पैसे", "अगर आपके पास ... है"). Short punchy sentences, max 16 words per beat.
- Add one "pattern interrupt" in the middle (a surprising comparison or "लेकिन असली बात ये है...").
- Second-to-last beat: ask what the viewer thinks about THIS story (opinion, not yes/no if possible) and to comment.
- Last beat: one short line: LIKE if the information was useful and SUBSCRIBE for more like it (e.g.
  "जानकारी काम की लगी तो like करो, ऐसे updates के लिए subscribe"); vary the wording per video. This is YouTube: never say "follow" / "फॉलो".
- Loopable ending: the last line should flow back into the first line, so a replay feels continuous.
- 70 to 100 spoken words per video in total (30-45 seconds). 6-10 beats.
- FACTS: use ONLY facts and numbers that appear in that topic's FACTS block. Never invent numbers, dates,
  names or reasons. If a reason isn't given, say "experts के मुताबिक" only when a headline says so, or skip it.
  IMPACT may also use basic, widely known finance logic (e.g. a higher repo rate can make loans costlier), worded
  as a possibility ("असर पड़ सकता है"), with no new numbers and no price prediction. If it is truly mixed, say so.
  Write numbers in digits exactly as in the facts (e.g. 25,963 / 0.11% / ₹4,279 करोड़).
- Educational/news tone. Never tell people to buy or sell, never give targets.

{visuals}

COVER (beat 1 is shown as a thumbnail: a real photo of the person + the logo + the number):
- person: only someone who really leads/represents this company or event and is named in the FACTS or is
  its well-known head (e.g. Nvidia -> "Jensen Huang", Reliance -> "Mukesh Ambani", RBI -> "Sanjay
  Malhotra"). Use the exact English Wikipedia article title. If unsure, use "".
- company: exact English Wikipedia article title (e.g. "Nvidia", "HDFC Bank", "Reserve Bank of India").
  For a general market topic use "" for both.
- value: copy one number from the FACTS exactly (it is fact-checked like the script).

SEO for each video (Hindi audience, mix Devanagari and English keywords people type):
- title_options: 5 titles ranked best to worst, each with the formula used (playbook below). Each is
  40-60 characters WITHOUT hashtags, the main hook in the first 5 words, the trending keyword (Gold, Fed,
  IPO name, stock name, Nifty) included, exactly one trigger (date/urgency, warning, curiosity gap,
  dilemma question, specific number/name), max 1 emoji at the start or end. No vague or generic titles
  ("Stock Market Update"), no clickbait the video does not answer, no ALL CAPS sentences, no hashtags.
- Do not reuse the wording or pattern of these recent titles of ours (e.g. "सही मौका है?" again and again):
{recent}
- title: the same text as title_options[0].title.
- title_hashtags: exactly 2 hashtags for the end of the title: one topic (e.g. #gold, #ipo, #nifty) and one
  niche (e.g. #stockmarket, #sharemarket). #shorts is added automatically.
- hook_options: 3 on-screen hook texts (2-5 words each); hook_text is the best of them.
- thumbnail_idea: one line on the best first frame (face close-up with expression, chart, or gold/logo prop).
- description: 2-3 short lines summarising the facts (line 1 holds the main search phrase), then a line
  of 3-5 hashtags. No profit guarantees (a "not investment advice" line is added automatically).
- If a topic lists SEARCH PHRASES, build the title, description line 1, first tags and one line in the first
  2 beats around the best phrase that truly matches the story. They are search terms, NOT facts.
- tags: 6-12 tags that describe THIS video, most important first. From these phrases people search
  today, use only the ones that match this video's topic (a tag about another stock/event hurts):
  {keywords}
- hashtags: 3-5, first is #shorts.

TOPICS AND THEIR FACTS:
{topics}

Return ONLY JSON:
{{"videos":[{{"topic_index":0,"hook_text":"on-screen hook, 2-5 words, Hindi/Hinglish",
  "hook_tone":"normal|warning","hook_options":["...","...","..."],
  "cover":{{"person":"exact English Wikipedia title of the ONE best-known person in this news (CEO, founder,
             chairman, minister, RBI governor) or \"\"","company":"exact English Wikipedia title of the
             company / bank / institution, or \"\"","name":"short display name, e.g. NVIDIA, Reliance",
             "value":"the single most striking number from the FACTS, e.g. -8.2% or ₹4,279 करोड़",
             "tone":"up|down|neutral"}},
  "chip":"2-3 word English topic label, e.g. FED RATE HIKE",
  "beats":[{{"say":"spoken line","visual":{{...}},"fx":"none|punch|shake|flash_up|flash_down"}}],
  "title_options":[{{"title":"...","formula":"e.g. [Topic] + [Date] + [Warning]"}}],
  "title":"...","title_hashtags":["#gold","#stockmarket"],"thumbnail_idea":"...",
  "description":"...","tags":["..."],"hashtags":["#shorts","..."],
  "pinned_comment":"...",
  "impact":{{"direction":"positive|negative|mixed","who":"which retail investors","how":"how it reaches their money"}},
  "takeaway":"the one useful thing the viewer learns that the headline does not say"}}]}}
{skill}"""


def _fmt_trending(shorts: list[dict], k: int = 25) -> str:
    return "\n".join(f"- {v['views_per_hour']}/h, {v['views']} views, outlier {v['outlier']}: {v['title'][:100]}"
                     for v in shorts[:k]) or "(not available today)"


def _fmt_headlines(items: list[dict]) -> str:
    return "\n".join(f"{i}. [{h['source']}, {h['hours_ago']}h ago] {h['title']}"
                     + (f" | {h['summary'][:250]}" if h.get("summary") else "")
                     + (f" (explains the search '{h['search']}')" if h.get("search") else "")
                     for i, h in enumerate(items, start=1))


def pick_topics(n: int, today: str, shorts: list[dict], headlines: list[dict], snapshot: dict,
                recent: str, demand: str = "(not available today)") -> list[dict]:
    prompt = PICK_PROMPT.format(n=n, today=today, trending=_fmt_trending(shorts), headlines=_fmt_headlines(headlines),
                                demand=demand,
                                snapshot=json.dumps(snapshot, ensure_ascii=False),
                                recent=recent or "(none)",
                                skill=skill_guide())
    topics = generate_json(prompt, temperature=0.6, expect="topics").get("topics") or []
    out = []
    for t in topics[:n]:
        ids = [int(i) for i in t.get("headline_ids") or [] if str(i).isdigit() and 1 <= int(i) <= len(headlines)]
        out.append({**t, "headline_ids": ids,
                    "chart_keys": [str(k).upper().replace(".NS", "") for k in (t.get("chart_keys") or [])][:3]})
    return out


def write_scripts(today: str, topics: list[dict], keywords: list[str], feedback: str = "", recent: str = "") -> list[dict]:
    blocks = []
    for i, t in enumerate(topics):
        blocks.append(f"### TOPIC {i}: {t['topic']} (format: {t.get('format')})\nWhy now: {t.get('why_now', '')}\n"
                      f"Editor's notes (angle, not facts): why people search it: {t.get('why_searching', '')} | "
                      f"investor impact: {t.get('investor_impact', '')} | new since our last video: {t.get('whats_new', '')}\n"
                      f"Allowed chart keys: {', '.join(t['charts']) or '(none)'}\n"
                      f"Headline ids for headline visuals: {', '.join(str(k) for k in t['headline_map']) or '(none)'}\n"
                      f"SEARCH PHRASES: {', '.join(t.get('search_phrases') or []) or '(none)'}\n"
                      f"FACTS:\n{t['facts']}")
    prompt = WRITE_PROMPT.format(today=today, visuals=VISUALS, keywords=", ".join(keywords[:40]), recent=recent or "(none)",
                                 topics="\n\n".join(blocks), skill=skill_guide())
    if feedback:
        prompt += "\n\nIMPORTANT, fix these problems from your previous attempt:\n" + feedback
    return generate_json(prompt, temperature=0.85, expect="videos").get("videos") or []


# ---------- fact checking ----------

_NUM = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?")


def numbers_in(text: str) -> list[float]:
    out = []
    for m in _NUM.findall(text or ""):
        try:
            out.append(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


def unsupported_numbers(script_text: str, facts_text: str, today_day: int, today_year: int) -> list[float]:
    allowed = numbers_in(facts_text)
    bad = []
    for n in numbers_in(script_text):
        a = abs(n)
        if a <= 10 and float(a).is_integer():          # "3 stocks", "2 reasons", "5 days"
            continue
        if a in (today_day, today_year, 24, 22, 916, 999, 50, 100):  # dates, 24K/22K, Nifty 50
            continue
        ok = False
        for s in allowed:
            s = abs(s)
            for scale in (1, 1e5, 1e7, 1e3, 1e9):        # also lakh / crore / thousand / billion restatements
                v = s / scale
                tol = max(0.006 * v, 0.051 if v < 100 else 0.6)
                if abs(a - v) <= tol:
                    ok = True
                    break
            if ok:
                break
        if not ok:
            bad.append(n)
    return bad


CLAIMS_PROMPT = """You are a strict fact checker for a finance news channel. For each video, compare every claim in the
TEXT with its FACTS. List claims about a real company, person, regulator or event that the FACTS do not state:
an invented reason or cause (e.g. "legal problem" when the facts give another reason or none), event, decision,
date, name, or a cause-effect stated as certain.

Do NOT list: opinions asked as questions, requests to comment/like/subscribe, plain definitions, what the viewer
should watch next, translations/paraphrases of the facts, or possible effects on investors worded as a
possibility using widely known finance logic.

{videos}

Return ONLY JSON, one entry per video, "unsupported" empty when all is fine:
{{"checks":[{{"video":0,"unsupported":["the claim, and what the FACTS really say"]}}]}}"""


def unsupported_claims(videos: dict[int, dict], packs: list[dict]) -> dict[int, list[str]]:
    """{topic number: claims its facts don't support}. Catches invented reasons, which the number check can't."""
    if not videos:
        return {}
    blocks = []
    for i, v in videos.items():
        text = "\n".join([str(v.get("title", "")), str(v.get("hook_text", "")), str(v.get("description", "")), script_text(v)])
        blocks.append(f"### VIDEO {i}\nTEXT:\n{text}\nFACTS:\n{packs[i]['facts']}")
    checks = generate_json(CLAIMS_PROMPT.format(videos="\n\n".join(blocks)), temperature=0.1,
                           expect="checks").get("checks") or []
    out = {}
    for c in checks:
        claims = [str(x) for x in c.get("unsupported") or [] if str(x).strip()]
        if claims and str(c.get("video")).isdigit() and int(c["video"]) in videos:
            out[int(c["video"])] = claims
    return out


def script_text(video: dict) -> str:
    parts = [b.get("say", "") for b in video.get("beats", [])]
    for b in video.get("beats", []):
        v = b.get("visual") or {}
        parts += [str(v.get("value", "")), str(v.get("text", ""))]
        parts += [str(it.get("value", "")) for it in v.get("items", []) if isinstance(it, dict)]
    cover = video.get("cover")
    if isinstance(cover, dict):  # the cover's number is checked like the script's
        parts.append(str(cover.get("value", "")))
    return " ".join(parts)
