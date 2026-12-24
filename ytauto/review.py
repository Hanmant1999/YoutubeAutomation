"""Automatic strategy review, every Sunday after the weekly report (.github/workflows/weekly-report.yml).

Gemini acts as the channel strategist and rewrites ONE file: config/skills/5-channel-evidence.md, the "what works
on our channel" skill that the newsroom sends to Gemini on every run. Everything else stays human-reviewed
(run /channel-review in Claude Code for bigger changes).

Guardrails, because nobody reads this before it goes live:
- The numbers are computed here, in Python (medians of 24h stats, grouped). Gemini only interprets them.
- Skipped when fewer than MIN_SHORTS Shorts have 24h stats in the window: too little data to learn from.
- The new text is checked before it is saved: length, no number that is not in the data or the old file, no
  format / title pattern / category the code does not know, no tip or guarantee words. On any problem the old
  file is kept and the reason goes in the report. A failed review never fails the workflow.
- Every accepted change is appended to state/strategy_log.md, so it can be judged (or reverted with git) later.
"""
import os
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import median

from ytauto.config import ROOT
from ytauto.newsroom import rules, state
from ytauto.newsroom.editor import numbers_in
from ytauto.runtime import IST
from ytauto.story.gemini import GeminiError, generate_json

EVIDENCE = ROOT / "config" / "skills" / "5-channel-evidence.md"
STRATEGY_LOG = state.STATE / "strategy_log.md"
WINDOW_DAYS = 28
MIN_SHORTS = 6        # Shorts with 24h stats in the window before the review may change anything
MIN_BUCKET = 3        # smallest group Gemini may draw a conclusion from
BODY_MIN, BODY_MAX = 500, 4000
BANNED = re.compile(r"target price|price target|guarantee|गारंटी|stop ?loss|पक्का मुनाफा|sure shot|multibagger tip",
                    re.I)
NEGATION = re.compile(r"\b(no|never|not|don't|do not|avoid|without|nor)\b|मत|नहीं|ना\b", re.I)
HEADER = """# SKILL: What works on OUR channel (evidence from our own uploads, updated {date})

<!-- Rewritten automatically every Sunday by ytauto/review.py (Gemini), from state/stats.csv. Edit it by hand any
     time: the next review starts from your text. Bigger changes: run /channel-review in Claude Code. -->

"""

PROMPT = """You are the growth strategist of "Finance Talk" (@financetalk-ft), a Hindi YouTube Shorts channel that
explains Indian stock market and IPO news to new retail investors. You also think like a careful finance editor.

Every Short is written by an AI that reads a short skill file called "What works on OUR channel". Your job:
rewrite that file from this week's evidence, so the next Shorts get more views, comments and subscribers.

THE CURRENT FILE (its claims came from earlier data; keep a claim unless the new data contradicts it):
---
{current}
---

NEW EVIDENCE (computed from our own Shorts of the last {days} days; views/likes/comments are measured 24 hours
after each Short went public, so they are comparable; n = number of Shorts):
{evidence}

RULES FOR YOUR REWRITE
- Claim something only from a group with n >= {min_bucket}. Quote the median and n, e.g. "(median 48 views, n=5)".
  A smaller group is a hunch: leave it out, or call it a hunch.
- Use ONLY numbers that appear in the evidence or in the current file. Do not compute new averages or percentages.
- Change at most 3 things compared with the current file, the ones with the strongest evidence. Keep the rest,
  and always keep the lesson of our best video ever (it is older than this data window) unless a better one appears.
- The code rotates thumb_style and colours itself; the writer only chooses the 2-4 hook words. Give thumbnail
  advice only as advice about those words.
- Names the code understands. Formats: {formats}. Title patterns: {patterns}. Categories: {categories}.
  Never invent a new format, pattern or category.
- Never contradict these hard rules (the code enforces them): max 5 Shorts a day 2+ hours apart, news under 6 hours
  old, title under 60 characters with max 1 emoji, beat 1 is a hook question or a number, the last line asks one
  comment question, no buy/sell/hold advice, no price targets, no predictions presented as facts.
- Write for the AI that writes the Shorts: short, concrete instructions with one real title from the evidence as
  an example where it helps. Plain English, Hindi only inside example titles. Markdown with bold lead-ins.
  {body_min}-{body_max} characters. No top-level "#" heading (the code adds it).

Return ONLY JSON:
{{"body":"the full new file text without the heading",
  "changes":["each change vs the current file and the evidence behind it, one line each (empty list if none)"],
  "check_next":["what next week's numbers should show if the changes work, 1-3 lines"]}}"""


def _num(x) -> int:
    try:
        return int(float(x or 0))
    except ValueError:
        return 0


