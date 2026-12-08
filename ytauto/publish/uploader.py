"""Upload a rendered video + its metadata.json to YouTube (Data API v3, OAuth).

First run opens a browser for consent; the token is cached in token.json (git-ignored).
Each upload costs ~1,600 quota units. Note: until Google audits the API project, YouTube
locks every API upload to Private, whatever privacy is requested.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from ytauto.config import ROOT

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]
TOKEN = ROOT / "token.json"


def _client_secret() -> Path:
    found = sorted(ROOT.glob("client_secret*.json"))
    if not found:
        raise SystemExit("No client_secret*.json in the project folder (see README, stage 6).")
    return found[0]


def credentials() -> Credentials:
    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES) if TOKEN.exists() else None
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    else:
        flow = InstalledAppFlow.from_client_secrets_file(str(_client_secret()), SCOPES)
        creds = flow.run_local_server(port=0, prompt="consent",
                                      authorization_prompt_message="Opening browser for YouTube sign-in: {url}")
    TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return creds


def youtube():
    return build("youtube", "v3", credentials=credentials(), cache_discovery=False)


def channel_info() -> dict:
    resp = youtube().channels().list(part="snippet", mine=True).execute()
    items = resp.get("items", [])
    return items[0]["snippet"] if items else {}


def ensure_right_channel() -> None:
    """Refuse to upload unless the signed-in channel matches channel.handle in niche.yaml."""
    from ytauto.config import load_niche
    want = load_niche()["channel"].get("handle", "").lower()
    got = (channel_info().get("customUrl") or "").lower()
    if want and got != want:
        raise SystemExit(f"Signed in as {got or 'no channel'}, expected {want}. Delete token.json and sign in again, "
                         "choosing the right channel/brand account.")


def upload(video_dir: Path, privacy: str = "private", publish_at: str | None = None, force: bool = False) -> str:
    meta_path = video_dir / "metadata.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("youtube") and not force:
        print(f"  already uploaded: {meta['youtube']['url']} (use --force to upload again)")
        return meta["youtube"]["id"]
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
