# Strategy log

Each `/channel-review` adds an entry: the numbers used, what changed and why, and what to check next time.

## 2026-12-24: first review

**Numbers:** 158 subs, 92 Shorts, median 6 views. Weekly medians 3 → 11 → 22. The IPO lesson Short has 2,649 of
4,298 total views. Gold/silver: 18 Shorts, median 6. Bursts: median 2 vs 11 spaced out. ~0 comments.

**Changes**
1. New `lesson` format (news as trigger, durable lesson as value) with `before_you` / `mistake` title patterns,
   weighted ×1.25. Why: the shape of the one hit.
2. Topic priors: ipo ×1.3, stock ×1.15, personal_finance ×1.1, market/global ×0.8, gold_silver ×0.7. Why: medians by topic.
3. Packaging: no emoji by default, drama words banned. Why: near-identical titles; the hit had neither.

**Check next review**
- Did `lesson` Shorts beat breaking_news on 24h views (need 3+ of each)?
- Did the weekly median rise above 22? Any comments yet?
- Traffic source of the 2,649-view video (ask the user what Studio shows).

## 2026-12-28: automatic review (Gemini, 11 Shorts with 24h stats)

**Changes**
- Prioritized 'stock' category (median 28.5 views, n=4) over 'personal_finance' (median 5 views, n=3).
- Deprioritized 'myth_vs_fact' format (median 5 views, n=3) in favor of 'lesson' format (median 14 views, n=5).
- Shifted recommended upload timing to 'evening' run (median 15.5 views, n=6) over 'morning' run (median 5 views, n=5) and emphasized 'number_punch' thumbnail hooks (median 28 views, n=3).

**Check next review**
- Median views for 'stock' category Shorts stay at or above 28.5 views.
- 'evening' run uploads continue to outpace 'morning' uploads in views.
- Overall median views across all Shorts improves from 11 views toward 25+ views.
