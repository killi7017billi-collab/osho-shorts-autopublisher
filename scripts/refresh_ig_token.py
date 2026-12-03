#!/usr/bin/env python3
"""
Refreshes a 60-day Long-Lived Instagram / Facebook Graph API token before it expires.
If GH_PAT_FOR_SECRETS is configured, automatically updates IG_ACCESS_TOKEN in GitHub Secrets via `gh`.
"""
import os
import subprocess
import requests

GRAPH_VERSION = os.environ.get("IG_GRAPH_VERSION", "v22.0")


def main() -> None:
    auth_mode = os.environ.get("IG_AUTH_MODE", "facebook").strip().lower()
    token = os.environ["IG_ACCESS_TOKEN"].strip()

    if auth_mode == "instagram":
        resp = requests.get(
            "https://graph.instagram.com/refresh_access_token",
            params={"grant_type": "ig_refresh_token", "access_token": token},
            timeout=30,
        )
    else:
        resp = requests.get(
            f"https://graph.facebook.com/{GRAPH_VERSION}/oauth/access_token",
            params={
                "grant_type": "fb_exchange_token",
                "client_id": os.environ["META_APP_ID"].strip(),
                "client_secret": os.environ["META_APP_SECRET"].strip(),
                "fb_exchange_token": token,
            },
            timeout=30,
        )

    resp.raise_for_status()
    new_token = resp.json()["access_token"]
    expires_in = resp.json().get("expires_in", "unknown")
    print(f"Successfully refreshed token (expires_in={expires_in}s).")

    gh_pat = os.environ.get("GH_PAT_FOR_SECRETS", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if gh_pat and repo:
        env = {**os.environ, "GH_TOKEN": gh_pat}
        subprocess.run(
            ["gh", "secret", "set", "IG_ACCESS_TOKEN", "--repo", repo, "--body", new_token],
            check=True,
            env=env,
        )
        print(f"Updated GitHub Actions secret IG_ACCESS_TOKEN in {repo}!")
    else:
        print("Tip: Add GH_PAT_FOR_SECRETS (repo secrets write permission) to auto-save the refreshed token.")


if __name__ == "__main__":
    main()
