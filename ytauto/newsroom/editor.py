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
from ytauto.newsroom import rules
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

THE LAST 24 HOURS IN OUR NICHE: our trend scan clustered every niche headline into stories (counts measured by
code) and our strategist judged each one. Follow its plan where the story has a headline under {max_age:g} hours
old in the list below; prefer cover_now and lesson_angle stories; do not pick a "skip" story. You may still pick
something else when a fresh headline is clearly bigger, and say why in why_now.
Our own numbers: Shorts on stories many outlets were covering (an IPO everyone was asking about, a stock people
hold moving hard) got 25-211 views; niche themes only 1-2 headlines mentioned (sector supply chains, foreign
trade talks, "chemical stocks") got 5-8. A retail investor must already have heard of the subject. Even a lesson
hangs on today's biggest story, never on an obscure one.
{landscape}

Today's news headlines (numbered):
{headlines}

Market numbers (closing data; use for market-wide topics):
{snapshot}

Already published by us in the last days (numbered, with views so far):
{recent}

Our previous Short used the format: {last_format} (do NOT use it for candidate 1).
What our own audience rewarded (learned weekly from views/likes/comments; above 1 = do more, below 1 = less):
{weights}

Rules:
- CONNECT THE DOTS before choosing: what people search + the news that explains WHY they search it + whose money
  it touches + what we have not said yet. Learn from our own views which kinds of story our audience watches
  (older videos had more time to collect views).
- NO REPEATS. Searches stay high for days, our videos must not: trending again is not a reason to cover it again.
  subject = the one specific company, commodity, IPO or event. covered_before = numbers of ALL our videos above on
  the same subject, whatever their wording or language. whats_new = the specific new fact in the headlines since
  those videos, or "" if there is none (a price moving a bit further is not new).
- FRESH NEWS ONLY: every candidate needs at least one headline under {max_age:g} hours old (see "[..., Nh ago]").
  A story that peaked yesterday is dead on Shorts; skip it even if it is still trending.
- Prefer topics with proven demand right now (similar titles with high views_per_hour or outlier).
  A big event explained simply beats a generic market recap.
- trend_score (0-100): how many people want THIS story in the next 6 hours: search demand + views/hour of
  similar Shorts + how fresh and big the news is. Be strict: most topics are 30-60, only a real buzz is 80+.
- Strongly prefer a story that answers something people are searching now (list above), when a headline or the
  market numbers give real facts for it. Never pick a search that has no facts behind it.
- Strong topics FOR US (our own views, see the channel-evidence skill): IPOs the viewer must decide on (open
  now / opening soon / just listed), one named company's big move and its real reason, a money decision many
  viewers face (FD vs SIP, a loan rate, a tax rule), famous investors' buys. Weak for us: daily gold/silver price
  (only a record or a 2%+ move), routine Nifty recaps, foreign news with no Indian investor angle.
  Prefer events with a specific upcoming date (results day, IPO opening, policy meeting).
