# YouTube Automation: Hindi stock-market channel

Pipeline: **research → script → assets → assemble → review → publish → analytics**, all on free tools.

| Stage | Status |
|---|---|
| 1. Research engine (YouTube trends, keyword outliers, NSE movers, Google Trends) | ✅ built |
| 2. Daily Shorts: gainers, losers, market wrap, gold/silver, IPO GMP (charts, Hindi voice, captions, metadata) | ✅ built |
| 3. LLM scripts for research-driven topics (free tier) | ⏳ next |
| 4. Long 16:9 videos | ⏳ |
| 5. Review dashboard (FastAPI) | ⏳ |
| 6. Upload (YouTube Data API, OAuth) | ✅ built · analytics feedback ⏳ |

## Setup (Windows, with uv)

```powershell
# uv installs Python 3.12 and every dependency, including a bundled ffmpeg
uv sync
copy .env.example .env   # then add your YouTube API key (see below)
```

No separate Python or FFmpeg install is needed.

### Get a free YouTube Data API key

1. Go to https://console.cloud.google.com/ and create a project (e.g. `yt-automation`).
2. **APIs & Services → Library** → enable **YouTube Data API v3**.
3. **APIs & Services → Credentials → Create credentials → API key**.
4. Restrict the key to *YouTube Data API v3*, then paste it into `.env` as `YOUTUBE_API_KEY=...`.

