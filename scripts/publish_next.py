#!/usr/bin/env python3
"""
Zero-Touch Auto-Publisher v3.0 (Google Drive Folder-Drop + Google Sheet Sync -> YouTube + Instagram)
Works as a drop-in replacement for `scripts/publish_next.py` in `osho-shorts-autopublisher`!

Features:
  1. Auto-syncs Channel 1 (Osho Shorts) from BOTH:
       - Google Sheet `17oSu1vWxslQR_IOc5vgy7VWYUkqR9hyMMlt5IPKxdwo` (ep09, ep10, ...)
       - Google Drive Folder `1kbuMDxJQsV8hD6Ibwdlwf_rjoVsPBwBY` (any new .mp4 dropped in Drive!)
  2. Auto-discovers Channel 2 (`ch2_aslikisse` -> `1NJj0H57xtECH2Q0bBn3hT6bVxwQl7I3G`),
     Channel 3 (`ch3_rahasya_long` -> `1htKsrBu28K6pv-yL5SojOIg9NtA7cqIU`), and
     Channel 4 (`ch4_kids_stories` -> `1uqdCCfZmnDUZP3Cmo-yMY7eLNY6DO_eJ`) directly from Google Drive!
     (Reads `<name>.json` OR `<name>.metadata.json` + `.jpg`/`.png` thumbnail automatically!)
  3. OAuth Scope Safe: Uses `scopes=None` on refresh so existing `drive.readonly` tokens NEVER fail!
  4. Main-Account Fallback Option (`--use-main-fallback`): Lets you publish Channel 2/3/4 videos to your
     primary connected YouTube/Instagram account if `GOOGLE_REFRESH_TOKEN_CH2` isn't added yet.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
def _google_libs():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
    return Request, Credentials, build, HttpError, MediaFileUpload, MediaIoBaseDownload

ROOT = Path(__file__).resolve().parents[1]
TOKEN_URI = "https://oauth2.googleapis.com/token"
GRAPH_VERSION = os.environ.get("IG_GRAPH_VERSION", "v22.0")

# Master Google Sheet for Channel 1 Osho Queue (auto-synced via Drive CSV export)
OSHO_QUEUE_SHEET_ID = "17oSu1vWxslQR_IOc5vgy7VWYUkqR9hyMMlt5IPKxdwo"

# Known legacy duplicate Drive IDs (e.g. pre-remaster ep08 file in Drive) to never re-queue
IGNORED_DRIVE_FILE_IDS = {
    "15IYpolnJYWFAjk1LRrkvNhAVCFQ3jjz_",  # old ep08 pre-v4 file (v4 master 14rVInvIH0ZkXzxsm-VTfeP1SMDifSku0 already published)
    "1zbXxbf7BjVhapAd8jISeF1kaHH-UVWCI",  # early draft of AsliKisse_Panruti_Bank (superseded by Story_v3_30fps)
}

DEFAULT_CHANNELS: dict[str, dict[str, Any]] = {
    "ch1_osho": {
        "name": "Channel 1 — Osho Hindi Spiritual Shorts",
        "format": "shorts_9x16",
        "language": "hi",
        "made_for_kids": False,
        "drive_ready_folder_id": "1kbuMDxJQsV8hD6Ibwdlwf_rjoVsPBwBY",
        "drive_archive_folder_id": "",
        "sheet_id": OSHO_QUEUE_SHEET_ID,
        "auto_discover_drive_mp4": True,
        "supports_instagram": True,
        "queue_file": "queue/episodes_queue.json",
        "csv_file": "queue/episodes_queue.csv",
        "youtube_refresh_token_env": "GOOGLE_REFRESH_TOKEN",
        "ig_user_id_env": "IG_USER_ID",
        "ig_access_token_env": "IG_ACCESS_TOKEN",
        "default_category_id": "27",
        "default_tags": ["osho", "osho hindi", "ashtavakra geeta", "spiritual shorts", "animation"],
    },
    "ch2_aslikisse": {
        "name": "Channel 2 — Asli Kisse / Indian Mystery Shorts",
        "format": "shorts_9x16",
        "language": "hi",
        "made_for_kids": False,
        "drive_ready_folder_id": "1NJj0H57xtECH2Q0bBn3hT6bVxwQl7I3G",
        "drive_archive_folder_id": "1JIscNQ1-gtN_Q762ngBE42knbjYjhmw8",
        "auto_discover_drive_mp4": True,
        "supports_instagram": True,
        "queue_file": "queue/ch2_aslikisse_queue.json",
        "csv_file": "queue/ch2_aslikisse_queue.csv",
        "youtube_refresh_token_env": "GOOGLE_REFRESH_TOKEN_CH2",
        "ig_user_id_env": "IG_USER_ID_CH2",
        "ig_access_token_env": "IG_ACCESS_TOKEN_CH2",
        "default_category_id": "24",
        "default_tags": ["HindiShorts", "IndianMystery", "TrueStoryHindi", "WhatIfHindi", "ShortsIndia"],
    },
    "ch3_rahasya_long": {
        "name": "Channel 3 — Rahasya 3D Long-Form (16:9)",
        "format": "longform_16x9",
        "language": "hi",
        "made_for_kids": False,
        "drive_ready_folder_id": "1htKsrBu28K6pv-yL5SojOIg9NtA7cqIU",
        "drive_archive_folder_id": "15kRb55jrfCgGHa8Qm-7EGbDYL_aV8FSC",
        "auto_discover_drive_mp4": True,
        "supports_instagram": False,
        "queue_file": "queue/ch3_rahasya_long_queue.json",
        "csv_file": "queue/ch3_rahasya_long_queue.csv",
        "youtube_refresh_token_env": "GOOGLE_REFRESH_TOKEN_CH3",
        "default_category_id": "27",
        "default_tags": ["HindiDocumentary", "IndianMystery", "TrueCrimeIndia", "3DAnimationHindi"],
    },
    "ch4_kids_stories": {
        "name": "Channel 4 — Kids 3D Stories (16:9)",
        "format": "longform_16x9",
        "language": "en",
        "made_for_kids": True,
        "drive_ready_folder_id": "1uqdCCfZmnDUZP3Cmo-yMY7eLNY6DO_eJ",
        "drive_archive_folder_id": "1Q7q3ZJckqdoPBn09txc3yq68mV2CzNJs",
        "auto_discover_drive_mp4": True,
        "supports_instagram": False,
        "queue_file": "queue/ch4_kids_stories_queue.json",
        "csv_file": "queue/ch4_kids_stories_queue.csv",
        "youtube_refresh_token_env": "GOOGLE_REFRESH_TOKEN_CH4",
        "default_category_id": "1",
        "default_tags": ["KidsStories", "MoralStoriesForKids", "BedtimeStories", "3DAnimationForKids"],
    },
}

CSV_COLS = [
    "episode_id", "episode_number", "file_name", "drive_file_id",
    "youtube_title", "youtube_description", "youtube_tags",
    "instagram_caption", "youtube_posted", "youtube_url",
    "instagram_posted", "instagram_url", "posted_at",
]


def trim_tags_to_youtube_limit(tags: list[str], limit: int = 485) -> list[str]:
    clean: list[str] = []
    used = 0
    for raw in tags:
        t = str(raw).strip().lstrip("#").strip()
        if not t or t.lower() in {x.lower() for x in clean}:
            continue
        cost = len(t) + (1 if clean else 0)
        if used + cost > limit:
            break
        clean.append(t)
        used += cost
    return clean


def load_json_queue(q_path: Path) -> list[dict[str, Any]]:
    if not q_path.exists():
        return []
    with open(q_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json_and_csv(q_path: Path, csv_path: Path, episodes: list[dict[str, Any]]) -> None:
    q_path.parent.mkdir(parents=True, exist_ok=True)
    with open(q_path, "w", encoding="utf-8") as f:
        json.dump(episodes, f, ensure_ascii=False, indent=2)
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLS)
        writer.writeheader()
        for idx, ep in enumerate(episodes, 1):
            row = {k: ep.get(k, "") for k in CSV_COLS}
            if not row.get("episode_number"):
                row["episode_number"] = idx
            if isinstance(ep.get("youtube_tags"), list):
                row["youtube_tags"] = ", ".join(ep["youtube_tags"])
            writer.writerow(row)


def get_oauth_credentials(refresh_token_env: str) -> Any:
    Request, Credentials, *_ = _google_libs()
    """Refreshes OAuth token with scopes=None so both drive.readonly and full drive tokens work cleanly."""
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get(refresh_token_env, "").strip()
    if not (client_id and client_secret and refresh_token):
        return None
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri=TOKEN_URI,
        client_id=client_id,
        client_secret=client_secret,
        scopes=None,
    )
    creds.refresh(Request())
    return creds


def sync_from_google_sheet(drive_creds: Any, sheet_id: str, episodes: list[dict[str, Any]]) -> bool:
    """Exports the Google Sheet queue as CSV and appends any newly added episodes (e.g. ep09, ep10)."""
    if not sheet_id:
        return False
    try:
        _, _, build, *_ = _google_libs()
        drive = build("drive", "v3", credentials=drive_creds, cache_discovery=False)
        raw_csv = drive.files().export(fileId=sheet_id, mimeType="text/csv").execute()
        text = raw_csv.decode("utf-8-sig") if isinstance(raw_csv, bytes) else str(raw_csv)
        reader = csv.DictReader(io.StringIO(text))
    except Exception as exc:
        print(f"  [Sheet-Sync] Skipped sheet {sheet_id}: {exc}")
        return False

    known_ep_ids = {str(ep.get("episode_id", "")).strip().lower() for ep in episodes}
    known_drive_ids = {str(ep.get("drive_file_id", "")).strip() for ep in episodes}
    added = False

    for row in reader:
        eid = (row.get("episode_id") or "").strip()
        did = (row.get("drive_file_id") or "").strip()
        if not eid or not did:
            continue
        if eid.lower() in known_ep_ids or did in known_drive_ids or did in IGNORED_DRIVE_FILE_IDS:
            continue

        yt_posted = str(row.get("youtube_posted", "")).strip().upper() == "TRUE"
        ig_posted = str(row.get("instagram_posted", "")).strip().upper() == "TRUE"
        tags_raw = [t.strip() for t in (row.get("youtube_tags") or "").split(",") if t.strip()]

        episodes.append({
            "episode_id": eid,
            "episode_number": int(row["episode_number"]) if str(row.get("episode_number", "")).isdigit() else len(episodes) + 1,
            "file_name": (row.get("file_name") or f"{eid}.mp4").strip(),
            "drive_file_id": did,
            "youtube_title": (row.get("youtube_title") or eid).strip()[:100],
            "youtube_description": (row.get("youtube_description") or "").strip(),
            "youtube_tags": trim_tags_to_youtube_limit(tags_raw),
            "instagram_caption": (row.get("instagram_caption") or "").strip()[:2200],
            "youtube_category_id": "27",
            "youtube_privacy": "public",
            "made_for_kids": False,
            "instagram_share_to_feed": True,
            "thumb_offset_ms": 2000,
            "youtube_posted": yt_posted,
            "youtube_video_id": "",
            "youtube_url": (row.get("youtube_url") or "").strip(),
            "instagram_posted": ig_posted,
            "instagram_media_id": "",
            "instagram_url": (row.get("instagram_url") or "").strip(),
            "posted_at": (row.get("posted_at") or "").strip(),
        })
        known_ep_ids.add(eid.lower())
        known_drive_ids.add(did)
        added = True
        print(f"  [Sheet-Sync] Auto-imported new episode from Google Sheet: {eid} ({did})")

    return added


def _read_drive_json(drive: Any, file_id: str) -> dict[str, Any]:
    *_, MediaIoBaseDownload = _google_libs()
    buf = io.BytesIO()
    dl = MediaIoBaseDownload(buf, drive.files().get_media(fileId=file_id, supportsAllDrives=True))
    done = False
    while not done:
        _, done = dl.next_chunk()
    return json.loads(buf.getvalue().decode("utf-8"))


def auto_discover_from_drive(drive_creds: Any, ch_key: str, ch_cfg: dict[str, Any], episodes: list[dict[str, Any]]) -> bool:
    """Scans the channel's Google Drive Ready folder for any new .mp4 (+ optional .json / .metadata.json)."""
    folder_id = ch_cfg.get("drive_ready_folder_id", "").strip()
    if not folder_id or not ch_cfg.get("auto_discover_drive_mp4", True):
        return False

    try:
        _, _, build, *_ = _google_libs()
        drive = build("drive", "v3", credentials=drive_creds, cache_discovery=False)
        order = "name" if ch_key == "ch1_osho" else "createdTime desc"
        resp = drive.files().list(
            q=f"'{folder_id}' in parents and trashed = false",
            fields="files(id,name,mimeType,createdTime)",
            orderBy=order,
            pageSize=100,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
    except Exception as exc:
        print(f"  [Auto-Discover] Drive scan warning for {folder_id}: {exc}")
        return False

    files = resp.get("files", [])
    by_name = {f["name"]: f for f in files}
    known_drive_ids = {str(ep.get("drive_file_id", "")).strip() for ep in episodes}
    known_names = {str(ep.get("file_name", "")).strip().lower() for ep in episodes}

    added = False
    for f in files:
        fname = f["name"]
        fid = f["id"]
        if not fname.lower().endswith(".mp4"):
            continue
        if fid in known_drive_ids or fid in IGNORED_DRIVE_FILE_IDS or fname.lower() in known_names:
            continue

        stem = Path(fname).stem
        base_stem = re.sub(r"_(?:30fps|60fps|1080p|master|final)$", "", stem, flags=re.IGNORECASE)

        sidecar = (
            by_name.get(f"{stem}.json")
            or by_name.get(f"{stem}.metadata.json")
            or by_name.get(f"{base_stem}.json")
            or by_name.get(f"{base_stem}.metadata.json")
        )
        meta: dict[str, Any] = {}
        if sidecar:
            try:
                meta = _read_drive_json(drive, sidecar["id"])
            except Exception as exc:
                print(f"  [Auto-Discover] Warning reading {sidecar['name']}: {exc}")

        thumb_file = (
            by_name.get(f"{stem}.jpg")
            or by_name.get(f"{stem}.png")
            or by_name.get(f"{base_stem}.jpg")
            or by_name.get(f"{base_stem}.png")
        )

        clean_title = re.sub(r"^ep(?:isode)?\d*[_-]?", "", base_stem, flags=re.IGNORECASE).replace("_", " ").replace("-", " ").strip().title()
        is_short = ch_cfg.get("format") == "shorts_9x16"
        fallback_title = f"{clean_title} #Shorts" if is_short and "#shorts" not in clean_title.lower() else clean_title

        yt_title = (meta.get("youtube_title") or meta.get("title") or fallback_title).strip()[:100]
        raw_tags = meta.get("youtube_tags") or meta.get("tags") or ch_cfg.get("default_tags", [])
        if isinstance(raw_tags, str):
            raw_tags = [x.strip() for x in raw_tags.split(",") if x.strip()]
        tags = trim_tags_to_youtube_limit(list(raw_tags))

        hashtags = meta.get("hashtags") or [f"#{t.replace(' ', '')}" for t in tags[:6]]
        hashtag_line = " ".join(h if str(h).startswith("#") else f"#{h}" for h in hashtags)

        yt_desc = (meta.get("youtube_description") or meta.get("description") or f"{yt_title}\n\n{hashtag_line}").strip()
        if hashtag_line and "#" not in yt_desc:
            yt_desc = f"{yt_desc}\n\n{hashtag_line}"

        ig_cap = (meta.get("instagram_caption") or f"{yt_title}\n\n{yt_desc}").strip()[:2200]

        episodes.append({
            "episode_id": str(meta.get("episode_id") or stem),
            "episode_number": len(episodes) + 1,
            "file_name": fname,
            "drive_file_id": fid,
            "thumbnail_drive_id": str(meta.get("thumbnail_drive_id") or (thumb_file["id"] if thumb_file else "")),
            "youtube_title": yt_title,
            "youtube_description": yt_desc,
            "youtube_tags": tags,
            "instagram_caption": ig_cap,
            "youtube_category_id": str(meta.get("youtube_category_id") or ch_cfg.get("default_category_id", "24")),
            "youtube_privacy": str(meta.get("youtube_privacy") or "public"),
            "made_for_kids": bool(meta.get("made_for_kids", ch_cfg.get("made_for_kids", False))),
            "instagram_share_to_feed": True,
            "thumb_offset_ms": int(meta.get("thumb_offset_ms", 2000)),
            "youtube_posted": False,
            "youtube_video_id": "",
            "youtube_url": "",
            "instagram_posted": not ch_cfg.get("supports_instagram", True),
            "instagram_media_id": "",
            "instagram_url": "",
            "posted_at": "",
        })
        known_drive_ids.add(fid)
        added = True
        print(f"  [Auto-Discover] Queued new MP4 from Drive: {fname} ({fid}) -> {yt_title}")

    return added


def download_from_drive(creds: Any, file_id: str, dest_path: Path) -> int:
    _, _, build, _, _, MediaIoBaseDownload = _google_libs()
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
    if size < 50_000:
        raise RuntimeError(f"Downloaded file is unexpectedly small ({size} bytes)")
    print(f"  [Drive] Downloaded {dest_path.name} ({size / (1024 * 1024):.2f} MB)")
    return size


def upload_to_youtube(creds: Any,
                       ep: dict[str, Any], ch_cfg: dict[str, Any], mp4_path: Path, thumb_path: Path | None = None) -> tuple[str, str]:
    _, _, build, HttpError, MediaFileUpload, _ = _google_libs()
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    lang = ch_cfg.get("language", "hi")
    tags = trim_tags_to_youtube_limit(ep.get("youtube_tags", ch_cfg.get("default_tags", [])))
    body = {
        "snippet": {
            "title": ep["youtube_title"].strip()[:100],
            "description": ep["youtube_description"].strip(),
            "tags": tags,
            "categoryId": str(ep.get("youtube_category_id", ch_cfg.get("default_category_id", "27"))),
            "defaultLanguage": lang,
            "defaultAudioLanguage": lang,
        },
        "status": {
            "privacyStatus": ep.get("youtube_privacy", "public"),
            "selfDeclaredMadeForKids": bool(ep.get("made_for_kids", ch_cfg.get("made_for_kids", False))),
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
                time.sleep(2 ** attempt)
            else:
                raise

    video_id = response["id"]
    is_short = ch_cfg.get("format", "shorts_9x16") == "shorts_9x16"
    yt_url = f"https://www.youtube.com/shorts/{video_id}" if is_short else f"https://www.youtube.com/watch?v={video_id}"
    print(f"  [YouTube] Published -> {yt_url}")

    if thumb_path and thumb_path.exists() and not is_short:
        try:
            youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(thumb_path))).execute()
            print("  [YouTube] Custom HD thumbnail uploaded!")
        except Exception as exc:
            print(f"  [YouTube] Thumbnail upload skipped: {exc}")

    return video_id, yt_url


def _stage_github_release_asset(mp4_path: Path) -> tuple[str, tuple[str, str, int] | None]:
    tpl = os.environ.get("PUBLIC_VIDEO_URL_TEMPLATE", "").strip()
    if tpl:
        url = tpl.format(file_name=mp4_path.name, drive_file_id=os.environ.get("CURRENT_DRIVE_FILE_ID", ""))
        return url, None

    gh_token = os.environ.get("GITHUB_TOKEN", "").strip()
    gh_repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not gh_token or not gh_repo:
        raise RuntimeError("Instagram staging requires GITHUB_TOKEN + GITHUB_REPOSITORY (automatic on GitHub Actions).")

    headers = {
        "Authorization": f"Bearer {gh_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    tag = "ig-temp-staging"
    rel_resp = requests.get(f"https://api.github.com/repos/{gh_repo}/releases/tags/{tag}", headers=headers, timeout=30)
    if rel_resp.status_code == 404:
        rel_resp = requests.post(
            f"https://api.github.com/repos/{gh_repo}/releases",
            headers=headers,
            json={"tag_name": tag, "name": "Temporary Instagram Reels Staging", "prerelease": True},
            timeout=30,
        )
    rel_resp.raise_for_status()
    release = rel_resp.json()
    upload_url = release["upload_url"].split("{")[0]

    for asset in release.get("assets", []):
        if asset["name"] == mp4_path.name:
            requests.delete(f"https://api.github.com/repos/{gh_repo}/releases/assets/{asset['id']}", headers=headers, timeout=30)

    with open(mp4_path, "rb") as fh:
        up = requests.post(
            upload_url,
            headers={**headers, "Content-Type": "video/mp4"},
            params={"name": mp4_path.name},
            data=fh,
            timeout=300,
        )
    up.raise_for_status()
    asset_data = up.json()
    return asset_data["browser_download_url"], (gh_repo, gh_token, asset_data["id"])


def _cleanup_github_release_asset(handle: tuple[str, str, int] | None) -> None:
    if not handle:
        return
    gh_repo, gh_token, asset_id = handle
    try:
        requests.delete(
            f"https://api.github.com/repos/{gh_repo}/releases/assets/{asset_id}",
            headers={"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json"},
            timeout=30,
        )
    except Exception:
        pass


def _raise_with_body(resp: requests.Response, step_name: str) -> None:
    if not resp.ok:
        raise RuntimeError(f"[Instagram {step_name}] HTTP {resp.status_code}: {resp.text}")


def verify_instagram_token(ig_user_id: str, ig_token: str) -> str:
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
    print(f"  [Instagram Pre-Flight] Token VALID for @{info.get('username', 'account')} (mode={auth_mode})")
    return auth_mode


def upload_to_instagram(ep: dict[str, Any], mp4_path: Path, ig_user_id: str = "", ig_token: str = "") -> tuple[str, str]:
    ig_user_id = (ig_user_id or os.environ.get("IG_USER_ID", "")).strip()
    ig_token = (ig_token or os.environ.get("IG_ACCESS_TOKEN", "")).strip()
    auth_mode = verify_instagram_token(ig_user_id, ig_token)
    host = "https://graph.facebook.com" if auth_mode == "facebook" else "https://graph.instagram.com"

    caption = ep["instagram_caption"].strip()
    # Keep hashtag count <= 28 so Instagram API never rejects for >30 hashtags
    if caption.count("#") > 28:
        parts = caption.split("#")
        caption = parts[0] + "#".join([""] + parts[1:29])

    cleanup_handle = None
    has_public_staging = bool(
        os.environ.get("PUBLIC_VIDEO_URL_TEMPLATE", "").strip()
        or (os.environ.get("GITHUB_TOKEN", "").strip() and os.environ.get("GITHUB_REPOSITORY", "").strip())
    )
    try:
        if has_public_staging or auth_mode != "facebook":
            os.environ["CURRENT_DRIVE_FILE_ID"] = ep["drive_file_id"]
            video_url, cleanup_handle = _stage_github_release_asset(mp4_path)
            init_resp = requests.post(
                f"{host}/{GRAPH_VERSION}/{ig_user_id}/media",
                data={
                    "media_type": "REELS",
                    "video_url": video_url,
                    "caption": caption[:2200],
                    "share_to_feed": "true" if ep.get("instagram_share_to_feed", True) else "false",
                    "thumb_offset": str(ep.get("thumb_offset_ms", 2000)),
                    "access_token": ig_token,
                },
                timeout=60,
            )
            _raise_with_body(init_resp, "init_container_url")
            container_id = init_resp.json()["id"]
        else:
            init_resp = requests.post(
                f"{host}/{GRAPH_VERSION}/{ig_user_id}/media",
                data={
                    "media_type": "REELS",
                    "upload_type": "resumable",
                    "caption": caption[:2200],
                    "share_to_feed": "true" if ep.get("instagram_share_to_feed", True) else "false",
                    "thumb_offset": str(ep.get("thumb_offset_ms", 2000)),
                    "access_token": ig_token,
                },
                timeout=60,
            )
            _raise_with_body(init_resp, "init_container")
            container_id = init_resp.json()["id"]
            raw_bytes = mp4_path.read_bytes()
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
            print(f"  [Instagram] Poll {poll}/24 -> {code}")
            if code == "FINISHED":
                break
            if code in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram container failed: {st_data}")
        else:
            raise TimeoutError(f"Instagram container {container_id} timed out")

        pub_resp = requests.post(
            f"{host}/{GRAPH_VERSION}/{ig_user_id}/media_publish",
            data={"creation_id": container_id, "access_token": ig_token},
            timeout=60,
        )
        _raise_with_body(pub_resp, "media_publish")
        media_id = pub_resp.json()["id"]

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


def try_move_to_archive(drive_creds: Any, file_id: str, ready_id: str, archive_id: str) -> None:
    if not (ready_id and archive_id):
        return
    try:
        _, _, build, *_ = _google_libs()
        drive = build("drive", "v3", credentials=drive_creds, cache_discovery=False)
        drive.files().update(
            fileId=file_id,
            addParents=archive_id,
            removeParents=ready_id,
            supportsAllDrives=True,
        ).execute()
        print("  [Drive] Moved published MP4 to 2_Published_Archive.")
    except Exception as exc:
        print(f"  [Drive] Note: kept MP4 in folder (token is drive.readonly or non-movable): {exc}")


def run_for_channel(ch_key: str, ch_cfg: dict[str, Any], platforms: str, episode_override: str, dry_run: bool, use_main_fallback: bool) -> None:
    print("\n" + "=" * 76)
    print(f"CHANNEL : {ch_cfg['name']} ({ch_key})")
    print("=" * 76)

    q_path = ROOT / ch_cfg["queue_file"]
    csv_path = ROOT / ch_cfg["csv_file"]
    episodes = load_json_queue(q_path)

    primary_drive_creds = None if dry_run else get_oauth_credentials("GOOGLE_REFRESH_TOKEN")
    ch_yt_env = ch_cfg["youtube_refresh_token_env"]
    ch_creds = None if dry_run else get_oauth_credentials(ch_yt_env)

    if not ch_creds and use_main_fallback and primary_drive_creds:
        print(f"  [Fallback] {ch_yt_env} not set -> using primary GOOGLE_REFRESH_TOKEN as requested!")
        ch_creds = primary_drive_creds

    drive_creds = primary_drive_creds or ch_creds

    # 1. Auto-sync Google Sheet + Drive Ready Folder!
    changed = False
    if drive_creds:
        if ch_cfg.get("sheet_id") and sync_from_google_sheet(drive_creds, ch_cfg["sheet_id"], episodes):
            changed = True
        if auto_discover_from_drive(drive_creds, ch_key, ch_cfg, episodes):
            changed = True
        if changed:
            save_json_and_csv(q_path, csv_path, episodes)

    supports_ig = ch_cfg.get("supports_instagram", True) and ch_cfg.get("format") == "shorts_9x16"
    do_yt = platforms in ("both", "youtube")
    do_ig = supports_ig and platforms in ("both", "instagram")

    target = None
    for ep in episodes:
        if episode_override and ep["episode_id"].lower() != episode_override.lower():
            continue
        needs_yt = do_yt and not ep.get("youtube_posted", False)
        needs_ig = do_ig and not ep.get("instagram_posted", False)
        if needs_yt or needs_ig:
            target = ep
            break

    if not target:
        print(f"  [Done] All discovered/queued videos in {ch_cfg['queue_file']} are already published!")
        return

    print(f"  Next Video : {target['episode_id']} ({target['file_name']})")
    print(f"  Drive ID   : {target['drive_file_id']}")
    print(f"  Title      : {target['youtube_title']}")

    if dry_run:
        print("  [DRY RUN] Ready to publish cleanly.")
        return

    ig_uid = os.environ.get(ch_cfg.get("ig_user_id_env", ""), "").strip()
    ig_tok = os.environ.get(ch_cfg.get("ig_access_token_env", ""), "").strip()
    if not (ig_uid and ig_tok) and use_main_fallback:
        ig_uid = os.environ.get("IG_USER_ID", "").strip()
        ig_tok = os.environ.get("IG_ACCESS_TOKEN", "").strip()

    if do_yt and not ch_creds:
        print(
            f"  [ACTION NEEDED] Video '{target['file_name']}' was discovered in Google Drive and queued!\n"
            f"  To upload to Channel '{ch_key}', either:\n"
            f"    Option A: Add secret `{ch_yt_env}` in GitHub -> Settings -> Secrets -> Actions, OR\n"
            f"    Option B: Run workflow with `use_main_account_fallback = true` to publish on your main YouTube/IG!"
        )
        do_yt = False

    if do_ig and not (ig_uid and ig_tok):
        print(f"  [Skip Instagram] Secret {ch_cfg.get('ig_user_id_env')} / {ch_cfg.get('ig_access_token_env')} not set.")
        do_ig = False

    if not (do_yt or do_ig) or not drive_creds:
        return

    with tempfile.TemporaryDirectory(prefix=f"{ch_key}_") as tmp_dir:
        mp4_path = Path(tmp_dir) / target["file_name"]
        download_from_drive(drive_creds, target["drive_file_id"], mp4_path)

        thumb_path = None
        if target.get("thumbnail_drive_id"):
            thumb_path = Path(tmp_dir) / "thumb.jpg"
            try:
                download_from_drive(drive_creds, target["thumbnail_drive_id"], thumb_path)
            except Exception as exc:
                print(f"  [Drive] Thumbnail download skipped: {exc}")
                thumb_path = None

        if do_yt and not target.get("youtube_posted", False):
            vid_id, yt_url = upload_to_youtube(ch_creds, target, ch_cfg, mp4_path, thumb_path)
            target["youtube_posted"] = True
            target["youtube_video_id"] = vid_id
            target["youtube_url"] = yt_url
            target["posted_at"] = datetime.now(timezone.utc).isoformat()
            save_json_and_csv(q_path, csv_path, episodes)

        if do_ig and not target.get("instagram_posted", False):
            media_id, ig_url = upload_to_instagram(target, mp4_path, ig_uid, ig_tok)
            target["instagram_posted"] = True
            target["instagram_media_id"] = media_id
            target["instagram_url"] = ig_url
            target["posted_at"] = datetime.now(timezone.utc).isoformat()
            save_json_and_csv(q_path, csv_path, episodes)

        all_done = target.get("youtube_posted", False) and (not supports_ig or target.get("instagram_posted", False))
        if all_done and ch_cfg.get("drive_archive_folder_id"):
            try_move_to_archive(
                drive_creds,
                target["drive_file_id"],
                ch_cfg.get("drive_ready_folder_id", ""),
                ch_cfg.get("drive_archive_folder_id", ""),
            )

    print(f"  SUCCESS: Published {target['episode_id']}!")


def main() -> None:
    cfg_file = ROOT / "channels" / "channels_config.json"
    channels = dict(DEFAULT_CHANNELS)
    if cfg_file.exists():
        try:
            loaded = json.loads(cfg_file.read_text(encoding="utf-8")).get("channels", {})
            for k, v in loaded.items():
                channels[k] = {**channels.get(k, {}), **v, "auto_discover_drive_mp4": True}
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="Zero-Touch Multi-Channel Auto-Publisher v3.0")
    parser.add_argument("--channel", choices=["all", *channels.keys()], default="ch1_osho")
    parser.add_argument("--episode", default="", help="Optional episode_id override")
    parser.add_argument("--platforms", choices=["both", "youtube", "instagram"], default="both")
    parser.add_argument("--use-main-fallback", action="store_true", help="Fallback to GOOGLE_REFRESH_TOKEN / IG_ACCESS_TOKEN if channel secret is missing")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    fallback = args.use_main_fallback or os.environ.get("USE_MAIN_ACCOUNT_FALLBACK", "").strip().lower() == "true"
    keys = list(channels.keys()) if args.channel == "all" else [args.channel]
    for k in keys:
        run_for_channel(k, channels[k], args.platforms, args.episode, args.dry_run, fallback)


if __name__ == "__main__":
    main()
