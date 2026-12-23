"""Upload a rendered video + its metadata.json to YouTube (Data API v3, OAuth).

Locally, the first run opens a browser for consent; the token is cached in token.json (git-ignored).
In GitHub Actions, the same token's JSON comes from the YT_TOKEN_JSON secret (it already contains the
client id/secret and refresh token), and no browser is ever opened.
Each upload costs ~1,600 quota units. Note: until Google audits the API project, YouTube
locks every API upload to Private, whatever privacy is requested.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from functools import cache

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from ytauto.config import ROOT
from ytauto.runtime import IN_CI

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]
# Editing the title/description/tags of existing videos needs youtube.force-ssl (it also covers reading).
EDIT_SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl"]
TOKEN = ROOT / "token.json"
_YT = "https://www.googleapis.com/auth/youtube"

# One sign-in per channel: a local token file, and the GitHub secret that holds the same JSON.
# Each channel can sign in through its own Google Cloud project ("client" = the OAuth client JSON file
# prefix), so each gets its own 10,000 API units a day. The story channel falls back to the shared client.
PROFILES = {
    "finance": {"file": TOKEN, "env": "YT_TOKEN_JSON", "name": "Finance Talk", "client": "client_secret"},
    "story": {"file": ROOT / "token-story.json", "env": "YT_STORY_TOKEN_JSON", "name": "the story channel",
              "client": "story_client_secret"},
}


def _client_secret(profile: str = "finance") -> Path:
    found = sorted(ROOT.glob(f"{PROFILES[profile]['client']}*.json")) or sorted(ROOT.glob("client_secret*.json"))
    if not found:
        raise SystemExit("No client_secret*.json in the project folder (see README, stage 6).")
    print(f"Signing in with the OAuth client {found[0].name}")
    return found[0]


def relogin_help(profile: str = "finance") -> str:
    pr = PROFILES[profile]
    return (f"Fix: on your laptop run `uv run ytauto login {profile}` (choose {pr['name']}), then paste the new "
            f"{pr['file'].name} into the {pr['env']} GitHub secret. If this happens every ~7 days, the Google "
            "OAuth app is still in 'Testing': publish it to 'In production'.")


RELOGIN_HELP = relogin_help("finance")


def _covered(scope: str, granted: set[str]) -> bool:
    """force-ssl and the full youtube scope include readonly access."""
    if scope in granted:
        return True
    return scope == f"{_YT}.readonly" and bool(granted & {_YT, f"{_YT}.force-ssl"})


def credentials(profile: str = "finance", scopes: list[str] = SCOPES) -> Credentials:
    pr = PROFILES[profile]
    token_file: Path = pr["file"]
    from_env = os.getenv(pr["env"], "").strip()
    if from_env:
        info = json.loads(from_env)
    elif token_file.exists():
        info = json.loads(token_file.read_text(encoding="utf-8"))
    else:
        info = None
    non_interactive = IN_CI or bool(from_env)
    help_ = relogin_help(profile)
    if info and not {"refresh_token", "client_id", "client_secret"} <= set(info):
        where = f"The {pr['env']} secret" if from_env else str(token_file)
        what = ("holds the OAuth client file (client_secret*.json), not the sign-in"
                if {"installed", "web"} & set(info) else f"is not a sign-in file (it has {sorted(info)})")
        raise SystemExit(f"{where} {what}. It must be the whole {token_file.name} (with refresh_token, "
                         f"client_id, client_secret). {help_}")

    creds = None
    if info:
        granted = set(info.get("scopes") or [])
        missing = [s for s in scopes if not _covered(s, granted)]
        if granted and missing:
            if non_interactive:
                raise SystemExit(f"The saved YouTube sign-in lacks the permission {missing}. {help_}")
            print(f"The saved sign-in lacks {missing}: signing in again.")
        else:
            # Keep the scopes that were actually granted: refreshing with others fails with invalid_scope.
            creds = Credentials.from_authorized_user_info(info)

    if creds and creds.valid:
        return creds
    if creds and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError as e:
            if non_interactive:
                raise SystemExit(f"YouTube sign-in expired or was revoked ({e}). {help_}") from e
            creds = None
        else:
            if not from_env:
                token_file.write_text(creds.to_json(), encoding="utf-8")
            return creds
    if non_interactive:
        raise SystemExit(f"No usable YouTube sign-in (set the {pr['env']} secret). {help_}")
    return login(profile, scopes)


def login(profile: str = "finance", scopes: list[str] = EDIT_SCOPES) -> Credentials:
    """Browser sign-in. In Google's account chooser, pick the channel (brand account) this profile is for."""
    flow = InstalledAppFlow.from_client_secrets_file(str(_client_secret(profile)), scopes)
    creds = flow.run_local_server(port=0, prompt="consent select_account",
                                  authorization_prompt_message="Opening browser for YouTube sign-in: {url}")
    PROFILES[profile]["file"].write_text(creds.to_json(), encoding="utf-8")
    return creds


@cache
def youtube(profile: str = "finance", scopes: tuple[str, ...] = tuple(SCOPES)):
    return build("youtube", "v3", credentials=credentials(profile, list(scopes)), cache_discovery=False)


