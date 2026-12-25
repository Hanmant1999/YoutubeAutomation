"""The channel's growth rules, checked in code (Gemini is told the same rules in config/skills/0-growth-rules.md).

Titles: at most 60 characters in total (hashtags included), at most 1 emoji, at most 3 hashtags with #shorts
always one of them, and no title pattern more than twice in 7 days.
Hook: beat 1 is a question or a shocking fact (a number), short, with no greeting or channel name.
Ending: the last beat is one direct question that asks for a comment; the same question is the pinned comment.
Formats rotate: never the same format twice in a row. Thumbnails (first frames) rotate style and colours.
"""
import re
from collections import Counter

TITLE_MAX = 60
FORMATS = ["breaking_news", "lesson", "myth_vs_fact", "poll", "top_list", "watching_week"]
FORMAT_NAMES = {"breaking_news": "Breaking news explainer",
                "lesson": "Lesson from today's news: before you decide, check this",
                "myth_vs_fact": "Myth vs fact",
                "poll": "Poll / which would you pick", "top_list": "Top 3 / Top 5 list",
                "watching_week": "What I'm watching this week"}
CATEGORIES = ["gold_silver", "ipo", "stock", "market", "rbi_macro", "personal_finance", "global"]
TITLE_PATTERNS = ["before_you", "mistake", "why_question", "what_next", "number_list", "myth_check", "dilemma",
                  "which_pick", "warning", "watchlist", "hidden_truth"]

_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2190-\u21FF\u2300-\u23FF]\uFE0F?")
_GREETINGS = re.compile(r"दोस्तों|नमस्ते|नमस्कार|स्वागत|hello|\bhi\b|namaste|dosto|welcome|finance talk|फाइनेंस टॉक|"
                        r"आज हम बात|आज की वीडियो|इस वीडियो", re.I)
_COMMENT = re.compile(r"comment|कमेंट|कॉमेंट|कमेंट्स", re.I)


def emoji_count(text: str) -> int:
    return len(_EMOJI.findall(text or ""))


def limit_emoji(text: str, keep: int = 1) -> str:
    """Keep only the first `keep` emoji."""
    seen = 0

    def sub(m):
        nonlocal seen
        seen += 1
        return m.group(0) if seen <= keep else ""
    return re.sub(r"\s{2,}", " ", _EMOJI.sub(sub, text or "")).strip()


def _hashtag(h) -> str:
    h = "#" + re.sub(r"[\s#]+", "", str(h)).lower()
    return h if len(h) > 1 else ""


def fit_title(text: str, extra_tags: list) -> str:
    """Title text + #shorts + up to 2 more hashtags, all within TITLE_MAX characters.
    Hashtags are dropped before words; words are cut only if the text alone is too long."""
    text = limit_emoji(re.sub(r"\s*#[^\s#]+", "", str(text or "")).strip(" |-:"))
    tags = ["#shorts"]
    for h in extra_tags or []:
        h = _hashtag(h)
        if h and h not in tags and len(tags) < 3:
            tags.append(h)
    room = TITLE_MAX - len(" #shorts")
    if len(text) > room:  # cut at a word boundary
        text = text[:room].rsplit(" ", 1)[0].rstrip(" |-:,")
    while len(tags) > 1 and len(f"{text} {' '.join(tags)}") > TITLE_MAX:
        tags.pop()
    return f"{text} {' '.join(tags)}".strip()


def title_text_fits(text: str) -> bool:
    text = re.sub(r"\s*#[^\s#]+", "", str(text or "")).strip()
    return 10 <= len(text) <= TITLE_MAX - len(" #shorts") and emoji_count(text) <= 1


def pick_title(options: list[dict], fallback: str, used_patterns: Counter) -> tuple[str, str]:
    """(title text, pattern): the best-ranked option that fits the length and whose pattern was not used
    twice in the last 7 days. Falls back to the best fitting option, then to anything."""
    opts = [o for o in options if isinstance(o, dict) and str(o.get("title") or "").strip()]
    norm = lambda o: str(o.get("pattern") or o.get("formula") or "").strip().lower()  # noqa: E731
    for o in opts:
        if title_text_fits(o["title"]) and used_patterns[norm(o)] < 2:
            return o["title"], norm(o)
    for o in opts:
        if title_text_fits(o["title"]):
            return o["title"], norm(o)
    if opts:
        return opts[0]["title"], norm(opts[0])
    return fallback, ""


def hook_problem(first_line: str) -> str:
    """'' when beat 1 is a proper hook: a question or a shocking fact, short, no greeting/intro."""
    s = str(first_line or "").strip()
    if not s:
        return "beat 1 is empty"
    if _GREETINGS.search(s):
        return f"beat 1 must not greet, introduce or name the channel: {s!r}"
    if len(s.split()) > 12:
        return f"beat 1 must be max 10 words so it fits in the first 3 seconds: {s!r}"
    if not ("?" in s or "!" in s or re.search(r"\d", s)):
        return f"beat 1 must be a question or a shocking fact with a number: {s!r}"
    return ""


