import argparse
import sys


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Hindi titles on the Windows console

    p = argparse.ArgumentParser(prog="ytauto", description="YouTube automation pipeline")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="verify the YouTube API key works (costs 1 unit)")

    r = sub.add_parser("research", help="run the daily research engine")
    r.add_argument("--no-search", action="store_true", help="skip keyword search (saves ~2,000 units)")
    r.add_argument("--keywords", type=int, help="limit number of keywords searched this run")

    sh = sub.add_parser("short", help="build a daily market Short (no API key needed)")
    sh.add_argument("kind", choices=["gainers", "losers", "wrap", "gold", "ipo"], nargs="?", default="gainers",
                    help="gainers/losers: top 3 Nifty movers | wrap: why the market moved | gold: gold & silver "
                         "rates | ipo: IPO GMP")
    sh.add_argument("--sme", action="store_true", help="ipo: include SME IPOs")
    sh.add_argument("--voice", default="hi-IN-MadhurNeural", help="e.g. hi-IN-SwaraNeural (female)")
    sh.add_argument("--handle", default=None, help="override the handle from niche.yaml")

    up = sub.add_parser("upload", help="upload rendered video folder(s) to YouTube")
    up.add_argument("dirs", nargs="+", help="e.g. data/output/2026-12-08_gainers")
    up.add_argument("--privacy", choices=["private", "unlisted", "public"], default=None,
                    help="default: channel.upload_privacy in niche.yaml")
    up.add_argument("--publish-at", help="schedule, ISO time e.g. 2026-12-09T12:30:00Z (forces private until then)")
    up.add_argument("--force", action="store_true", help="upload again even if already uploaded")

    dl = sub.add_parser("daily", help="build + upload all daily Shorts (what GitHub Actions runs)")
    dl.add_argument("--formats", help="comma list, e.g. wrap,gold (default: daily.formats in niche.yaml)")
    dl.add_argument("--no-upload", action="store_true", help="build only (dry run)")
    dl.add_argument("--any-date", action="store_true", help="don't skip when data isn't from today (testing)")
    dl.add_argument("--privacy", choices=["private", "unlisted", "public"], default=None)
    dl.add_argument("--count", type=int, help="videos this run (default: daily.count_morning/afternoon in niche.yaml)")

    sub.add_parser("demand", help="show what people are searching on YouTube + Google right now (free)")

    sub.add_parser("engage", help="post question comments, log 24h stats, draft comment replies (every 2 hours)")
    sub.add_parser("weekly", help="weekly report: top/bottom 3 Shorts, update topic + format weights (Sundays)")
    tr = sub.add_parser("trends", help="24-hour trend scan of our niche + strategist analysis (runs before every daily run)")
    tr.add_argument("--count", type=int, default=3, help="slots to plan (default 3)")
    tr.add_argument("--save", action="store_true", help="also write state/trend_brief.md + trend_history.csv")
    rv = sub.add_parser("review", help="Gemini rewrites config/skills/5-channel-evidence.md from the stats (Sundays)")
    rv.add_argument("--dry-run", action="store_true", help="print the new text, save nothing")

    sub.add_parser("whoami", help="sign in and show which YouTube channel uploads will go to")

    lg = sub.add_parser("login", help="sign in to a channel with permission to upload and edit videos")
    lg.add_argument("channel", choices=["story", "finance"], help="story -> token-story.json, finance -> token.json")

    op = sub.add_parser("optimize", help="research + rewrite title/description/tags of existing videos")
    op.add_argument("links", nargs="?", default="", help="video links separated by commas")
    op.add_argument("--channel", choices=["story", "finance"], default="story", help="which sign-in to use")
    op.add_argument("--preview", action="store_true", help="only suggest, don't change the videos")
    op.add_argument("--research", choices=["full", "light"], default="full",
                    help="full: also study winning Shorts (~152 units/video); light: autocomplete only (~51)")
    op.add_argument("--restore", help="put back the old details from a backup.json")

    st = sub.add_parser("story", help="turn a story into a series of ready-to-upload Shorts")
    src = st.add_mutually_exclusive_group(required=True)
    src.add_argument("--file", help="story text file, e.g. stories/my-story.md")
    src.add_argument("--text", help="the story itself")
    src.add_argument("--screenplay", help="skip Gemini: render an existing screenplay.json")
    st.add_argument("--language", default="Hindi", help="Hindi | Hinglish | English | Marathi")
    st.add_argument("--style", default="2D cartoon", help="2D cartoon | Anime | Semi-realistic | 3D animated")
    st.add_argument("--parts", default="auto", help="auto or a number")
    st.add_argument("--name", help="output folder name (default: from the story title)")
    st.add_argument("--only", help="render only these parts, e.g. 1 or 1,3")
    st.add_argument("--upload", action="store_true",
                    help="then upload to the story channel: part 1 public now, the rest scheduled (see story-upload)")
    st.add_argument("--now", type=int, help="then upload: this many parts go public right away (e.g. 1)")
    st.add_argument("--schedule", help="then upload: this many more parts, scheduled (a number, or 'all')")
    st.add_argument("--gap-hours", type=float, default=2, help="hours between scheduled parts (with --now/--schedule)")
    st.add_argument("--playlist", action="store_true", help="with --now/--schedule: also add the parts to a series playlist")

    st.add_argument("--pictures", choices=["mixed", "offline", "ai"], default="mixed",
                    help="mixed: offline characters + AI backgrounds (default); offline: no picture service; ai: old way")

    ch = sub.add_parser("character", help="character pictures saved once and reused in every story (assets/characters)")
    ch.add_argument("do", choices=["add", "list"])
    ch.add_argument("id", nargs="?", help="short name, e.g. moti_dog")
    how = ch.add_mutually_exclusive_group()
    how.add_argument("--prompt", help="draw it once with the free AI picture service")
    how.add_argument("--url", help="download a picture (only ones you may use commercially)")
    how.add_argument("--file", help="a picture on this computer")
    ch.add_argument("--pose", default="idle", help="idle (first), then talk, happy, sad, angry, shock, point, walk, sit ...")
    ch.add_argument("--name")
    ch.add_argument("--gender", choices=["male", "female"])
    ch.add_argument("--age", choices=["child", "young", "adult", "old"])
    ch.add_argument("--keywords", help="words in a character's look that should pick this picture, e.g. 'dog,puppy'")
    ch.add_argument("--faces", choices=["left", "right"], help="which way the picture looks")
    ch.add_argument("--style", default="2D cartoon")
    ch.add_argument("--licence", help="e.g. CC0, own drawing")

    fm = sub.add_parser("film", help="render a film script (stories/*.film.yaml, or a long story as *.film.txt) into one 16:9 cartoon")
    fm.add_argument("script")
    fm.add_argument("--workers", type=int, default=3, help="processes drawing at the same time")
    fm.add_argument("--chapter", type=int, help="only this chapter of a *.film.txt (0 = the opening)")

    fs = sub.add_parser("film-story", help="find a theme people watch now and write a new film script (stories/auto/)")
    fs.add_argument("--minutes", type=float, default=40)
    fs.add_argument("--theme", default="", help="optional wish, e.g. 'a grandmother and her grandson'")

    fk = sub.add_parser("film-kit", help="after a film is rendered: thumbnails, titles, description, tags in one folder")
    fk.add_argument("script")

    fc = sub.add_parser("film-cast", help="turn drawn pictures (<name>_<seed>.png) into film characters and places")
    fc.add_argument("pictures")
    fc.add_argument("--review", default="data/autorig", help="folder for the test sheets")

    fa = sub.add_parser("film-art", help="draw the action pictures of a film script (* lines): list | draw")
    fa.add_argument("what", choices=["list", "draw"])
    fa.add_argument("script")
    fa.add_argument("--part", type=int, default=0)
    fa.add_argument("--parts", type=int, default=1, help="how many machines share the pictures")
    fa.add_argument("--sd", help="the stable-diffusion.cpp program")
    fa.add_argument("--models", help="folder with klein.gguf, qwen.gguf, vae.safetensors")
    fx = sub.add_parser("film-check", help="look for faults in a finished film")
    fx.add_argument("video")
    fx.add_argument("--minutes", type=float, default=0, help="the length that was asked for")
    fx.add_argument("--out", default="data/filmcheck")

    su = sub.add_parser("story-upload", help="upload/schedule the next parts of built stories (continues where it stopped)")
    su.add_argument("folders", nargs="+", help="e.g. data/stories/the-note-in-the-tiffin")
    su.add_argument("--max", default="5", help="max uploads this run, or 'all' (each ~1,600 of 10,000 daily units)")
    su.add_argument("--parts", help="only these parts, e.g. 4-8 or 4,6,7 (default: every part not on YouTube yet)")
    su.add_argument("--now", type=int, help="this many of the uploads go public right away, the rest are scheduled "
                                            "(default: part 1 public, later parts at --slots)")
    su.add_argument("--gap-hours", type=float, help="schedule parts this many hours apart instead of at --slots")
    su.add_argument("--playlist", action="store_true",
                    help="with --now: also add the parts to a series playlist (without --now a playlist is always used)")
    su.add_argument("--slots", default="13:00,19:00", help="IST publish times for parts after the first")
    su.add_argument("--schedule-first", action="store_true", help="schedule part 1 too, instead of publishing it now")
    su.add_argument("--continue-only", action="store_true",
                    help="only continue series already started on YouTube (what the daily run uses)")

    args = p.parse_args()
    if args.cmd in ("story", "story-upload", "character") or args.cmd.startswith("film"):
        from ytauto.story.gemini import story_keys_only
        story_keys_only()                                  # the other Gemini keys are reserved for the daily Shorts

    if args.cmd == "check":
        from ytauto.config import load_niche, youtube_api_key
        from ytauto.research.youtube import YouTubeResearch
        vids = YouTubeResearch(youtube_api_key()).trending(load_niche()["channel"]["region"], max_results=3)
        print("API key OK. Trending now:" if vids else "API responded but returned no videos.")
        for v in vids:
            print(f"  - {v['title']} ({v['views']:,} views)")
    elif args.cmd == "research":
        from ytauto.research.pipeline import run_research
        run_research(skip_search=args.no_search, max_keywords=args.keywords)
    elif args.cmd == "short":
        if args.kind in ("gainers", "losers"):
            from ytauto.shorts.market_movers import make_short
            make_short(args.kind, voice=args.voice, handle=args.handle)
        elif args.kind == "wrap":
            from ytauto.shorts.market_wrap import make_short
            make_short(voice=args.voice)
        elif args.kind == "gold":
            from ytauto.shorts.gold_silver import make_short
            make_short(voice=args.voice)
        elif args.kind == "ipo":
            from ytauto.shorts.ipo_gmp import make_short
            make_short(voice=args.voice, include_sme=args.sme)
    elif args.cmd == "daily":
        from ytauto.daily import run_daily
        fmts = [f.strip() for f in args.formats.split(",") if f.strip()] if args.formats else None
        sys.exit(run_daily(fmts, upload_videos=not args.no_upload, privacy=args.privacy,
                           only_today=not args.any_date, count=args.count))
    elif args.cmd == "engage":
        from ytauto.engage import run_engage
        sys.exit(run_engage())
    elif args.cmd == "weekly":
        from ytauto.weekly import run_weekly
        sys.exit(run_weekly())
    elif args.cmd == "trends":
        from ytauto.newsroom.run import trend_brief
        sys.exit(trend_brief(args.count, save=args.save))
    elif args.cmd == "review":
        from ytauto.review import run_review
        sys.exit(run_review(write=not args.dry_run))
    elif args.cmd == "demand":
        from ytauto.newsroom.demand import as_text, search_demand
        print(as_text(search_demand()))
    elif args.cmd == "whoami":
        from ytauto.publish.uploader import channel_info
        info = channel_info()
        print(f"Signed in. Uploads go to: {info.get('title')} ({info.get('customUrl')})" if info
              else "Signed in, but this Google account has no YouTube channel.")
    elif args.cmd == "login":
        from ytauto.publish.uploader import PROFILES, login, youtube
        login(args.channel)
        me = youtube(args.channel).channels().list(part="snippet", mine=True).execute().get("items", [])
        print(f"Signed in as: {me[0]['snippet']['title'] if me else 'no channel'} "
              f"({me[0]['id'] if me else '-'}). Saved {PROFILES[args.channel]['file'].name}: paste its contents "
              f"into the {PROFILES[args.channel]['env']} GitHub secret.")
    elif args.cmd == "optimize":
        if args.restore:
            from pathlib import Path
            from ytauto.optimize import restore
            restore(Path(args.restore), args.channel)
        else:
            from ytauto.optimize import run_optimize
            sys.exit(run_optimize(args.links, args.channel, apply=not args.preview, research=args.research))
    elif args.cmd == "story":
        from pathlib import Path
        from ytauto.story.pipeline import read_story, run_story
        story = read_story(Path(args.file)) if args.file else args.text
        only = [int(x) for x in args.only.split(",")] if args.only else None
        out = run_story(story, args.language, args.style, args.parts,
                        screenplay_path=Path(args.screenplay) if args.screenplay else None, name=args.name,
                        only_parts=only, pictures=args.pictures)
        if args.now is not None or args.schedule is not None:
            from ytauto.story.publish import run_uploads
            now = args.now or 0
            more = 10_000 if str(args.schedule).lower() in ("all", "all remaining") else int(args.schedule or 0)
            if now + more > 0:
                sys.exit(run_uploads([out], now + more, public_now=now, gap_hours=args.gap_hours,
                                     playlist=args.playlist))
        elif args.upload:
            from ytauto.story.publish import run_uploads
            sys.exit(run_uploads([out]))
    elif args.cmd == "character":
        from ytauto.story import library
        if args.do == "list":
            print(library.listing())
        elif not args.id or not (args.prompt or args.url or args.file):
            p.error("character add needs an id and one of --prompt, --url, --file")
        else:
            library.add(args.id, args.pose, args.prompt, args.url, args.file, args.name, args.gender, args.age,
                        args.keywords, args.faces, args.style, args.licence)
    elif args.cmd == "film":
        from pathlib import Path
        if args.chapter is not None:
            from ytauto.film.longfilm import make_chapter
            make_chapter(Path(args.script), args.chapter, args.workers)
        elif args.script.endswith(".txt"):
            from ytauto.film.longfilm import make_long_film
            make_long_film(Path(args.script), args.workers)
        else:
            from ytauto.film.film import make_film
            make_film(Path(args.script), args.workers)
    elif args.cmd == "film-story":
        from ytauto.film.autostory import make_story
        make_story(args.minutes, args.theme)
    elif args.cmd == "film-kit":
        from pathlib import Path
        from ytauto.film.autostory import make_kit
        make_kit(Path(args.script))
    elif args.cmd == "film-cast":
        from pathlib import Path
        from ytauto.film.autorig import run as rig_all
        rig_all(Path(args.pictures), Path(args.review))
    elif args.cmd == "film-art":
        from pathlib import Path

        from ytauto.film import art
        if args.what == "list":
            print(art.shares(Path(args.script), args.parts))
        else:
            print(f"{art.draw(Path(args.script), args.part, args.parts, args.sd, args.models)} pictures drawn")
    elif args.cmd == "film-check":
        from pathlib import Path
        from ytauto.film.check import check_film
        check_film(Path(args.video), args.minutes, Path(args.out))
    elif args.cmd == "story-upload":
        from pathlib import Path
        from ytauto.story.publish import run_uploads
        slots = [x.strip() for x in args.slots.split(",") if x.strip()]
        wanted = None
        if args.parts:
            wanted = set()
            for chunk in args.parts.replace(" ", "").split(","):
                a, dash, b = chunk.partition("-")   # "4-8", "4-" (4 to the end) or "4"
                if not a:
                    continue
                last = int(b) if b else (999 if dash else int(a))
                wanted |= set(range(int(a), last + 1))
        mx = 10_000 if args.max.lower() == "all" else int(args.max)
        sys.exit(run_uploads([Path(f) for f in args.folders], mx, slots, first_now=not args.schedule_first,
                             start=not args.continue_only, parts_wanted=wanted, public_now=args.now,
                             gap_hours=args.gap_hours,
                             playlist=args.playlist if args.now is not None else True))
    elif args.cmd == "upload":
        from pathlib import Path
        from ytauto.publish.uploader import ensure_right_channel, upload
        ensure_right_channel()
        if args.privacy is None:
            from ytauto.config import load_niche
            args.privacy = load_niche()["channel"].get("upload_privacy", "private")
        for d in args.dirs:
            upload(Path(d), privacy=args.privacy, publish_at=args.publish_at, force=args.force)
