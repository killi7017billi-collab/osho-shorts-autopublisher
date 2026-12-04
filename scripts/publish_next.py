#!/usr/bin/env python3
"""
Automated Daily Publisher: Google Drive -> YouTube Shorts + Instagram Reels
Designed for the Osho Ashtavakra Mahageeta (@RicksClips3000 style) series.

Supports:
  - Sequential queue picking (or --episode ep04 manual selection)
  - --platforms both | youtube | instagram
  - --dry-run (validates queue + metadata without calling upload APIs)
  - Partial-progress safety: saves queue JSON & CSV immediately after each platform succeeds
  - Two Instagram Reels upload modes:
      1) IG_AUTH_MODE="facebook" (Default/Recommended): Direct binary resumable upload via
         rupload.facebook.com — NO external public hosting or S3 bucket needed, even for 90 MB MP4s!
      2) IG_AUTH_MODE="instagram" (Instagram Login graph.instagram.com): Stages temporary MP4 asset
         on a GitHub Release tag (or custom PUBLIC_VIDEO_URL_TEMPLATE), publishes Reel, and deletes
         the temporary staging asset automatically.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

ROOT = Path(__file__).resolve().parents[1]
QUEUE_JSON = ROOT / "queue" / "episodes_queue.json"
QUEUE_CSV = ROOT / "queue" / "episodes_queue.csv"
TOKEN_URI = "https://oauth2.googleapis.com/token"
GRAPH_VERSION = os.environ.get("IG_GRAPH_VERSION", "v22.0")

CSV_COLS = [
    "episode_id", "episode_number", "file_name", "drive_file_id",
    "youtube_title", "youtube_description", "youtube_tags",
    "instagram_caption", "youtube_posted", "youtube_url",
    "instagram_posted", "instagram_url", "posted_at",
]


def load_queue() -> list[dict[str, Any]]:
    with open(QUEUE_JSON, "r", encoding="utf-8") as f:
        return json.load(f)


def save_queue(episodes: list[dict[str, Any]]) -> None:
    with open(QUEUE_JSON, "w", encoding="utf-8") as f:
        json.dump(episodes, f, ensure_ascii=False, indent=2)
    with open(QUEUE_CSV, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLS)
        writer.writeheader()
        for ep in episodes:
            row = {k: ep.get(k, "") for k in CSV_COLS}
            if isinstance(ep.get("youtube_tags"), list):
                row["youtube_tags"] = ", ".join(ep["youtube_tags"])
            writer.writerow(row)


def validate_episode(ep: dict[str, Any]) -> None:
    title = ep["youtube_title"].strip()
    if len(title) > 100:
        raise ValueError(f"[{ep['episode_id']}] YouTube title exceeds 100 chars ({len(title)}): {title}")
    tags = ep.get("youtube_tags", [])
    total_tag_chars = sum(len(t) for t in tags) + max(0, len(tags) - 1)
    if total_tag_chars > 500:
        raise ValueError(f"[{ep['episode_id']}] YouTube tags exceed 500 chars ({total_tag_chars})")
    ig_cap = ep["instagram_caption"].strip()
    if len(ig_cap) > 2200:
        raise ValueError(f"[{ep['episode_id']}] Instagram caption exceeds 2200 chars ({len(ig_cap)})")
    if ig_cap.count("#") > 30:
        raise ValueError(f"[{ep['episode_id']}] Instagram caption has >30 hashtags ({ig_cap.count('#')})")
    if not ep.get("drive_file_id"):
        raise ValueError(f"[{ep['episode_id']}] Missing drive_file_id")


def get_google_credentials() -> Credentials:
    client_id = os.environ["GOOGLE_CLIENT_ID"].strip()
    client_secret = os.environ["GOOGLE_CLIENT_SECRET"].strip()
    refresh_token = os.environ["GOOGLE_REFRESH_TOKEN"].strip()
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri=TOKEN_URI,
        client_id=client_id,
        client_secret=client_secret,
        scopes=[
            "https://www.googleapis.com/auth/drive.readonly",
            "https://www.googleapis.com/auth/youtube.upload",
        ],
    )
    creds.refresh(Request())
    return creds


def download_from_drive(creds: Credentials, file_id: str, dest_path: Path) -> int:
    drive = build("drive", "v3", credentials=creds, cache_discovery=False)
    req = drive.files().get_media(fileId=file_id, supportsAllDrives=True)
    with open(dest_path, "wb") as fh:
        downloader = MediaIoBaseDownload(fh, req, chunksize=8 * 1024 * 1024)
        done = False
        while not done:
            status, done = downloader.next_chunk(num_retries=3)
            if status:
                print(f"  [Drive] Download {int(status.progress() * 100)}%")
    size = dest_path.stat().st_size
    if size < 100_000:
        raise RuntimeError(f"Downloaded file is unexpectedly small ({size} bytes)")
    print(f"  [Drive] Downloaded {dest_path.name} ({size / (1024 * 1024):.2f} MB)")
    return size


def upload_to_youtube(creds: Credentials, ep: dict[str, Any], mp4_path: Path) -> tuple[str, str]:
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    body = {
        "snippet": {
            "title": ep["youtube_title"].strip()[:100],
            "description": ep["youtube_description"].strip(),
            "tags": ep.get("youtube_tags", []),
            "categoryId": str(ep.get("youtube_category_id", "27")),
            "defaultLanguage": "hi",
            "defaultAudioLanguage": "hi",
        },
        "status": {
            "privacyStatus": ep.get("youtube_privacy", "public"),
            "selfDeclaredMadeForKids": bool(ep.get("made_for_kids", False)),
        },
    }
    media = MediaFileUpload(str(mp4_path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    insert_req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    attempt = 0
    while response is None:
        try:
            status, response = insert_req.next_chunk()
            if status:
                print(f"  [YouTube] Upload {int(status.progress() * 100)}%")
        except HttpError as err:
            if err.resp.status in (500, 502, 503, 504) and attempt < 5:
                attempt += 1
                wait_s = 2 ** attempt
                print(f"  [YouTube] Transient HTTP {err.resp.status}, retrying in {wait_s}s...")
                time.sleep(wait_s)
            else:
                raise

    vid_id = response["id"]
    url = f"https://www.youtube.com/shorts/{vid_id}"
    print(f"  [YouTube] Published Short -> {url}")
    return vid_id, url


def _stage_github_release_asset(mp4_path: Path) -> tuple[str, tuple[str, str, int] | None]:
    """
    Creates/reuses a temporary GitHub Release ('ig-media-staging') in a public repo
    so graph.instagram.com can cURL a clean direct HTTPS MP4 link without S3/R2!
    """
    custom_tpl = os.environ.get("PUBLIC_VIDEO_URL_TEMPLATE", "").strip()
    if custom_tpl:
        url = custom_tpl.format(
            file_name=mp4_path.name,
            drive_file_id=os.environ.get("CURRENT_DRIVE_FILE_ID", ""),
        )
        return url, None

    gh_token = os.environ.get("GITHUB_TOKEN", "").strip()
    gh_repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not gh_token or not gh_repo:
        raise RuntimeError(
            "IG_AUTH_MODE='instagram' requires either a public GitHub repo (GITHUB_TOKEN + GITHUB_REPOSITORY) "
            "or PUBLIC_VIDEO_URL_TEMPLATE, OR switch to IG_AUTH_MODE='facebook' for direct binary upload."
        )

    headers = {
        "Authorization": f"Bearer {gh_token}",
        "Accept": "application/vnd.github+json",
    }
    tag = "ig-media-staging"
    r = requests.get(f"https://api.github.com/repos/{gh_repo}/releases/tags/{tag}", headers=headers, timeout=30)
    if r.status_code == 404:
        r = requests.post(
            f"https://api.github.com/repos/{gh_repo}/releases",
            headers=headers,
            json={
                "tag_name": tag,
                "target_commitish": "main",
                "name": "Temporary Instagram Media Staging",
                "prerelease": True,
            },
            timeout=30,
        )
    if not r.ok:
        raise RuntimeError(f"[GitHub Staging Release] HTTP {r.status_code}: {r.text}")
    rel = r.json()
    upload_url = rel["upload_url"].split("{")[0]
    asset_name = f"stage_{int(time.time())}_{mp4_path.name}"

    raw_bytes = mp4_path.read_bytes()
    up = requests.post(
        f"{upload_url}?name={asset_name}",
        headers={
            **headers,
            "Content-Type": "video/mp4",
            "Content-Length": str(len(raw_bytes)),
        },
        data=raw_bytes,
        timeout=300,
    )
    if not up.ok:
        raise RuntimeError(f"[GitHub Staging Upload] HTTP {up.status_code}: {up.text}")
    asset = up.json()
    dl_url = asset["browser_download_url"]
    # Resolve GitHub's 302 redirect to the direct signed objects.githubusercontent.com CDN URL for Meta's cURL!
    redir = requests.get(dl_url, allow_redirects=False, timeout=20)
    direct_url = redir.headers.get("Location") or dl_url
    return direct_url, (gh_repo, gh_token, asset["id"])


def _cleanup_github_release_asset(cleanup_info: tuple[str, str, int] | None) -> None:
    if not cleanup_info:
        return
    gh_repo, gh_token, asset_id = cleanup_info
    try:
        requests.delete(
            f"https://api.github.com/repos/{gh_repo}/releases/assets/{asset_id}",
            headers={"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json"},
            timeout=30,
        )
        print("  [Instagram] Cleaned up temporary GitHub Release staging asset.")
    except Exception as exc:
        print(f"  [Instagram] Warning: failed to delete staging asset {asset_id}: {exc}")


def _raise_with_body(resp: requests.Response, step_name: str) -> None:
    if not resp.ok:
        raise RuntimeError(
            f"[Instagram {step_name}] HTTP {resp.status_code}: {resp.text}\n"
            "TIP: If code=190 (Session has expired), your IG_ACCESS_TOKEN was a 1-hour Short-Lived token. "
            "Use a NEVER-EXPIRING Page Access Token from Meta Graph API Explorer -> Access Token Tool -> Extend Access Token -> Page Token!"
        )


def verify_instagram_token() -> None:
    """Fast 0.3s pre-flight check BEFORE downloading 60MB from Drive or uploading to YouTube."""
    ig_user_id = os.environ["IG_USER_ID"].strip()
    ig_token = os.environ["IG_ACCESS_TOKEN"].strip()
    auth_mode = os.environ.get("IG_AUTH_MODE", "facebook").strip().lower()
    if ig_token.startswith(("IGAA", "IGQV")):
        auth_mode = "instagram"
    host = "https://graph.facebook.com" if auth_mode == "facebook" else "https://graph.instagram.com"
    r = requests.get(
        f"{host}/{GRAPH_VERSION}/{ig_user_id}",
        params={"fields": "id,username", "access_token": ig_token},
        timeout=20,
    )
    _raise_with_body(r, "preflight_token_check")
    info = r.json()
    print(f"  [Instagram Pre-Flight] Token VALID for @{info.get('username', 'account')} (id={info.get('id')}, mode={auth_mode})")


def upload_to_instagram(ep: dict[str, Any], mp4_path: Path) -> tuple[str, str]:
    ig_user_id = os.environ["IG_USER_ID"].strip()
    ig_token = os.environ["IG_ACCESS_TOKEN"].strip()
    auth_mode = os.environ.get("IG_AUTH_MODE", "facebook").strip().lower()
    # Auto-detect Instagram Login tokens (start with IGAA / IGQV) even if IG_AUTH_MODE wasn't set!
    if ig_token.startswith(("IGAA", "IGQV")):
        auth_mode = "instagram"
    host = "https://graph.facebook.com" if auth_mode == "facebook" else "https://graph.instagram.com"

    cleanup_handle = None
    has_public_staging = bool(
        os.environ.get("PUBLIC_VIDEO_URL_TEMPLATE", "").strip()
        or (os.environ.get("GITHUB_TOKEN", "").strip() and os.environ.get("GITHUB_REPOSITORY", "").strip())
    )
    try:
        # Page Access Tokens ('Expires: Never') require `video_url` on graph.facebook.com
        # (rupload.facebook.com throws ProcessingFailedError on Page tokens).
        if has_public_staging or auth_mode != "facebook":
            os.environ["CURRENT_DRIVE_FILE_ID"] = ep["drive_file_id"]
            video_url, cleanup_handle = _stage_github_release_asset(mp4_path)
            print(f"  [Instagram] Staged clean CDN video_url -> creating REELS container on {host}...")
            init_resp = requests.post(
                f"{host}/{GRAPH_VERSION}/{ig_user_id}/media",
                data={
                    "media_type": "REELS",
                    "video_url": video_url,
                    "caption": ep["instagram_caption"].strip(),
                    "share_to_feed": "true" if ep.get("instagram_share_to_feed", True) else "false",
                    "thumb_offset": str(ep.get("thumb_offset_ms", 2000)),
                    "access_token": ig_token,
                },
                timeout=60,
            )
            _raise_with_body(init_resp, "init_container_url")
            container_id = init_resp.json()["id"]
            print(f"  [Instagram] Created REELS container {container_id}, waiting for Meta processing...")
        else:
            # Fallback local binary upload (only when running locally without GitHub staging + with a User Token)
            init_resp = requests.post(
                f"{host}/{GRAPH_VERSION}/{ig_user_id}/media",
                data={
                    "media_type": "REELS",
                    "upload_type": "resumable",
                    "caption": ep["instagram_caption"].strip(),
                    "share_to_feed": "true" if ep.get("instagram_share_to_feed", True) else "false",
                    "thumb_offset": str(ep.get("thumb_offset_ms", 2000)),
                    "access_token": ig_token,
                },
                timeout=60,
            )
            _raise_with_body(init_resp, "init_container")
            container_id = init_resp.json()["id"]
            raw_bytes = mp4_path.read_bytes()
            print(f"  [Instagram] Created resumable container {container_id}, uploading {len(raw_bytes)} bytes...")
            up_resp = requests.post(
                f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{container_id}",
                headers={
                    "Authorization": f"OAuth {ig_token}",
                    "offset": "0",
                    "file_size": str(len(raw_bytes)),
                    "Content-Length": str(len(raw_bytes)),
                },
                data=raw_bytes,
                timeout=300,
            )
            _raise_with_body(up_resp, "rupload_binary")

        # 2. Poll container status until FINISHED (up to 6 minutes)
        for poll in range(1, 25):
            time.sleep(15)
            st_resp = requests.get(
                f"{host}/{GRAPH_VERSION}/{container_id}",
                params={"fields": "status_code,status", "access_token": ig_token},
                timeout=30,
            )
            _raise_with_body(st_resp, "poll_status")
            st_data = st_resp.json()
            code = st_data.get("status_code", "")
            print(f"  [Instagram] Poll {poll}/24 -> status_code={code} ({st_data.get('status', '')})")
            if code == "FINISHED":
                break
            if code in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram media container failed: {st_data}")
        else:
            raise TimeoutError(f"Instagram container {container_id} did not reach FINISHED within 6 minutes")

        # 3. Publish container!
        pub_resp = requests.post(
            f"{host}/{GRAPH_VERSION}/{ig_user_id}/media_publish",
            data={"creation_id": container_id, "access_token": ig_token},
            timeout=60,
        )
        _raise_with_body(pub_resp, "media_publish")
        media_id = pub_resp.json()["id"]

        # Fetch permalink
        perm_resp = requests.get(
            f"{host}/{GRAPH_VERSION}/{media_id}",
            params={"fields": "permalink", "access_token": ig_token},
            timeout=30,
        )
        permalink = perm_resp.json().get("permalink", f"https://www.instagram.com/ (media_id={media_id})")
        print(f"  [Instagram] Published Reel -> {permalink}")
        return media_id, permalink
    finally:
        _cleanup_github_release_asset(cleanup_handle)


def main() -> None:
    parser = argparse.ArgumentParser(description="Auto-publish next Osho Short/Reel from Google Drive")
    parser.add_argument("--episode", default="", help="Optional episode_id override (e.g. ep04)")
    parser.add_argument("--platforms", choices=["both", "youtube", "instagram"], default="both")
    parser.add_argument("--dry-run", action="store_true", help="Validate queue and preview next episode without uploading")
    args = parser.parse_args()

    do_yt = args.platforms in ("both", "youtube")
    do_ig = args.platforms in ("both", "instagram")

    episodes = load_queue()
    for ep in episodes:
        validate_episode(ep)

    target = None
    if args.episode:
        for ep in episodes:
            if ep["episode_id"].lower() == args.episode.lower():
                target = ep
                break
        if not target:
            sys.exit(f"Episode '{args.episode}' not found in {QUEUE_JSON}")
    else:
        for ep in episodes:
            needs_yt = do_yt and not ep.get("youtube_posted", False)
            needs_ig = do_ig and not ep.get("instagram_posted", False)
            if needs_yt or needs_ig:
                target = ep
                break

    if not target:
        print("All queued episodes have already been published for the selected platform(s)!")
        return

    print("=" * 72)
    print(f"Selected Episode : {target['episode_id']} ({target['file_name']})")
    print(f"Drive File ID    : {target['drive_file_id']}")
    print(f"YouTube Title    : {target['youtube_title']}")
    print(f"Target Platforms : YouTube={do_yt and not target.get('youtube_posted')} | Instagram={do_ig and not target.get('instagram_posted')}")
    print("=" * 72)

    if args.dry_run:
        print("[DRY RUN] Queue and all episode metadata entries passed strict validation. Exiting cleanly.")
        return

    if do_ig and not target.get("instagram_posted", False):
        verify_instagram_token()

    creds = get_google_credentials()
    with tempfile.TemporaryDirectory(prefix="osho_pub_") as tmp_dir:
        mp4_path = Path(tmp_dir) / target["file_name"]
        download_from_drive(creds, target["drive_file_id"], mp4_path)

        if do_yt and not target.get("youtube_posted", False):
            vid_id, yt_url = upload_to_youtube(creds, target, mp4_path)
            target["youtube_posted"] = True
            target["youtube_video_id"] = vid_id
            target["youtube_url"] = yt_url
            target["posted_at"] = datetime.now(timezone.utc).isoformat()
            save_queue(episodes)

        if do_ig and not target.get("instagram_posted", False):
            media_id, ig_url = upload_to_instagram(target, mp4_path)
            target["instagram_posted"] = True
            target["instagram_media_id"] = media_id
            target["instagram_url"] = ig_url
            target["posted_at"] = datetime.now(timezone.utc).isoformat()
            save_queue(episodes)

    print(f"SUCCESS: Completed publishing {target['episode_id']}!")


if __name__ == "__main__":
    main()