def is_comment_question(line: str) -> bool:
    return "?" in str(line or "") and bool(_COMMENT.search(str(line or "")))


def end_on_question(video: dict) -> str:
    """Make the comment question the very last beat (Gemini sometimes puts like/subscribe after it).
    Returns '' when fine, else what is wrong."""
    beats = video.get("beats") or []
    q = str(video.get("comment_question") or "").strip()
    idx = [i for i, b in enumerate(beats) if is_comment_question(b.get("say", ""))]
    if not idx and q and is_comment_question(q):
        beats.append({"say": q, "visual": {"type": "text", "text": _short(q)}, "fx": "punch"})
        idx = [len(beats) - 1]
    if not idx:
        return ("the last line must be ONE direct question that asks viewers to comment, e.g. "
                "'क्या आप इस IPO में apply करेंगे? Comment में YES या NO लिखो'")
    i = idx[-1]
    if i != len(beats) - 1:
        beats.append(beats.pop(i))
    if not q or not is_comment_question(q):
        video["comment_question"] = beats[-1]["say"]
    return ""


def _short(text: str, n: int = 6) -> str:
    w = str(text).split()
    return " ".join(w[:n]) + ("…" if len(w) > n else "")


def hook_words(text: str, lo: int = 2, hi: int = 4) -> str:
    """The big first-frame text: 2-4 words."""
    words = re.sub(r"\s+", " ", str(text or "")).strip().split(" ")
    return " ".join(words[:hi]) if len(words) >= lo else " ".join(words)


def script_problems(video: dict) -> list[str]:
    """Rule problems that send a script back for a rewrite (after end_on_question has run)."""
    beats = video.get("beats") or []
    out = []
    if beats:
        p = hook_problem(beats[0].get("say", ""))
        if p:
            out.append(p)
    e = end_on_question(video)
    if e:
        out.append(e)
    fmt = str(video.get("format") or "")
    if fmt and fmt not in FORMATS:
        out.append(f"format must be one of {FORMATS}")
    opts = video.get("title_options") or []
    if opts and not any(title_text_fits(o.get("title", "")) for o in opts if isinstance(o, dict)):
        out.append(f"every title is too long: titles must be at most {TITLE_MAX - 8} characters without hashtags")
    lo, hi = script_words()
    n = sum(len(str(b.get("say") or "").split()) for b in beats)
    if n < lo - 15:   # a little slack: the rewrite is for scripts that only touch the topic
        out.append(f"the script is too thin ({n} spoken words): write {lo}-{hi} words that teach at least 3 things "
                   "the headline does not tell (the cause, a term explained, the effect on the viewer's money, "
                   "what to check and where)")
    return out


def voice_rate() -> int:
    """Narration speed in % faster than normal (niche.yaml daily.voice_rate_percent)."""
    from ytauto.config import load_niche
    return int((load_niche().get("daily") or {}).get("voice_rate_percent", 25))


def script_words(rate: int | None = None) -> tuple[int, int]:
    """Spoken words that fill a 45-55 second Short at this voice speed: 110-140 at +25%.
    (The Hindi voice says about 2 words a second at normal speed, plus pauses between beats.)"""
    k = 1 + (voice_rate() if rate is None else rate) / 100
    return int(round(88 * k / 5) * 5), int(round(112 * k / 5) * 5)


def checklist(meta: dict, *, previous_format: str, uploads_today: int, max_per_day: int, max_news_age: float) -> dict:
    """The output checklist, ticked before every upload. {item: (ok, detail)}."""
    script = meta.get("script") or []
    age = meta.get("news_age_hours")
    q = str(meta.get("pinned_comment") or "")
    return {
        "Title under 60 characters": (len(meta.get("title", "")) <= TITLE_MAX, f"{len(meta.get('title', ''))} chars"),
        # the big hook words are on screen from frame 0; the spoken hook must start at once
        "Hook in the first 3 seconds": (not hook_problem(script[0] if script else "")
                                        and float(meta.get("hook_start") or 0) <= 0.5,
                                        f"starts at {meta.get('hook_start', 0)}s, spoken by {meta.get('hook_seconds', '?')}s"),
        "Ending asks a comment question": (bool(script) and is_comment_question(script[-1]), (script[-1][:60] if script else "")),
        "Format differs from the previous Short": (meta.get("format") != previous_format,
                                                   f"{meta.get('format')} after {previous_format or '-'}"),
        f"News is fresh (under {max_news_age:g}h)": (age is not None and float(age) <= max_news_age, f"{age}h"),
        f"Daily limit of {max_per_day} not exceeded": (uploads_today < max_per_day, f"{uploads_today} today"),
        "Pinned comment queued": (is_comment_question(q), q[:60]),
    }
