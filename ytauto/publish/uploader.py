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
TOKEN = ROOT / "token.json"


def _client_secret() -> Path:
    found = sorted(ROOT.glob("client_secret*.json"))
    if not found:
        raise SystemExit("No client_secret*.json in the project folder (see README, stage 6).")
    return found[0]


RELOGIN_HELP = ("Fix: on your laptop delete token.json, run `uv run ytauto whoami` (choose Finance Talk), then "
                "paste the new token.json into the YT_TOKEN_JSON GitHub secret. If this happens every ~7 days, "
                "the Google OAuth app is still in 'Testing': publish it to 'In production'.")


def credentials() -> Credentials:
    from_env = os.getenv("YT_TOKEN_JSON", "").strip()
    if from_env:
        creds = Credentials.from_authorized_user_info(json.loads(from_env), SCOPES)
    elif TOKEN.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    else:
        creds = None
    non_interactive = IN_CI or bool(from_env)

    if creds and creds.valid:
        return creds
    if creds and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError as e:
            if non_interactive:
                raise SystemExit(f"YouTube sign-in expired or was revoked ({e}). {RELOGIN_HELP}") from e
            creds = None
        else:
            if not from_env:
                TOKEN.write_text(creds.to_json(), encoding="utf-8")
            return creds
    if non_interactive:
        raise SystemExit(f"No usable YouTube sign-in (set the YT_TOKEN_JSON secret). {RELOGIN_HELP}")

    flow = InstalledAppFlow.from_client_secrets_file(str(_client_secret()), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent",
                                  authorization_prompt_message="Opening browser for YouTube sign-in: {url}")
    TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return creds


@cache
def youtube():
    return build("youtube", "v3", credentials=credentials(), cache_discovery=False)


def channel_info() -> dict:
    resp = youtube().channels().list(part="snippet", mine=True).execute()
    items = resp.get("items", [])
    return items[0]["snippet"] if items else {}


def recent_upload_titles(limit: int = 50) -> set[str]:
    """Titles of the channel's latest uploads (2 quota units). Guards against duplicate uploads on re-runs."""
    yt = youtube()
    ch = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    resp = yt.playlistItems().list(part="snippet", playlistId=uploads, maxResults=min(limit, 50)).execute()
    return {it["snippet"]["title"] for it in resp.get("items", [])}


def ensure_right_channel() -> None:
    """Refuse to upload unless the signed-in channel matches channel.handle in niche.yaml."""
    from ytauto.config import load_niche
    want = load_niche()["channel"].get("handle", "").lower()
    got = (channel_info().get("customUrl") or "").lower()
    if want and got != want:
        raise SystemExit(f"Signed in as {got or 'no channel'}, expected {want}. Delete token.json and sign in again, "
                         "choosing the right channel/brand account.")


def upload(video_dir: Path, privacy: str = "private", publish_at: str | None = None, force: bool = False,
           existing_titles: set[str] | None = None) -> str | None:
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
    req = youtube().videos().insert(part="snippet,status", body=body,
                                    media_body=MediaFileUpload(str(video), chunksize=8 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        progress, resp = req.next_chunk()
        if progress:
            print(f"  uploading {video_dir.name}: {int(progress.progress() * 100)}%")

    vid = resp["id"]
    meta["youtube"] = {"id": vid, "url": f"https://youtube.com/shorts/{vid}",
                       "privacy": resp.get("status", {}).get("privacyStatus"),
                       "uploaded_at": datetime.now(timezone.utc).isoformat()}
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  uploaded: {meta['youtube']['url']} (privacy: {meta['youtube']['privacy']})")
    return vid
