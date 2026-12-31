#!/usr/bin/env python3
"""
Safe Instagram / Facebook Graph API Token Verifier & 60-Day Refresher (v3.0 Fix).
Fixes exit-code-1 failure when using Never-Expiring Facebook Page Access Tokens
or Instagram Login (`IGAA...`) tokens without `META_APP_ID` / `META_APP_SECRET`.
"""
import os
import subprocess
import requests

GRAPH_VERSION = os.environ.get("IG_GRAPH_VERSION", "v22.0")


def refresh_one(secret_name: str, token: str, ig_user_id: str) -> None:
    if not token:
        return
    auth_mode = os.environ.get("IG_AUTH_MODE", "facebook").strip().lower()
    if token.startswith(("IGAA", "IGQV")):
        auth_mode = "instagram"

    if auth_mode == "instagram":
        resp = requests.get(
            "https://graph.instagram.com/refresh_access_token",
            params={"grant_type": "ig_refresh_token", "access_token": token},
            timeout=30,
        )
        resp.raise_for_status()
        new_token = resp.json()["access_token"]
        expires_in = resp.json().get("expires_in", "unknown")
        print(f"[{secret_name}] Refreshed Instagram Login token (expires_in={expires_in}s).")
    else:
        app_id = os.environ.get("META_APP_ID", "").strip()
        app_secret = os.environ.get("META_APP_SECRET", "").strip()
        if not (app_id and app_secret):
            # Never-Expiring Facebook Page Access Tokens do NOT need fb_exchange_token refresh!
            if ig_user_id:
                chk = requests.get(
                    f"https://graph.facebook.com/{GRAPH_VERSION}/{ig_user_id}",
                    params={"fields": "id,username", "access_token": token},
                    timeout=20,
                )
                chk.raise_for_status()
                info = chk.json()
                print(f"[{secret_name}] Verified active Page/Graph token for @{info.get('username', info.get('id'))} (META_APP_ID not needed for Page tokens).")
            else:
                print(f"[{secret_name}] META_APP_ID/META_APP_SECRET not set; skipping exchange.")
            return

        resp = requests.get(
            f"https://graph.facebook.com/{GRAPH_VERSION}/oauth/access_token",
            params={
                "grant_type": "fb_exchange_token",
                "client_id": app_id,
                "client_secret": app_secret,
                "fb_exchange_token": token,
            },
            timeout=30,
        )
        resp.raise_for_status()
        new_token = resp.json()["access_token"]
        print(f"[{secret_name}] Exchanged Facebook long-lived token.")

    gh_pat = os.environ.get("GH_PAT_FOR_SECRETS", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if gh_pat and repo:
        env = {**os.environ, "GH_TOKEN": gh_pat}
        subprocess.run(["gh", "secret", "set", secret_name, "--repo", repo, "--body", new_token], check=True, env=env)
        print(f"[{secret_name}] Saved updated secret in {repo}!")


def main() -> None:
    refresh_one("IG_ACCESS_TOKEN", os.environ.get("IG_ACCESS_TOKEN", "").strip(), os.environ.get("IG_USER_ID", "").strip())
    refresh_one("IG_ACCESS_TOKEN_CH2", os.environ.get("IG_ACCESS_TOKEN_CH2", "").strip(), os.environ.get("IG_USER_ID_CH2", "").strip())


if __name__ == "__main__":
    main()
