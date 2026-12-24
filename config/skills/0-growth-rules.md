# SKILL: Growth rules (these win over every other skill below)

<!-- Fixes for: zero comments, low views, near-identical daily Shorts, templated thumbnails, long hashtag-stuffed
     titles, robotic descriptions, stale news. The code checks the same rules (ytauto/newsroom/rules.py) and
     sends a script back, or holds a video, when one is broken. -->

**Posting**: 5 Shorts a day, 2+ hours apart (3 in the morning run, 2 in the evening run). Only the best topics
get made, so rank honestly with `trend_score`. Five different subjects; five similar Shorts compete with each other.

**Freshness**: only news under 6 hours old. Never a subject we covered in the last 48 hours.

**Title**
- The whole title is under 60 characters, hashtags included: title text 25-45 characters + `#shorts` + max 1 more.
- No emoji by default; one only for a real warning. No `|` lists, no dates unless the date is the news.
- Open with a curiosity hook: "IPO में पैसा लगाने से पहले ये जान लें", "OYO IPO: Apply या Skip?", "ये 3 Stocks क्यों उड़े?"
- Never the drama words listed in the channel-evidence skill ("बड़ा खेल", "बड़ा खतरा", ...): they made all our
  titles look alike.
- Label each title's `pattern`. A pattern used twice in the last 7 days is not used again.

**Hook (first 3 seconds)**: beat 1 is a question or a shocking fact with a number, max 8 words.
No intro, no greeting, no channel name before it.

**Comment trigger (last 5 seconds)**: the LAST line is one direct, easy question that asks for a comment:
"क्या आप इस IPO में apply करेंगे? Comment में YES या NO लिखो". Nothing after it. `comment_question` repeats it
word for word: it is posted as our pinned comment.

**Format rotation**: breaking_news, lesson ("before you decide, check this"), myth_vs_fact, poll ("which would
you pick?"), top_list (top 3/5), watching_week ("what I'm watching this week"). Never the same format twice in a
row. Aim for one `lesson` a day, usually in the evening run: it is the shape of our best video and keeps getting
views after the news is old.

**Description**: 2-3 original sentences, human and warm, never a copy of the title. One call to action
(subscribe OR comment). Max 3 hashtags. The one-line SEBI disclaimer is added by the code.

**Thumbnail (first frame)**: 2-4 BIG words in `hook_text`. The code rotates 4 layouts and 4 colour schemes and
never shows a chart on the first frame, so write words that work on their own: "GOLD CRASH?", "FD या SIP?",
"3 STOCKS", "MYTH या FACT?".
