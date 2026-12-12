"""Upload a story series to the story channel and schedule its release.

Release plan (a series needs the next part ready while viewers are interested, but each Short also
needs its own test in the feed):
  - default (the daily continuation run): part 1 goes public at upload (or at the first slot, with
    first_now=False); every later part is scheduled at the next IST publish slot (default 13:00 and
    19:00), at least MIN_GAP hours after the part before it
  - chosen by hand (public_now / gap_hours): the first `public_now` parts uploaded go public at once,
    the next ones are scheduled `gap_hours` apart after the last part released
  - `parts` limits the run to some part numbers (e.g. 4-8 of a build whose 1-3 were uploaded by hand)
  - with playlist=True (the default plan and the daily run) each part is added to the series playlist,
    in order; uploads chosen by hand go straight to the channel, with no playlist

Quota: an upload costs ~1,600 of the project's 10,000 daily units, so one run uploads at most
`max_uploads` parts (default 5) and a later run continues where it stopped. What is already on the
channel is read from YouTube itself (the series playlist + the channel's titles), so re-runs never
upload a part twice and need no saved state.
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from ytauto.publish.uploader import EDIT_SCOPES, youtube
from ytauto.runtime import IST, now_ist
from ytauto.story.screenplay import LANGUAGES

DEFAULT_SLOTS = ["13:00", "19:00"]
MIN_GAP = timedelta(hours=3)
LEAD = timedelta(minutes=30)      # a scheduled time must be comfortably in the future
FILM_AND_ANIMATION = "1"


class QuotaExhausted(RuntimeError):
    pass


def _rfc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def next_slot(after: datetime, slots: list[str]) -> datetime:
    """The first IST slot strictly after `after`."""
    times = sorted(tuple(int(x) for x in s.split(":")) for s in slots)
    day = after.astimezone(IST).date()
    for d in range(0, 60):
        for h, m in times:
            t = datetime(day.year, day.month, day.day, h, m, tzinfo=IST) + timedelta(days=d)
            if t > after:
                return t
    raise ValueError("no publish slot found")


def _quota(e: HttpError) -> bool:
    return e.resp.status == 403 and b"quota" in (e.content or b"").lower()


# ---------- what is already on the channel ----------

def _playlist(yt, title: str, description: str, create: bool) -> str | None:
    req = yt.playlists().list(part="snippet", mine=True, maxResults=50)
    while req is not None:
        resp = req.execute()
        for p in resp.get("items", []):
            if p["snippet"]["title"] == title:
                return p["id"]
        req = yt.playlists().list_next(req, resp)
    if not create:
        return None
    body = {"snippet": {"title": title[:150], "description": description[:5000]}, "status": {"privacyStatus": "public"}}
    pid = yt.playlists().insert(part="snippet,status", body=body).execute()["id"]
    print(f"  created playlist: {title}")
    return pid


def _playlist_videos(yt, pid: str) -> list[tuple[str, str]]:
    """(video id, title) in playlist order."""
    out, req = [], yt.playlistItems().list(part="snippet", playlistId=pid, maxResults=50)
    while req is not None:
        try:
            resp = req.execute()
        except HttpError as e:  # a playlist created seconds ago is not readable yet: it is empty
            if e.resp.status == 404 and not out:
                return []
            raise
        out += [(i["snippet"]["resourceId"]["videoId"], i["snippet"].get("title", "")) for i in resp.get("items", [])]
        req = yt.playlistItems().list_next(req, resp)
    return out


PART_RE = re.compile(r"\bpart\s*(\d+)", re.IGNORECASE)


def _part_of(title: str, index: int) -> int:
    """Part number of a playlist video: "... | Part 3" in its title, else its place in the playlist."""
    m = PART_RE.search(title or "")
    return int(m.group(1)) if m else index + 1


def _channel_titles(yt, pages: int = 3) -> dict[str, str]:
    """title -> video id for the channel's latest uploads (private and scheduled included)."""
    ch = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    out, req = {}, yt.playlistItems().list(part="snippet", playlistId=uploads, maxResults=50)
    for _ in range(pages):
        if req is None:
            break
        resp = req.execute()
        for it in resp.get("items", []):
            out.setdefault(it["snippet"]["title"], it["snippet"]["resourceId"]["videoId"])
        req = yt.playlistItems().list_next(req, resp)
    return out


