# Finance Talk growth strategy

*Written 24 Dec 2026, from the channel's first 92 uploads. Review it with `/channel-review` in Claude Code.*

## Where we are

158 subscribers, 4,298 views, 92 Shorts. The median Short gets **6 views**.

| What the data shows | Evidence |
|---|---|
| One video made the channel | "आईपीओ में पैसे लगाने से पहले यह जान लें": 2,649 views, 307 likes. That is **59% of all views**, with 10x the like rate of anything else. It was a calm lesson, not news. |
| The new rules are working | Weekly median views went from **3 to 11 to 22** after we moved to 2 spaced-out Shorts a day with fresh news. |
| Bursts kill videos | Shorts uploaded 2+ within 10 minutes: median **2** views. Spaced out: **11**. |
| IPO decisions and named companies work | Supreet IPO "Apply या Avoid?" 159, Atomberg 158, PSU Banks 204, Kotak-IndusInd 85. |
| Gold is overproduced | 18 gold/silver Shorts (20% of output), median **6** views. |
| Titles all look alike | Nearly every title ended in "बड़ा खेल? / बड़ा खतरा?" with 🚨 or 🔥. The hit had none of that. |
| Nobody comments | About 0 comments across 92 videos. |

**One caution:** the big hit is a single video. Before treating it as a rule, open it in YouTube Studio →
Analytics → *Traffic source*. If most views came from the **Shorts feed**, the lesson format is a real
winner. If they came from **External** (someone shared it), it is weaker evidence. The plan still holds,
because IPO decisions also win among the news Shorts, but tell me what you find.

## The strategy

**Positioning: the careful friend for new Indian investors. "पैसा लगाने से पहले समझो".**
Zee Business, CNBC Awaaz and Moneycontrol beat any small channel on speed for a headline. We don't race them.
We explain what a story means for one viewer's money, before they decide. IPOs are home ground: they come with
a decision, a deadline and millions of first-time investors.

**Content system (five Shorts a day: 7, 9, 11 AM and 7, 9 PM, already automated):**
1. **News: an IPO decision or a named company (about 3 a day).** An IPO open today ("Apply या Avoid? पहले ये check करो"), or one
   company's big move and its real reason.
2. **A `lesson` (about 2 a day).** Today's news is the trigger, a durable lesson is the value: "IPO में पैसा लगाने से
   पहले ये 3 बातें check करो". This is the shape of our best video, and lessons keep getting views after the news is old.

**Packaging:** calm, specific titles. No emoji by default. Drama words are banned. New title patterns: `before_you`
("... से पहले ये जान लें") and `mistake` ("ये गलती मत करना").

**Rationed:** gold/silver only on a record or a 2%+ move (max twice a week), Nifty recaps only on big days.

## What changed in the automation today

| Change | Where |
|---|---|
| New `lesson` format + `before_you` / `mistake` title patterns | `ytauto/newsroom/rules.py`, `editor.py`, `run.py` |
| Topic guidance now follows our data (IPO, named companies up; gold, recaps, foreign news down) | `editor.py` pick prompt, `config/skills/2-`, `8-`, `shorts_skill.md` |
| New skill with our own evidence, read by Gemini on every run | `config/skills/5-channel-evidence.md` |
| Emoji off by default, drama words banned | `config/skills/0-`, `4-`, `shorts_skill.md`, `editor.py` |
| Ranking starts from the data: IPO ×1.3, stock ×1.15, gold ×0.7, lesson ×1.25 | `state/weights.json` (the weekly job adjusts it) |
| No-news fallback tries top gainers first, gold last | `config/niche.yaml` |
| `/channel-review` skill for Claude Code, with a stats script | `.claude/skills/channel-review/` |

## Targets

These are goals to steer by, not predictions. Shorts views are noisy, so judge weekly medians, not single videos.

| By | Median views per Short (24h) | Comments per Short | Subscribers |
|---|---:|---:|---:|
| Today | 22 (week median) | ~0 | 158 |
| 21 Jan 2027 (4 weeks) | 60 | 1+ | 300 |
| 18 Mar 2027 (12 weeks) | 150 | 3+ | 1,000 |

If the 4-week target is missed, the next review changes the topic mix first, then packaging.

## Your jobs (YouTube's API can't do these)

**Every day (5 minutes)**
- **Pin the question comment** on each new Short. The Engagement workflow posts it; only you can pin it.
- Reply to comments in the first hours, using `state/reply_drafts.md`. Early replies get more comments.

**Once, this week**
- Check the traffic source of the 2,649-view video (see the caution above).
- Channel page: rename "finance talk" to **Finance Talk**. Make the description's first line the promise:
  *"IPO और Share Market, आसान हिंदी में: पैसा लगाने से पहले समझो."*
- Make two playlists: **"IPO: Apply या Avoid?"** and **"पैसा लगाने से पहले"** (lessons), and add the matching Shorts.
- On new IPO Shorts, set **Related video** (Studio → video → Details) to the 2,649-view IPO lesson. It sends
  feed viewers to our strongest video.

**Never again:** upload several Shorts within minutes, or title a series "Part 3". The "IPO Gyan" Parts 2-5 got
1-7 views each because they were uploaded in a 4-minute burst with titles nobody clicks from the feed.

**Every Sunday, automatic:** after the weekly report, Gemini rewrites `config/skills/5-channel-evidence.md` from
the week's stats (at most 3 changes, numbers checked in code, skipped until 6+ Shorts have 24h stats) and logs
what it changed in `state/strategy_log.md`. To undo a change, revert that commit.

**Every week or two, with Claude:** run `/channel-review` for the bigger changes Gemini may not make (positioning,
new formats, prompts, posting times). It also checks Gemini's automatic edits.

## Next levers, in order

1. **Retention data.** Add the `yt-analytics.readonly` scope at login, so the weekly job learns from average view
   % and swipe-away rate, not only views. This is the biggest upgrade to how the channel learns.
2. **Evergreen lessons on no-news days.** On weekends and holidays, make a lesson from what people search
   ("ipo kaise kharide", "SIP band karna chahiye?") instead of a data Short.
3. **An IPO calendar.** Every mainboard IPO gets its "Apply या Avoid" Short on day 1 and a listing-day follow-up.
4. **A weekly long video at 500+ subscribers**: "इस हफ्ते के IPOs", 8-10 minutes. Long videos build watch hours
   and loyal subscribers, which Shorts alone rarely do.