(Uploading later needs an **OAuth client**, not an API key. We'll set that up in stage 6.)

## Run

```powershell
uv run ytauto short gainers             # Top 3 Nifty gainers   (NSE data via yfinance)
uv run ytauto short losers              # Top 3 Nifty losers
uv run ytauto short wrap                # "Why did the market rise/fall/stay flat today?" (sectors, heavyweights, global cues)
uv run ytauto short gold                # Gold & silver rates   (official IBJA rates, 3-month chart)
uv run ytauto short ipo                 # IPO GMP: top 3 open/upcoming mainboard IPOs (add --sme to include SME)
uv run ytauto upload data/output/<folder> [--privacy private|unlisted|public] [--publish-at 2026-12-09T12:30:00Z]
uv run ytauto check                     # verify the YouTube key (1 unit)
uv run ytauto demand                    # what people are searching on YouTube + Google now (free)
uv run ytauto trends                    # 24h trend scan: niche stories, coverage, momentum + strategist verdicts
uv run ytauto research --keywords 3     # cheap test run (~310 units)
uv run ytauto research                  # full daily run (~2,100 units)
```

Shorts are written to `data/output/<date>_<kind>/`: `short.mp4` (1080x1920, ~40s) plus `metadata.json`
(title, description, tags, synthetic-media flag) ready for upload. Run them after the 3:30 PM market close.

Output:
- `data/reports/YYYY-MM-DD_runN.md`: keyword demand table, top outlier Shorts and long videos (topic ideas), NSE movers, rising Google searches, what India is watching.
- `data/ytauto.db`: SQLite history of every run, for spotting trends over time.

## Automation: GitHub Actions (runs with your laptop off)

`.github/workflows/daily-shorts.yml` runs `ytauto daily` every day at about **7 AM and 7 PM IST** on
GitHub's servers: research the day's market news, build the Shorts, then upload each one. In each run the first video goes
public on upload and the next ones are scheduled 2 hours apart: the morning run makes **3** Shorts (7, 9, 11 AM),
the evening run **2** (7, 9 PM), max 5 a day (`daily` in `config/niche.yaml`: `count_morning`, `count_afternoon`,
`publish_gap_hours`, `min_gap_hours`, `max_per_day`).

**Growth rules** (`config/skills/0-growth-rules.md` for Gemini, checked again in `ytauto/newsroom/rules.py`):
only news under 6 hours old; topics ranked by trend score × learned weights; formats rotate (breaking news, lesson,
myth vs fact, poll, top 3/5, what I'm watching this week), never the same twice in a row; whole title under 60
characters with max 1 emoji and max 3 hashtags; the first line is a question or shocking fact; the last line is
one comment question, which is also posted as a comment. Before every upload the run ticks the output checklist
on its Summary page; a video that fails it is held back, not uploaded.

**24-hour trend scan** (`ytauto/newsroom/trendscan.py`, before every topic pick): ~850 niche headlines of the
last 24 hours from 20 feeds (Google News per content pillar in English and Hindi, Business Standard, NDTV Profit,
BusinessLine, ET, Livemint) are grouped into stories by Gemini (flash-lite, to spare the flash quota). The code
counts headlines, outlets, Hindi coverage, momentum (rising/steady/fading), trending YouTube Shorts on the story and
our own Shorts on it; Gemini then gives each story a verdict (cover_now, lesson_angle, watch, skip) and plans the
run. The brief goes to the editor and the run's Summary page, `state/trend_brief.md` and `state/trend_history.csv`.
If the scan fails, the run carries on without it.

**Channel memory (`state/`)** is committed back to the repo by the workflows: `shorts_log.csv` (every upload),
`stats.csv` (views/likes/comments 24h after going public), `reply_drafts.md`, `weights.json`, `weekly_report.md`.

| Workflow | When | What |
|---|---|---|
| Engagement | every 2 hours | posts each Short's question comment once it is public (**pin it by hand**: the YouTube API cannot pin), logs 24h stats, drafts replies to new comments for you to review |
| Weekly Report | Sundays ~8 PM IST | top 3 / bottom 3, raises the weights of what worked and lowers the rest, writes `state/weekly_report.md`; then Gemini rewrites `config/skills/5-channel-evidence.md` from the stats (`ytauto review`, checked in code, logged in `state/strategy_log.md`) |

Posting comments needs the `youtube.force-ssl` permission: `uv run ytauto login finance` grants it; paste the new
`token.json` into the `YT_TOKEN_JSON` secret if the Engagement run says the permission is missing.

**Style and topics:** Gemini follows `config/shorts_skill.md` plus every `.md` file in `config/skills/` (how videos
spread, niche, thumbnail, titles, SEO, weekly content pillars). Edit them or add a file; no code change needed.
Topics also use live search demand: Google Trends (rising + trending today) and YouTube/Google autocomplete.
These show what is popular or growing, not exact search counts. For the top searches it also reads the news that
explains why people search them. **No repeats:** the channel's last 7 days of uploads are checked; the same subject
waits 48 hours and then returns only with something new (`daily.topic_cooldown_hours`, `topic_memory_days`).

**Timing comes from cron-job.org, not GitHub.** GitHub's own schedule started this repo's runs 14-16 hours
late, so the upload workflows have no `schedule:` (Engagement and Weekly Report do: a late start does no harm there). cron-job.org jobs (time zone Asia/Kolkata) call GitHub's
"Run workflow" API, with a fine-grained GitHub token that has *Actions: Read and write* on this repo:

| Job | When | URL (POST) | Body |
|---|---|---|---|
| Daily Shorts | daily, about 07:00 and 19:00 | `https://api.github.com/repos/Hanmant1999/YoutubeAutomation/actions/workflows/daily-shorts.yml/dispatches` | `{"ref":"main","inputs":{"scheduled":"true"}}` |
| Story uploads (optional, not set up: stories are uploaded by hand) | daily 14:15 | `https://api.github.com/repos/Hanmant1999/YoutubeAutomation/actions/workflows/story-uploads.yml/dispatches` | `{"ref":"main"}` |

Headers: `Accept: application/vnd.github+json`, `Authorization: Bearer <token>`,
`X-GitHub-Api-Version: 2022-11-28`. A good call returns **204**. With `scheduled` set, Daily Shorts skips itself
if another run started in the last 3 hours, so a repeated call never uploads twice. Every workflow can still be run by hand.

- **Holidays:** a format is skipped (not failed) when its data isn't from today, e.g. NSE holidays or IBJA closed.
- **No duplicates:** titles already on the channel are skipped, so re-running a day is safe.
- **One failure never blocks the rest.** The run is marked ❌ (GitHub emails you) only if something actually failed.
- **Cover frame:** Shorts have no thumbnail in the feed, so the opening frame is the thumbnail. It shows the
  hook in 2-4 big words, never a chart, in one of 4 layouts (big text, number, question mark, photo of the
  person in the news) and 4 colour schemes, rotated so two Shorts in a row never look the same. Pictures come only from Wikimedia Commons via Wikidata (free licenses; NC/ND and
  fair-use files are refused) and are credited in the description. No free photo: logo only; no free logo:
  the company name. Real people are never AI-generated. Story parts open on a close-up of a character with
  the hook text; `partNN.cover.jpg` / `short.cover.jpg` is that frame.
- **Results:** each run page shows a summary table with links, plus the videos as a downloadable artifact (kept 7 days).
- **Manual run:** Actions → Daily Shorts → *Run workflow* (choose formats, untick *upload* for a dry run).
- **Cost:** ~10-15 min per run, ~300 of the 2,000 free private-repo minutes a month.

### One-time setup

1. **Google Cloud → Google Auth Platform → Audience → Publish app** (switch "Testing" to "In production").
   While in Testing, Google expires the sign-in every 7 days and the automation would stop.
   No verification is needed for your own use; you'll just see the "unverified app" screen once.
2. **Get a fresh long-lived sign-in** (after step 1): delete `token.json`, run `uv run ytauto whoami`,
   choose the **Finance Talk** channel. It must print `@financetalk-ft`.
3. **GitHub → repo → Settings → Secrets and variables → Actions → New repository secret**
   - Name: `YT_TOKEN_JSON`
   - Value: the entire contents of `token.json` (it includes the refresh token and OAuth client).
4. **Actions tab → Daily Shorts → Run workflow** once, with *upload* unticked, and check the artifact videos.

If a run ever fails with "sign-in expired", repeat steps 2 and 3.

## Story Shorts: a story in, a numbered Shorts series out

`.github/workflows/story-shorts.yml` (manual) turns any story into a series of ready-to-upload Shorts
("Part 1/5", "Part 2/5", ...) plus all the upload metadata. Nothing is uploaded: you download and upload yourself.

**How a story becomes videos (all free):**

1. **Screenplay** (Gemini free API): the story is split into parts of ~30-35 s (one plot step each, up to 30 parts). Each part opens with a hook,
   parts 2+ start with a one-line recap, and every part but the last ends on a cliffhanger. Lines become
   character dialogue with emotions and camera directions, and a fixed visual "look" is written for every character.
2. **Characters, offline**: people are drawn in code by the film engine (`ytauto/film/`), so there is no picture limit and
   they look the same in every shot. Age, gender, job and clothing colours come from the screenplay. They walk in, point,
   cry, plead, sit, wave and talk with moving lips. If you saved pictures for a character, those are used instead (below).
3. **Backgrounds**: one AI illustration for each location; if the free service is busy, the rest of the run uses places
   drawn in code (`ytauto/story/places.py`: village well, house, room, forest, river, city, office/school, hills, snow).
4. **Voices** (edge-tts): a different voice/pitch/speed for each character and the narrator.
5. **Animation**: the speaking character acts out the line and the others dim, the camera pushes in on "close" lines,
   shock means shake + hit sound, sad means desaturated, fear/tense means dark vignette, and scenes slide in.
   Captions are word by word, a "Part n/N" badge stays on screen, and an end card says "watch Part n+1".
   Music and sound effects are generated in code (no copyright issues), or use your own royalty-free tracks
   in `assets/music/<mood>*.mp3`.
6. **SEO**: real search phrases from YouTube autocomplete, then Gemini writes the title, description, tags,
   hashtags and pinned comment for every part → `metadata.md`.

**Run it:** Actions → **Story Shorts** → *Run workflow*. Either give a file such as
`stories/example-the-lantern-seller.md` (commit your stories to `stories/`) or paste the story. Pick the
**language** (Hindi, Hinglish, English, Marathi), **art style** (2D cartoon, Anime, Semi-realistic,
3D animated) and **number of parts** (auto = as many as the story needs). It takes about 3-4 minutes per
part. Download the **story-shorts-N** artifact: `part01.mp4 ...`, `metadata.md` (copy-paste ready),
`screenplay.json` and the character images. The metadata is also shown on the run page itself.

**One-time setup:** repo secret `GEMINI_API_KEY_STORY` (free key from https://aistudio.google.com/apikey). Stories and films use only this key.
`GEMINI_API_KEY`, `GEMINI_API_KEY_1` and `GEMINI_API_KEY_2` are for the daily Shorts, used in this order when one reaches its usage limit.
Optional: `POLLINATIONS_TOKEN` (free account at https://enter.pollinations.ai) for faster, watermark-free images.

**Pictures** (workflow input, or `--pictures`): `mixed` (default) = offline characters + AI backgrounds; `offline` = no
picture service at all; `ai` = the old way, everything from the AI picture service. Gemini still writes the screenplay in
every mode; to work without it, re-run an existing one with `--screenplay`.

**Your own character pictures: download once, use in every story.** They are kept in `assets/characters/<id>/`:

```powershell
uv run ytauto character add moti_dog --gender male --age adult --keywords "dog,puppy" --prompt "a friendly brown street dog"
uv run ytauto character add moti_dog --pose talk --file moti-mouth-open.png     # shown while he speaks
uv run ytauto character add moti_dog --pose sad --url https://.../sad-dog.png    # shown on sad lines
uv run ytauto character list
```

**Ready-made:** six characters are already saved, each with talking, walking, happy, sad, angry and shocked pictures:
`meena`, `mohan`, `tara`, `rohan`, `robo`, `zombie` (Toon Characters by Kenney, https://kenney.nl, CC0: free for commercial
use). Gemini may cast them, or put `"actor": "meena"` on a character in `screenplay.json`.

Use one of `--prompt` (AI, once), `--url` or `--file`; the background is removed for you. A character in a story gets the
pictures when a keyword appears in its look, or when the screenplay names its id as `actor`. Poses: talk, walk, happy, sad,
angry, shock, fear, point, cry, sit, ...; a missing one shows the idle picture. Animals need a saved picture. Commit the
folder so GitHub Actions has it, and only use pictures you may use commercially.

**Full-length 16:9 cartoon** (offline engine): `uv run ytauto film stories/aakhri-chitthi.film.yaml`.

**Locally:** add `GEMINI_API_KEY_STORY=...` to `.env`, then
`uv sync --extra story` and `uv run ytauto story --file stories/x.md --language Hindi --style "2D cartoon"`.
To change lines, edit `data/stories/<name>/screenplay.json` and re-run with `--screenplay <that file>`
(the images are reused).

**Normal way: upload by hand.** Leave **public now** and **schedule** at 0, download the artifact, check the videos, and upload
them in YouTube Studio with the titles and descriptions from `metadata.md`.

**Optional, upload and schedule from the build run:** when running *Story Shorts*, choose **public now**
(how many parts go public right away), **schedule** (how many more parts to schedule, or *all remaining*)
and **gap hours** (default 2: the scheduled parts go out 2 hours apart, after the last part released).
Leave both at 0 to only build. The Shorts go straight to the channel, with no playlist (locally, add
`--playlist` if you want one). Locally: `--now 1 --schedule all --gap-hours 2`. An upload costs ~1,600 of the 10,000 daily API units, so
about 6 parts fit in a day; parts that don't fit are listed on the run page.

**Story upload from build** (Actions → *Story upload from build* → *Run workflow*) uploads parts of a build
you already have: give the **build** name as you downloaded it (`story-shorts-12.zip`, `story-shorts-12` or
`12`), the parts **from** / **to** (blank *to* = the last part), how many of them go **public now** (the
first ones) and the **gap hours** for the rest. Example: build 12, from 4 to 8, public now 1, gap 2 → part 4
public now, parts 5-8 at +2 h, +4 h, +6 h, +8 h. No playlist is used. A part is skipped if a video with
exactly its title from `metadata.md` is already on the channel, so a re-run never uploads twice (if you
changed a title on YouTube, start the range after that part). Builds
are kept 30 days. Locally: `uv run ytauto story-upload data/stories/<name> --parts 4-8 --now 1 --gap-hours 2 --max all`.

The **Story uploads** workflow (optional, daily, not set up) uses a series playlist to know which
series were started, so it only continues series uploaded with a playlist (`--playlist`), at the
**1 PM and 7 PM IST** slots, up to 5 parts a run; it never publishes a build that was never uploaded, and
reads what is already on YouTube from the playlist. Run it by hand, or add its cron-job.org job above to run
it daily at 2:15 PM IST. The API cannot set *Related video*: set it to the next part in YouTube Studio.

**Own quota for the story channel:** create a separate Google Cloud project, enable *YouTube Data API v3*,
create an *OAuth client ID* (type: Desktop app) and save its JSON in the project folder as
`story_client_secret.json` (git-ignored). Then run `uv run ytauto login story` and paste the new
`token-story.json` into the `YT_STORY_TOKEN_JSON` secret. Without that file, the story channel shares the
finance channel's project and its quota.

**Monetization hygiene:** use your own stories or public-domain ones, retold in fresh words (the screenplay
step does this). Never use copyrighted characters or films. Keep the "fictional, AI-assisted" line in the
description, and tick *altered or synthetic content* for realistic-looking styles.

## Optimize Shorts SEO: better titles, descriptions and tags for videos already uploaded

**Actions → Optimize Shorts SEO → Run workflow**, paste links separated by commas, pick the channel.
For each video Gemini watches it, finds what people are typing in YouTube search right now
(autocomplete) and which Shorts on the topic are winning this fortnight, then rewrites the title,
description (links, credits and disclaimers are kept) and tags. The before/after table is on the run's
Summary page; `backup.json` in the artifact holds the old details (`uv run ytauto optimize --restore
backup.json --channel story` puts them back). Untick *apply* to only see suggestions.

**One-time setup for the story channel:** on your laptop run `uv run ytauto login story`, choose the
story channel in Google's account list, then paste the whole `token-story.json` into a new repo secret
`YT_STORY_TOKEN_JSON`. (To edit Finance Talk videos, run `uv run ytauto login finance` and update the
`YT_TOKEN_JSON` secret with the new `token.json`: the old sign-in can upload but not edit.)

**Quota:** ~152 units per video in *full* research, ~51 in *light*. The two daily Finance Talk runs use
~9,200 of the 10,000, so on the same Google Cloud project that is ~9 videos/day (full) or ~27 (light).

## How topics are scored

- **Outlier** = views ÷ channel subscribers. A small channel getting huge views means the *topic* is hot.
- **Velocity** = views per hour since publish.
- **Score** = 0.5·log(outlier) + 0.4·log(velocity) + 0.1·engagement.

Edit `config/niche.yaml` to change keywords, region, language or the stock universe.

## Quota budget (10,000 units/day, free)

| Action | Units |
|---|---|
| Keyword search | 100 each |
| Video/channel details, trending | 1 per 50 |
| **Upload a video** | **~1,600** |

A full research run (~2,100) leaves room for about 4–5 uploads a day.

## Rules this project follows

- Every video adds original value (our data, charts, analysis), which keeps it clear of YouTube's "inauthentic content" policy.
- A person reviews every video before it is published.
- Disclose altered or synthetic content when uploading.
- Finance content is **educational only, never buy/sell tips** (SEBI).