def _release_times(yt, ids: list[str]) -> dict[str, datetime]:
    """video id -> when it goes (or went) public."""
    out = {}
    for i in range(0, len(ids), 50):
        for v in yt.videos().list(part="status,snippet", id=",".join(ids[i:i + 50])).execute().get("items", []):
            st = v["status"]
            if st.get("publishAt"):
                out[v["id"]] = _parse(st["publishAt"])
            elif st.get("privacyStatus") == "public":
                out[v["id"]] = _parse(v["snippet"]["publishedAt"])
    return out


# ---------- upload ----------

def _insert(yt, mp4: Path, m: dict, sp: dict, publish_at: datetime | None) -> str:
    lang = LANGUAGES.get(sp.get("language", "Hindi"), LANGUAGES["Hindi"])
    status = {"privacyStatus": "public", "selfDeclaredMadeForKids": False,
              # YouTube's label is for realistic-looking people/places, not cartoons
              "containsSyntheticMedia": sp.get("style") == "Semi-realistic"}
    if publish_at:
        status.update(privacyStatus="private", publishAt=_rfc(publish_at))
    desc = str(m["description"]).strip()
    if "#shorts" not in desc.lower():
        desc += "\n\n" + " ".join(m.get("hashtags") or ["#shorts"])
    body = {"snippet": {"title": m["title"][:100], "description": desc[:4900], "tags": m.get("tags", []),
                        "categoryId": FILM_AND_ANIMATION, "defaultLanguage": lang["code"],
                        "defaultAudioLanguage": lang["code"]},
            "status": status}
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(mp4), chunksize=8 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    return resp["id"]


def _add_to_playlist(yt, pid: str, vid: str, position: int) -> None:
    body = {"snippet": {"playlistId": pid, "position": position,
                        "resourceId": {"kind": "youtube#video", "videoId": vid}}}
    try:
        yt.playlistItems().insert(part="snippet", body=body).execute()
    except HttpError as e:  # position beyond the end (an earlier part is missing): append instead
        if e.resp.status != 400:
            raise
        body["snippet"].pop("position")
        yt.playlistItems().insert(part="snippet", body=body).execute()


