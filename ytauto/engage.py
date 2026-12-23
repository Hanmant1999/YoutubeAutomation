"""Engagement run, every 2 hours (.github/workflows/engagement.yml):

1. Posts each Short's question comment once the Short is public (scheduled Shorts are private until then).
   The YouTube Data API cannot pin a comment: pin it in YouTube Studio > Comments, or in the Studio app.
2. Logs views, likes and comments of every Short 24 hours after it went public (state/stats.csv).
3. Reads new viewer comments and writes reply DRAFTS for you to review (state/reply_drafts.md and the run's
   Summary page). Nothing is replied automatically.

Quota: ~50 units per comment posted, ~1 per video read. Well inside the free 10,000 a day.
"""
import os
from datetime import datetime, timedelta, timezone

from ytauto.newsroom import state
from ytauto.runtime import IST

REPLY_PROMPT = """You manage the comments of "Finance Talk", a Hindi/Hinglish YouTube Shorts channel about the Indian
stock market. Draft a reply to each new viewer comment below. The channel owner reviews every draft before posting.

Rules:
- Same language and script as the comment (Hindi, Hinglish or English). 1-2 short sentences, warm and human.
- Thank real answers to our question, add one small useful point, or ask a light follow-up so they reply again.
- Never give buy/sell/hold advice, targets or predictions; if asked, say we share information only and suggest
  checking the facts (results, IPO document) or a SEBI-registered adviser.
- Do not invent facts or numbers. If you don't know, say so kindly.
- Spam, abuse, scams, links or self-promotion: reply exactly "SKIP".

{comments}

Return ONLY JSON: {{"replies":[{{"id":"comment id","reply":"..."}}]}}"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def post_questions(report: list[str]) -> None:
    from ytauto.publish.uploader import post_comment, privacy_of
    posted = state.read_json(state.COMMENTS, {})
    todo = [r for r in state.log() if r.get("video_id") and r.get("comment_question")
            and not r.get("comment_id") and r["video_id"] not in posted]
    if not todo:
        return
    live = privacy_of([r["video_id"] for r in todo])
    for r in todo:
        if live.get(r["video_id"]) != "public":
            continue
        try:
            cid = post_comment(r["video_id"], r["comment_question"])
        except (Exception, SystemExit) as e:  # noqa: BLE001 - SystemExit: the sign-in lacks the comment permission
            report.append(f"- ❌ comment on {r['url']} failed: {e}")
            continue
        posted[r["video_id"]] = {"comment_id": cid, "posted_at": _now().isoformat(), "text": r["comment_question"]}
        report.append(f"- 📌 posted the question on {r['url']}: **pin it** in YouTube Studio > Comments")
    state.write_json(state.COMMENTS, posted)


def log_stats(report: list[str]) -> None:
    from ytauto.publish.uploader import youtube
    done = {s["video_id"] for s in state.stats()}
    due = [r for r in state.log() if r.get("video_id") and r["video_id"] not in done
           and (state.when(r.get("public_at", "")) or _now()) <= _now() - timedelta(hours=24)]
    for i in range(0, len(due), 50):
        chunk = {r["video_id"]: r for r in due[i:i + 50]}
        items = youtube().videos().list(part="statistics", id=",".join(chunk)).execute().get("items", [])
        for v in items:
            r, st = chunk[v["id"]], v.get("statistics", {})
            live = (_now() - state.when(r["public_at"])).total_seconds() / 3600
            state.log_stats({"video_id": v["id"], "logged_at": _now().isoformat(), "hours_live": round(live, 1),
                             "views": st.get("viewCount", 0), "likes": st.get("likeCount", 0),
                             "comments": st.get("commentCount", 0), "title": r["title"], "format": r["format"],
                             "category": r["category"]})
            report.append(f"- 📊 after {live:.0f}h: {st.get('viewCount', 0)} views, {st.get('likeCount', 0)} likes, "
                          f"{st.get('commentCount', 0)} comments: {r['title']}")


def draft_replies(report: list[str]) -> None:
    from ytauto.publish.uploader import recent_uploads, youtube
    from ytauto.story.gemini import generate_json
    yt = youtube()
    me = yt.channels().list(part="id", mine=True).execute()["items"][0]["id"]
    seen = state.read_json(state.SEEN, [])
    seen_set = set(seen)
    new = []
    for v in recent_uploads(15):
        try:
            threads = yt.commentThreads().list(part="snippet", videoId=v["id"], maxResults=30, order="time",
                                               textFormat="plainText").execute().get("items", [])
        except Exception as e:  # noqa: BLE001 - comments off on one video
            print(f"  ! comments of {v['id']}: {e}")
            continue
        for t in threads:
            c = t["snippet"]["topLevelComment"]["snippet"]
            if t["id"] in seen_set or c.get("authorChannelId", {}).get("value") == me:
                continue
            new.append({"id": t["id"], "video": v["title"], "video_id": v["id"], "author": c.get("authorDisplayName", ""),
                        "text": c.get("textDisplay", "")[:500], "answered": t["snippet"].get("totalReplyCount", 0) > 0})
    if not new:
        report.append("- No new viewer comments.")
        return
    block = "\n".join(f"[{c['id']}] on \"{c['video'][:70]}\": {c['text']}" for c in new)
    try:
        replies = {r.get("id"): str(r.get("reply", "")).strip()
                   for r in generate_json(REPLY_PROMPT.format(comments=block), temperature=0.6,
                                          expect="replies").get("replies") or []}
    except Exception as e:  # noqa: BLE001
        report.append(f"- ⚠️ {len(new)} new comments, but drafting failed ({e}); they are kept for the next run.")
        return
    stamp = datetime.now(IST).strftime("%d %b %Y %H:%M IST")
    lines = [f"## New comments, {stamp}", ""]
    for c in new:
        reply = replies.get(c["id"], "")
        lines += [f"**{c['author']}** on [{c['video'][:60]}](https://youtube.com/shorts/{c['video_id']})"
                  + (" (already has a reply)" if c["answered"] else ""),
                  f"> {c['text']}", "",
                  f"Draft: {reply or '(no draft)'}" if reply != "SKIP" else "Draft: SKIP (looks like spam)", ""]
    old = state.DRAFTS.read_text(encoding="utf-8") if state.DRAFTS.exists() else ""
    head = "# Reply drafts (newest first). Review, then reply in YouTube Studio > Comments.\n\n"
    body = old.removeprefix(head)
    state.STATE.mkdir(exist_ok=True)
    state.DRAFTS.write_text(head + "\n".join(lines) + "\n" + body[:200_000], encoding="utf-8")
    state.write_json(state.SEEN, (seen + [c["id"] for c in new])[-3000:])
    report.append(f"- 💬 {len(new)} new comments: reply drafts in state/reply_drafts.md")
    report += [""] + lines


def run_engage() -> int:
    report: list[str] = []
    failed = False
    for step in (post_questions, log_stats, draft_replies):
        try:
            step(report)
        except Exception as e:  # noqa: BLE001 - one step failing never stops the others
            import traceback
            traceback.print_exc()
            report.append(f"- ❌ {step.__name__} failed: {type(e).__name__}: {e}")
            failed = True
    text = f"## Finance Talk engagement ({datetime.now(IST):%d %b %H:%M} IST)\n\n" + "\n".join(report or ["- Nothing to do."]) + "\n"
    print(text)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(text)
    return 1 if failed else 0