- Every candidate must be a different subject, and no two candidates in a row may share a format. Formats:
  breaking_news (breaking news explainer: what happened + why + what it means for your money),
  lesson (today's news is only the trigger; the Short teaches a durable lesson for a decision many viewers
        face: "IPO में पैसा लगाने से पहले ये 3 बातें check करो" on an IPO opening today. Still useful in a
        month, so it keeps getting views. Our best video ever was this kind),
  myth_vs_fact (a common belief about this news vs what the facts say),
  poll ("which would you pick?": two clear options from today's news, viewers vote in the comments;
        options are choices or opinions, never a stock tip),
  top_list (top 3 or top 5 from today's news: movers, reasons, dates, facts),
  watching_week ("what I'm watching this week": 3 dated events/levels from the headlines; best on Monday/Sunday).
- category: one of gold_silver, ipo, stock, market, rbi_macro, personal_finance, global.
- A market-wide recap (Nifty/Sensex closing) is the weakest topic for us: only pick it when it is a big move.
- Only pick a stock if a headline is about it. chart_keys may use: NIFTY, SENSEX, BANKNIFTY, GOLD, SILVER,
  USDINR, CRUDE, or the NSE symbol of a company named in a headline (e.g. SAIL, MPHASIS, COALINDIA).
- No buy/sell advice, no price targets, no predictions presented as facts.

Return ONLY JSON:
{{"topics":[{{"topic":"short English description","format":"...","category":"...","trend_score":65,
  "headline_ids":[1,4],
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
- Beat 1 is the HOOK and must be spoken within the first 3 seconds: max 7 words, numbers rounded and short
  ("45 गुना", not "45.2 गुना"; a rounded number is still checked against the FACTS), and it is EITHER a sharp
  question ("Gold आज ₹1,200 क्यों टूटा?") OR a shocking fact with a number from the FACTS. No intro, no
  greeting, no "दोस्तों" / "Hello friends" / "नमस्ते", no channel name, no "आज हम बात करेंगे" before it.
- hook_text is the BIG text on the first frame (= the thumbnail): 2 to 4 words only, like "GOLD CRASH?",
  "3 STOCKS", "MYTH या FACT?", "FD या SIP?". It must NOT repeat beat 1 word for word. hook_tone "warning"
  (red) for a fall/crash/risk, "up" for a rise, else "normal".
- Follow the topic's FORMAT:
  breaking_news: HOOK -> WHAT happened (number, name) -> WHY (the cause, 1-2 beats) -> EXPLAIN the one term or
     mechanism a new investor would not know (what a GMP / anchor book / OFS / P/E / repo rate actually is, in plain
     words) -> IMPACT on a retail investor, for whom and how -> WHAT TO CHECK yourself (where, what a red flag
     looks like) -> WATCH next -> QUESTION.
  lesson: HOOK (the decision the viewer faces, or the costly mistake: "IPO में apply करने से पहले रुको!") ->
     the news in ONE beat (name + one number from the FACTS) -> 2-3 things to check before deciding, one beat
     each, where to find it (RHP, company filing, bank's site, the app) and what a red flag looks like ->
     the one-line rule to remember -> QUESTION. The checks are plain, widely known investor practice; add no
     number that is not in the FACTS. Never say whether to apply/buy; teach how to judge.
  myth_vs_fact: HOOK ("क्या ये सच है?") -> MYTH (the belief, clearly called a myth, text visual "MYTH: ...") ->
     FACT (what the FACTS say, with a number) -> why it matters for your money -> QUESTION.
  poll: HOOK with the two options -> one fact for option A -> one fact for option B -> what each means for whom ->
     QUESTION "आप कौन सा चुनेंगे? Comment में A या B लिखो". Never recommend one.
  top_list: HOOK ("आज के 3 ...") -> item 3, item 2, item 1 (countdown: the fact AND why it moved / what it
     means, two beats each) -> the common thread or the risk in the list -> QUESTION.
  watching_week: HOOK -> 3 dated events/levels from the FACTS, each with why it matters for your money ->
     QUESTION.
- ENDING (last 5 seconds): the LAST beat is ONE direct question that asks for a comment and is easy to answer,
  e.g. "क्या आप इस IPO में apply करेंगे? Comment में YES या NO लिखो". Nothing after it. Put a short
  like/subscribe line (max 8 words, vary it, never "follow") BEFORE the question, or leave it out.
- comment_question: the exact same question; it is posted as our pinned comment.
- DEPTH (config/skills/6-depth-and-pace.md): never just announce the topic and stop. After the news beat, teach
  at least 3 things the headline alone does not tell (the cause, a term explained, the effect on their money,
  what to check and where). Every beat after the hook gives the viewer a NEW fact or idea; no filler beats
  ("ये बहुत important है", "देखते हैं आगे क्या होता है", repeating the title). The viewer must finish
  knowing something they can use: "this was useful for me".
- Speak to the viewer ("आपके पैसे", "अगर आपके पास ... है"). Short punchy sentences, max 16 words per beat.
- Add one "pattern interrupt" in the middle (a surprising comparison or "लेकिन असली बात ये है...").
- LENGTH: the voice runs at {pace}, so there is room: {words} spoken words per video in total (45-55 seconds),
  9-13 beats. Use the room for knowledge, not padding.
- FACTS: use ONLY facts and numbers that appear in that topic's FACTS block. Never invent numbers, dates,
  names or reasons. If a reason isn't given, say "experts के मुताबिक" only when a headline says so, or skip it.
  IMPACT may also use basic, widely known finance logic (e.g. a higher repo rate can make loans costlier), worded
  as a possibility ("असर पड़ सकता है"), with no new numbers and no price prediction. If it is truly mixed, say so.
  Write numbers in digits exactly as in the facts (e.g. 25,963 / 0.11% / ₹4,279 करोड़).
- Educational/news tone. Never tell people to buy or sell, never give targets.

{visuals}

COVER (the first frame = the thumbnail: the code draws hook_text BIG, in a rotating style and colour scheme,
with the person's photo / logo or the number when there is one; never a chart, so beat 1's visual is ignored):
- person: only someone who really leads/represents this company or event and is named in the FACTS or is
  its well-known head (e.g. Nvidia -> "Jensen Huang", Reliance -> "Mukesh Ambani", RBI -> "Sanjay
  Malhotra"). Use the exact English Wikipedia article title. If unsure, use "".
- company: exact English Wikipedia article title (e.g. "Nvidia", "HDFC Bank", "Reserve Bank of India").
  For a general market topic use "" for both.
- value: copy one number from the FACTS exactly (it is fact-checked like the script).

SEO for each video (Hindi audience, mix Devanagari and English keywords people type):
- title_options: 5 titles ranked best to worst. The WHOLE title must stay under 60 characters with
  " #shorts #topic" added, so each title text is 25-45 characters WITHOUT hashtags. Start with a curiosity
  hook ("Gold क्यों टूटा आज?", "OYO IPO: Apply या Skip?", "ये 3 Stocks आज क्यों उड़े?"), keep the trending
  keyword (Gold, Fed, IPO name, stock name) in it, no emoji (one only for a real warning), no hashtags, no "|" lists, no dates
  unless the date is the news, no ALL CAPS sentences, no clickbait the video does not answer.
  pattern: one of before_you ("IPO में पैसा लगाने से पहले ये जान लें"), mistake ("SIP में ये गलती मत करना"),
  why_question, what_next, number_list, myth_check, dilemma, which_pick, warning, watchlist, hidden_truth.
  Give the 5 options at least 3 different patterns.
- Patterns used twice in the last 7 days (the code rejects a third): {patterns}
- Do not reuse the wording of these recent titles of ours:
{recent}
- title: the same text as title_options[0].title.
- title_hashtags: 1-2 short hashtags for the end of the title (e.g. #gold, #ipo). #shorts is added
  automatically and extra hashtags are dropped if the title gets too long.
- hook_options: 3 first-frame texts (2-4 words each); hook_text is the best of them.
- thumbnail_idea: one line on the best first frame.
- description: 2-3 ORIGINAL sentences in a warm, human tone, like a friend explaining it over chai: what
  happened, why it matters, what to watch. Sentence 1 holds the main search phrase. Do NOT copy or
  rephrase the title, no lists, no hashtags, no call to action, no "in this video". (The code adds the
  call to action, max 3 hashtags and a one-line disclaimer.)
- cta: ONE short call to action for the description that fits this video, either subscribe or comment
  (e.g. "आपका जवाब comment में लिखिए, मैं पढ़ता हूँ।"). Vary it.
- If a topic lists SEARCH PHRASES, build the title, description line 1, first tags and one line in the first
  2 beats around the best phrase that truly matches the story. They are search terms, NOT facts.
- tags: 6-12 tags that describe THIS video, most important first. From these phrases people search
  today, use only the ones that match this video's topic (a tag about another stock/event hurts):
  {keywords}
- hashtags: exactly 3 for the description, first is #shorts.

TOPICS AND THEIR FACTS:
{topics}

Return ONLY JSON:
{{"videos":[{{"topic_index":0,"format":"the topic's format","hook_text":"first-frame text, 2-4 words",
  "hook_tone":"normal|warning|up","hook_options":["...","...","..."],
  "cover":{{"person":"exact English Wikipedia title of the ONE best-known person in this news (CEO, founder,
             chairman, minister, RBI governor) or \"\"","company":"exact English Wikipedia title of the
             company / bank / institution, or \"\"","name":"short display name, e.g. NVIDIA, Reliance",
             "value":"the single most striking number from the FACTS, e.g. -8.2% or ₹4,279 करोड़",
             "tone":"up|down|neutral"}},
  "chip":"2-3 word English topic label, e.g. FED RATE HIKE",
  "beats":[{{"say":"spoken line","visual":{{...}},"fx":"none|punch|shake|flash_up|flash_down"}}],
  "title_options":[{{"title":"...","pattern":"why_question"}}],
  "title":"...","title_hashtags":["#gold"],"thumbnail_idea":"...",
  "description":"...","cta":"...","tags":["..."],"hashtags":["#shorts","...","..."],
  "comment_question":"the exact last-beat question",
  "impact":{{"direction":"positive|negative|mixed","who":"which retail investors","how":"how it reaches their money"}},
  "takeaway":"the one useful thing the viewer learns that the headline does not say"}}]}}
{skill}"""


def _fmt_trending(shorts: list[dict], k: int = 25) -> str:
    return "\n".join(f"- {v['views_per_hour']}/h, {v['views']} views, outlier {v['outlier']}: {v['title'][:100]}"
                     for v in shorts[:k]) or "(not available today)"


def _fmt_headlines(items: list[dict]) -> str:
    return "\n".join(f"{i}. [{h['source']}, {h['hours_ago']}h ago] {h['title']}"
                     + (f" | {h['summary'][:250]}" if h.get("summary") else "")
                     + (f" (story: {h['story']})" if h.get("story") else "")
                     + (f" (explains the search '{h['search']}')" if h.get("search") else "")
                     for i, h in enumerate(items, start=1))


def pick_topics(n: int, today: str, shorts: list[dict], headlines: list[dict], snapshot: dict,
                recent: str, demand: str = "(not available today)", last_format: str = "",
                weights: str = "", max_age: float = 6, landscape: str = "") -> list[dict]:
    prompt = PICK_PROMPT.format(n=n, today=today, trending=_fmt_trending(shorts), headlines=_fmt_headlines(headlines),
                                demand=demand, last_format=last_format or "(none yet)",
                                landscape=landscape or "(trend scan not available this run)",
                                weights=weights or "(not learned yet)", max_age=max_age,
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


def write_scripts(today: str, topics: list[dict], keywords: list[str], feedback: str = "", recent: str = "",
                  patterns: str = "") -> list[dict]:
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
                                 patterns=patterns or "(none)", pace=f"{1 + rules.voice_rate() / 100:.2f}x speed",
                                 words="{}-{}".format(*rules.script_words()),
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

Do NOT list: a belief the TEXT clearly labels as a myth and then corrects (myth vs fact videos), the two options
of a poll, opinions asked as questions, requests to comment/like/subscribe, plain definitions, what the viewer
should watch next, general investor checklists (what to check before deciding and where to find it),
translations/paraphrases of the facts, or possible effects on investors worded as a possibility using widely
known finance logic.

{videos}

Return ONLY JSON, one entry per video, "unsupported" empty when all is fine:
{{"checks":[{{"video":0,"unsupported":["the claim, and what the FACTS really say"]}}]}}"""


def unsupported_claims(videos: dict[int, dict], packs: list[dict]) -> dict[int, list[str]]:
    """{topic number: claims its facts don't support}. Catches invented reasons, which the number check can't."""
    if not videos:
        return {}
    blocks = []
    for i, v in videos.items():
        text = "\n".join([str(v.get("title", "")), str(v.get("hook_text", "")), str(v.get("description", "")),
                          str(v.get("cta", "")), script_text(v)])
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