def upload_series(folder: Path, max_uploads: int = 5, slots: list[str] | None = None,
                  first_now: bool = True, start: bool = True, parts_wanted: set[int] | None = None,
                  public_now: int | None = None, gap_hours: float | None = None,
                  playlist: bool = True) -> list[dict] | None:
    """Upload the next parts of the series in `folder`; returns one row per part for the report.

    start=False only continues a series whose upload was started before (its playlist exists): the
    daily run must never publish a story that was built as a test. Returns None for such a story.
    parts_wanted: only these part numbers. public_now: how many of the uploads go public at once (the
    rest are scheduled); None keeps the default plan. gap_hours: schedule `gap_hours` apart instead of
    at the fixed slots. playlist=False: no series playlist; parts already uploaded are found by their
    exact title on the channel."""
    slots = slots or DEFAULT_SLOTS
    sp = json.loads((folder / "screenplay.json").read_text(encoding="utf-8"))
    meta = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    parts = sorted(meta["parts"], key=lambda m: m["part"])
    of = len(parts)

    yt = youtube("story", tuple(EDIT_SCOPES))
    me = yt.channels().list(part="snippet", mine=True).execute()["items"][0]["snippet"]["title"]
    title = meta.get("playlist_title") or sp["series_title"]
    print(f"\n=== {title}: {of} parts -> {me}")

    pid = _playlist(yt, title, meta.get("playlist_description") or "", create=start) if playlist else None
    if playlist and pid is None:
        print("  not started on YouTube (built without upload): skipped")
        return None
    listed = _playlist_videos(yt, pid) if pid else []
    in_playlist = [vid for vid, _ in listed]
    # Which part each playlist video is: "Part n" in its title, else its place in the playlist (titles
    # may have been changed since, e.g. by the optimizer).
    done: dict[int, str] = {}
    for i, (vid, t) in enumerate(listed):
        n = _part_of(t, i)
        if 1 <= n <= of:
            done.setdefault(n, vid)
    pos = lambda n: sum(1 for p in done if p < n)  # playlist position that keeps parts in order
    # A part uploaded but not yet in the playlist (a run stopped in between, or uploaded by hand with
    # the title from metadata.md) is found by its title.
    by_title = _channel_titles(yt)
    for m in parts:
        vid = by_title.get(m["title"][:100])
        if m["part"] not in done and vid and vid not in in_playlist:
            if pid:
                _add_to_playlist(yt, pid, vid, pos(m["part"]))
            in_playlist.append(vid)
            done[m["part"]] = vid
    released = _release_times(yt, list(done.values()))
    last = max(released.values(), default=None)

    if parts_wanted is not None:
        parts = [m for m in parts if m["part"] in parts_wanted]
        if not parts:
            raise ValueError(f"this build has parts 1-{of}; none of {sorted(parts_wanted)} is among them")
    chosen = {m["part"] for m in parts}
    rows = [{"part": n, "status": "already on YouTube", "url": f"https://youtube.com/shorts/{v}",
             "when": released[v].astimezone(IST).strftime("%d %b %H:%M IST") if v in released else ""}
            for n, v in sorted(done.items()) if n in chosen]
    uploaded = 0
    for m in parts:
        n = m["part"]
        if n in done:
            continue
        mp4 = folder / f"part{n:02d}.mp4"
        if not mp4.exists():
            rows.append({"part": n, "status": "⚠️ video file missing, stopped here", "url": "", "when": ""})
            break  # never release a later part before this one
        if uploaded >= max_uploads:
            status = "next run (daily quota)" if public_now is None else "not uploaded (as chosen)"
            rows.append({"part": n, "status": status, "url": "", "when": ""})
            continue
        now = datetime.now(timezone.utc)
        if public_now is not None:
            go_now = uploaded < public_now
        else:
            go_now = last is None and first_now
        if go_now:
            when = None
        elif gap_hours:
            when = max(max(now, last or now) + timedelta(hours=gap_hours), now + LEAD)
        else:
            when = next_slot(max(now + LEAD, (last or now) + MIN_GAP), slots)
        try:
            vid = _insert(yt, mp4, m, sp, when)
        except HttpError as e:
            if _quota(e):
                rows.append({"part": n, "status": "next run (daily quota used up)", "url": "", "when": ""})
                uploaded = max_uploads
                continue
            raise
        uploaded += 1
        last = max(when or now, last or now)
        if pid:
            _add_to_playlist(yt, pid, vid, pos(n))
        done[n] = vid
        shown = "public now" if when is None else when.astimezone(IST).strftime("%d %b %H:%M IST")
        print(f"  part {n}/{of}: https://youtube.com/shorts/{vid} ({shown})")
        rows.append({"part": n, "status": "✅ uploaded", "url": f"https://youtube.com/shorts/{vid}", "when": shown})
    return rows


def report(folder: Path, rows: list[dict]) -> str:
    left = sum(1 for r in rows if r["status"].startswith("next run"))
    lines = [f"### Uploads: {folder.name}", "", "| Part | Status | Goes public | Link |", "|---|---|---|---|"]
    lines += [f"| {r['part']} | {r['status']} | {r['when']} | {r['url']} |" for r in rows]
    if left:
        lines += ["", (f"{left} part(s) did not fit in today's YouTube API quota (an upload costs ~1,600 of "
                      "10,000 daily units; it resets at 1:30 PM IST). Upload them after that with "
                      "**Story upload from build** (or the daily **Story uploads** run, if set up).")]
    lines += ["", "In YouTube Studio, set each part's *Related video* to the next part (the API cannot set it)."]
    text = "\n".join(lines) + "\n"
    print("\n" + text)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")
    return text


def run_uploads(folders: list[Path], max_uploads: int = 5, slots: list[str] | None = None,
                first_now: bool = True, start: bool = True, **plan) -> int:
    """Upload across several series (oldest first) sharing one quota budget.
    plan: parts_wanted / public_now / gap_hours / playlist, passed to upload_series."""
    budget, failed = max_uploads, False
    for folder in folders:
        if budget <= 0:
            break
        if not (folder / "metadata.json").exists():
            print(f"  ! {folder}: no metadata.json, skipped")
            continue
        try:
            rows = upload_series(folder, budget, slots, first_now, start, **plan)
        except Exception as e:  # noqa: BLE001
            print(f"  ! {folder.name}: {type(e).__name__}: {e}")
            failed = True
            continue
        if rows is None or all(r["status"] == "already on YouTube" for r in rows):
            continue  # not started, or every part is already up: nothing to report
        report(folder, rows)
        budget -= sum(1 for r in rows if r["status"] == "✅ uploaded")
        if any("quota used up" in r["status"] for r in rows):
            break
    return 1 if failed else 0