def measured(days: int = WINDOW_DAYS) -> list[dict]:
    """Shorts with 24h stats in the window, joined with their upload log row (format, pattern, run, ...)."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    logs = {r["video_id"]: r for r in state.log() if r.get("video_id")}
    rows = []
    for s in state.stats():
        at = state.when(s.get("logged_at", ""))
        if not at or at < since:
            continue
        r = {**logs.get(s.get("video_id"), {}), **{k: v for k, v in s.items() if v}}
        r["views"], r["likes"], r["comments"] = _num(r.get("views")), _num(r.get("likes")), _num(r.get("comments"))
        public = state.when(r.get("public_at", ""))
        r["run"] = ("morning" if public.astimezone(IST).hour < 12 else "evening") if public else ""
        rows.append(r)
    return rows


def _group_table(rows: list[dict], key: str) -> list[str]:
    groups = defaultdict(list)
    for r in rows:
        if r.get(key):
            groups[r[key]].append(r)
    if not groups:
        return []
    out = [f"By {key}:", "| value | n | median views | best views | likes per 1k views | comments per Short |"]
    for name, rs in sorted(groups.items(), key=lambda kv: -median(r["views"] for r in kv[1])):
        views = sum(r["views"] for r in rs)
        out.append(f"| {name} | {len(rs)} | {median(r['views'] for r in rs):g} | {max(r['views'] for r in rs)} | "
                   f"{round(1000 * sum(r['likes'] for r in rs) / views) if views else 0} | "
                   f"{sum(r['comments'] for r in rs) / len(rs):.1f} |")
    return out + [""]


def evidence(rows: list[dict]) -> str:
    ranked = sorted(rows, key=lambda r: (r["views"], r["comments"]), reverse=True)
    out = [f"Shorts measured: {len(rows)}. Median views: {median(r['views'] for r in rows):g}. "
           f"Comments in total: {sum(r['comments'] for r in rows)}.", ""]
    for key in ("format", "category", "title_pattern", "thumb_style", "run"):
        out += _group_table(rows, key)
    line = lambda r: (f"- {r['views']} views, {r['likes']} likes, {r['comments']} comments | {r.get('format', '')} | "  # noqa: E731
                      f"{r.get('category', '')} | {r.get('title_pattern', '')} | {r.get('title', '')}")
    out += ["Top 5 Shorts:", *map(line, ranked[:5]), "", "Bottom 5 Shorts:", *map(line, ranked[-5:][::-1])]
    return "\n".join(out)


def problems(body: str, allowed_text: str) -> list[str]:
    """Why the new file text must not be saved ([] when it is fine)."""
    out = []
    if not BODY_MIN <= len(body) <= BODY_MAX:
        out.append(f"length {len(body)} characters, expected {BODY_MIN}-{BODY_MAX}")
    if re.search(r"^#\s", body, re.M):
        out.append("has a top-level heading")
    for m in BANNED.finditer(body):  # "no price targets" restates a rule; "give a price target" breaks it
        if not NEGATION.search(body[max(0, m.start() - 40):m.start()]):
            out.append(f"uses a banned phrase: {m.group(0)!r}")
            break
    known = {round(n, 2) for n in numbers_in(allowed_text)}
    invented = sorted({n for n in numbers_in(body) if abs(n) > 10 and round(n, 2) not in known and n not in (2026, 2027)})
    if invented:
        out.append(f"numbers not in the data or the old file: {invented[:8]}")
    names = set(rules.FORMATS) | set(rules.TITLE_PATTERNS) | set(rules.CATEGORIES)
    code_names = {"hook_text", "comment_question", "trend_score", "hook_tone", "lesson"} | names
    unknown = sorted({t for t in re.findall(r"`([a-z]+(?:_[a-z]+)+)`", body)
                      if t not in code_names and t not in allowed_text})
    if unknown:
        out.append(f"names the code does not know: {unknown}")
    return out


def _log_entry(today: str, n: int, changes: list[str], check_next: list[str]) -> str:
    lines = ["", f"## {today}: automatic review (Gemini, {n} Shorts with 24h stats)", "", "**Changes**"]
    lines += [f"- {c}" for c in changes] or ["- none"]
    lines += ["", "**Check next review**", *[f"- {c}" for c in check_next]] if check_next else []
    return "\n".join(lines) + "\n"


def run_review(write: bool = True) -> int:
    today = datetime.now(IST).date().isoformat()
    rows = measured()
    report = ["", "## Automatic strategy review", ""]

    def finish(msg: str) -> int:
        report.append(msg)
        text = "\n".join(report) + "\n"
        print(text)
        if write and state.REPORT.exists():  # shown under the weekly report
            with open(state.REPORT, "a", encoding="utf-8") as fh:
                fh.write(text)
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
                fh.write(text)
        return 0  # never fail the workflow: the old skill file simply stays

    if len(rows) < MIN_SHORTS:
        return finish(f"Skipped: {len(rows)} Short(s) with 24-hour stats in the last {WINDOW_DAYS} days, "
                      f"{MIN_SHORTS} needed. `{EVIDENCE.name}` unchanged.")

    current = EVIDENCE.read_text(encoding="utf-8") if EVIDENCE.exists() else "(none yet)"
    ev = evidence(rows)
    prompt = PROMPT.format(current=current, days=WINDOW_DAYS, evidence=ev, min_bucket=MIN_BUCKET,
                           formats=", ".join(rules.FORMATS), patterns=", ".join(rules.TITLE_PATTERNS),
                           categories=", ".join(rules.CATEGORIES), body_min=BODY_MIN, body_max=BODY_MAX)
    try:
        reply = generate_json(prompt, temperature=0.3, max_tokens=8192)
    except (GeminiError, ValueError) as e:
        return finish(f"Gemini unavailable ({e}). `{EVIDENCE.name}` unchanged.")

    body = str(reply.get("body") or "").strip()
    changes = [str(c) for c in reply.get("changes") or [] if str(c).strip()]
    check_next = [str(c) for c in reply.get("check_next") or [] if str(c).strip()]
    bad = problems(body, current + "\n" + ev)
    if bad:
        return finish(f"Gemini's rewrite was rejected, `{EVIDENCE.name}` unchanged: " + "; ".join(bad))
    if not changes:
        return finish(f"No change: the evidence of {len(rows)} Shorts supports the current `{EVIDENCE.name}`.")

    report += [f"`{EVIDENCE.name}` updated from {len(rows)} Shorts:", *[f"- {c}" for c in changes]]
    if write:
        EVIDENCE.write_text(HEADER.format(date=today) + body + "\n", encoding="utf-8")
        with open(STRATEGY_LOG, "a", encoding="utf-8") as fh:
            fh.write(_log_entry(today, len(rows), changes, check_next))
    else:
        report += ["", "Dry run, nothing saved. New text:", "", body]
    return finish("")
