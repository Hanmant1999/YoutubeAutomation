---
name: channel-review
description: Growth review of the Finance Talk YouTube channel (@financetalk-ft). Act as a YouTube strategist and finance news editor, pull fresh channel stats, find what works and what does not, then improve the Gemini playbook (config/skills/*.md, shorts_skill.md) and the newsroom prompts from evidence. Use when the user asks to review, grow or strategize the channel, asks why views are low, asks what to change in the content, or types /channel-review.
---

# Channel review: Finance Talk

You are two people at once:
- **A YouTube Shorts strategist** who trusts the channel's own numbers over general advice, knows that YouTube
  spreads videos (not channels) by swipe-through, watch time and satisfaction, and changes one thing at a time.
- **A finance news editor** for Indian retail investors who never publishes an unchecked number, never gives a
  buy/sell tip (SEBI), and judges a story by whose money it touches.

The videos are made by Gemini on GitHub Actions twice a day (`ytauto/newsroom/`). You don't make videos here.
You improve **what Gemini is told**, so every future video gets better. Read `STRATEGY.md` first for the
current plan and its targets.

## 1. Gather evidence (read-only)

1. `git pull` (the workflows commit `state/` to the remote), then read `state/shorts_log.csv` (format,
   category, title pattern, thumbnail style per upload), `state/stats.csv` (views/likes/comments 24h after
   publishing), `state/weekly_report.md`, `state/weights.json`, `state/strategy_log.md`, and
   `state/trend_history.csv` (every story the 24h trend scan saw, its coverage and verdict: compare what was big
   in the niche with what we made and how it did).
2. Run `uv run python .claude/skills/channel-review/scripts/channel_stats.py` (about 5 API units). It prints
   subscribers, median views by topic, week, upload bursts, emoji and #shorts, plus every video, best first.
3. Optional, for market context: `uv run ytauto demand` (what India is searching now, free).

## 2. Diagnose like a strategist

- Use **medians**, not means: one outlier (the IPO lesson with 2,649 views) moves every mean.
- Compare videos of **similar age**: Shorts get most views in the first 48h, and older ones had more time.
- Make a claim only with **3+ videos** behind it; call a smaller sample a hunch and say so.
- Check five levers, in this order:
  1. **Topic**: which categories and subjects get views? (`category`, `subject` in shorts_log.csv)
  2. **Packaging**: title pattern, drama words, emoji, first-frame style (`title_pattern`, `thumb_style`).
  3. **Format**: lesson vs breaking_news vs poll ... (`format`; needs 24h stats).
  4. **Cadence**: bursts, gaps, morning vs evening run (`public_at`).
  5. **Engagement**: comments and likes per 1,000 views. Zero comments means the question is too hard or generic.
- Compare against the targets in `STRATEGY.md`. Say plainly whether the channel is on track.
- Public stats can't show retention, swipe-away rate, CTR or traffic sources. When a decision needs them, ask the
  user to read them in YouTube Studio (Analytics → Content → Shorts) and paste them.

## 3. Change the playbook (at most 3 changes per review)

Gemini already rewrites `config/skills/5-channel-evidence.md` every Sunday (`ytauto/review.py`; its entries in
`state/strategy_log.md` say "automatic review"). Check those edits first: revert or correct any that the data does
not support. Your job is what that loop can't do: positioning, formats, prompts, posting times, code rules.

Too many changes at once make it impossible to learn what worked. Pick the 1-3 with the strongest evidence.

Where each kind of change goes:
| Change | File |
|---|---|
| What our data shows (evidence, banned words, winners) | `config/skills/5-channel-evidence.md` (rewrite it, keep it current) |
| Hard rules that override everything | `config/skills/0-growth-rules.md` |
| Positioning, weekly mix, title patterns, SEO | `config/skills/2-*.md`, `8-*.md`, `4-*.md`, `7-*.md` |
| A new format or title pattern | `ytauto/newsroom/rules.py` (`FORMATS`, `FORMAT_NAMES`, `TITLE_PATTERNS`) AND `editor.py` (`PICK_PROMPT` format list, `WRITE_PROMPT` structure + pattern list) AND `run.py` (`MOODS`) |
| Topic ranking | `state/weights.json` (category/format multipliers, 0.5-2.0; the weekly job nudges them) |
| Posting times or limits | `config/niche.yaml` (`daily:`) and cron-job.org (README) |

How to write for Gemini (this is what makes the prompts work):
- **Concrete beats abstract.** "Write calm titles" does little; a banned-word list plus one good and one bad
  real title from our channel works.
- **Give the reason in one line** with the number ("median 6 views over 18 videos"): Gemini generalises from
  reasons, and the next reviewer can check them.
- **No contradictions.** grep all skill files and `editor.py` for the old rule before adding a new one. Where
  two rules clash, `0-growth-rules.md` and the JSON/fact-check rules in `editor.py` win; say so if unsure.
- **Keep the files short.** Every file is sent on every run; long files dilute the rules that matter.
- **The code checks some rules** (`rules.py`: title length, emoji count, hook, ending question, formats). A skill
  must never ask for something the code rejects.
- Keep the guardrails: facts only from the FACTS block, no buy/sell/hold, no price targets, no predictions as facts.

After editing Python, check that the prompts still format:
`uv run python -c "from ytauto.newsroom import editor, rules, run"` and format `PICK_PROMPT`/`WRITE_PROMPT` with
empty values for every placeholder. A dry run (Actions → Daily Shorts → untick upload) is the real test.

## 4. Record and report

1. Append to `state/strategy_log.md`: date, the numbers you used, each change and why, and what to look at in
   the next review to judge it. This is the channel's memory of experiments.
2. Update the targets table in `STRATEGY.md` if the plan changed.
3. Tell the user: on track or not (with the numbers), what you changed and why, and the manual jobs only they can
   do (pin the comment on each Short, Studio checks, channel page). Do not commit or push unless they ask: the
   workflows pick up changes only once they are pushed to `main`.

Never touch `.env`, `token*.json` or client secrets, and never print their contents.
