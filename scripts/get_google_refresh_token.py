#!/usr/bin/env python3
"""
One-time local helper to generate your GOOGLE_REFRESH_TOKEN with access to:
  1) Google Drive (readonly — to fetch your rendered MP4 episodes)
  2) YouTube Data API v3 (upload — to publish YouTube Shorts)

Usage on your laptop:
  pip install -r requirements.txt
  python scripts/get_google_refresh_token.py --client-secrets client_secret.json
"""
import argparse
import json
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/youtube.upload",
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Google OAuth Refresh Token for Drive + YouTube")
    parser.add_argument("--client-secrets", required=True, help="Path to OAuth Desktop client_secret.json")
    args = parser.parse_args()

    flow = InstalledAppFlow.from_client_secrets_file(args.client_secrets, SCOPES)
    creds = flow.run_local_server(port=8080, access_type="offline", prompt="consent")

    with open(args.client_secrets, "r", encoding="utf-8") as f:
        raw = json.load(f)
    cfg = raw.get("installed") or raw.get("web") or {}

    print("\n" + "=" * 72)
    print("PASTE THESE 3 SECRETS INTO GITHUB -> Settings -> Secrets -> Actions:")
    print("=" * 72)
    print(f"GOOGLE_CLIENT_ID     = {cfg.get('client_id', '')}")
    print(f"GOOGLE_CLIENT_SECRET = {cfg.get('client_secret', '')}")
    print(f"GOOGLE_REFRESH_TOKEN = {creds.refresh_token}")
    print("=" * 72 + "\n")


if __name__ == "__main__":
    main()
