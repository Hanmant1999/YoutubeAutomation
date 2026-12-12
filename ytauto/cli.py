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

    su = sub.add_parser("story-upload", help="upload/schedule the next parts of built stories (continues where it stopped)")
    su.add_argument("folders", nargs="+", help="e.g. data/stories/the-note-in-the-tiffin")
    su.add_argument("--max", type=int, default=5, help="max uploads this run (each ~1,600 of 10,000 daily units)")
    su.add_argument("--slots", default="13:00,19:00", help="IST publish times for parts after the first")
    su.add_argument("--schedule-first", action="store_true", help="schedule part 1 too, instead of publishing it now")
    su.add_argument("--continue-only", action="store_true",
                    help="only continue series already started on YouTube (what the daily run uses)")

    args = p.parse_args()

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
                        only_parts=only)
        if args.upload:
            from ytauto.story.publish import run_uploads
            sys.exit(run_uploads([out]))
    elif args.cmd == "story-upload":
        from pathlib import Path
        from ytauto.story.publish import run_uploads
        slots = [x.strip() for x in args.slots.split(",") if x.strip()]
        sys.exit(run_uploads([Path(f) for f in args.folders], args.max, slots, first_now=not args.schedule_first,
                             start=not args.continue_only))
    elif args.cmd == "upload":
        from pathlib import Path
        from ytauto.publish.uploader import ensure_right_channel, upload
        ensure_right_channel()
        if args.privacy is None:
            from ytauto.config import load_niche
            args.privacy = load_niche()["channel"].get("upload_privacy", "private")
        for d in args.dirs:
            upload(Path(d), privacy=args.privacy, publish_at=args.publish_at, force=args.force)