def channel_info() -> dict:
    resp = youtube().channels().list(part="snippet", mine=True).execute()
    items = resp.get("items", [])
    return items[0]["snippet"] if items else {}


def recent_uploads(limit: int = 50) -> list[dict]:
    """The channel's latest uploads, newest first: title, hours_ago, views (3 quota units).
    Guards against duplicate uploads on re-runs and stops the newsroom repeating a topic."""
    yt = youtube()
    ch = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(part="snippet", playlistId=uploads, maxResults=min(limit, 50)).execute().get("items", [])
    ids = [it["snippet"]["resourceId"]["videoId"] for it in items]
    views = {}
    if ids:
        for v in yt.videos().list(part="statistics", id=",".join(ids)).execute().get("items", []):
            views[v["id"]] = int(v.get("statistics", {}).get("viewCount", 0) or 0)
    now = datetime.now(timezone.utc)
    out = []
    for vid, it in zip(ids, items):
        when = datetime.fromisoformat(it["snippet"]["publishedAt"].replace("Z", "+00:00"))
        out.append({"id": vid, "title": it["snippet"]["title"], "views": views.get(vid, 0), "uploaded": when,
                    "hours_ago": max((now - when).total_seconds() / 3600, 0)})
    return sorted(out, key=lambda r: r["hours_ago"])


def ensure_right_channel() -> None:
    """Refuse to upload unless the signed-in channel matches channel.handle in niche.yaml."""
    from ytauto.config import load_niche
    want = load_niche()["channel"].get("handle", "").lower()
    got = (channel_info().get("customUrl") or "").lower()
    if want and got != want:
        raise SystemExit(f"Signed in as {got or 'no channel'}, expected {want}. Delete token.json and sign in again, "
                         "choosing the right channel/brand account.")


def _notify_default() -> bool:
    from ytauto.config import load_niche
    return bool(load_niche()["channel"].get("notify_subscribers", True))


def upload(video_dir: Path, privacy: str = "private", publish_at: str | None = None, force: bool = False,
           existing_titles: set[str] | None = None, notify_subscribers: bool | None = None) -> str | None:
    """notify_subscribers: send the new-video notification (bell / subscriptions feed). YouTube sends it when
    the video becomes public, so a scheduled upload notifies at its publish time. None = niche.yaml setting."""
    if notify_subscribers is None:
        notify_subscribers = _notify_default()
    meta_path = video_dir / "metadata.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("youtube") and not force:
        print(f"  already uploaded: {meta['youtube']['url']} (use --force to upload again)")
        return meta["youtube"]["id"]
    if existing_titles is not None and meta["title"] in existing_titles and not force:
        print(f"  skipped: a video titled {meta['title']!r} is already on the channel")
        return None
    video = next(p for p in (video_dir / "short.mp4", video_dir / "video.mp4") if p.exists())

    status = {"privacyStatus": privacy, "selfDeclaredMadeForKids": meta.get("made_for_kids", False),
              "containsSyntheticMedia": meta.get("contains_synthetic_media", True)}
    if publish_at:  # scheduled publishing requires privacy=private
        status.update(privacyStatus="private", publishAt=publish_at)
    body = {
        "snippet": {"title": meta["title"], "description": meta["description"], "tags": meta["tags"],
                    "categoryId": meta.get("category_id", "27"),
                    "defaultLanguage": "hi", "defaultAudioLanguage": "hi"},
        "status": status,
    }
    req = youtube().videos().insert(part="snippet,status", body=body, notifySubscribers=notify_subscribers,
                                    media_body=MediaFileUpload(str(video), chunksize=8 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        progress, resp = req.next_chunk()
        if progress:
            print(f"  uploading {video_dir.name}: {int(progress.progress() * 100)}%")

    vid = resp["id"]
    meta["youtube"] = {"id": vid, "url": f"https://youtube.com/shorts/{vid}",
                       "privacy": resp.get("status", {}).get("privacyStatus"),
                       "notify_subscribers": notify_subscribers,
                       "uploaded_at": datetime.now(timezone.utc).isoformat()}
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  uploaded: {meta['youtube']['url']} (privacy: {meta['youtube']['privacy']})")
    return vid


def comment_client():
    """A client allowed to write comments (youtube.force-ssl). `ytauto login finance` grants it."""
    return youtube("finance", tuple(EDIT_SCOPES))


def post_comment(video_id: str, text: str) -> str:
    """Posts `text` as a top-level comment from the channel itself; returns the comment id (50 quota units).
    The YouTube Data API cannot pin comments: pin it in YouTube Studio > Comments (or the Studio app)."""
    body = {"snippet": {"videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": text}}}}
    resp = comment_client().commentThreads().insert(part="snippet", body=body).execute()
    return resp["id"]


def privacy_of(ids: list[str]) -> dict[str, str]:
    """{video id: public|private|unlisted} (1 unit per 50 videos)."""
    out = {}
    for i in range(0, len(ids), 50):
        for v in youtube().videos().list(part="status", id=",".join(ids[i:i + 50])).execute().get("items", []):
            out[v["id"]] = v["status"]["privacyStatus"]
    return out
