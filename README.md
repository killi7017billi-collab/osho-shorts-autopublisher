# Osho Ashtavakra Mahageeta — 100% Free Auto-Publisher Kit (YouTube Shorts + Instagram Reels)

This kit automatically fetches your rendered `1080×1920` MP4 episodes directly from your **Google Drive Series Folder** (`1kbuMDxJQsV8hD6Ibwdlwf_rjoVsPBwBY`) and publishes them daily at **6:30 PM IST** to **both your YouTube Channel (Shorts) and Instagram Page (Reels)** using free **GitHub Actions** — with **₹0/month** subscription cost.

All **7 completed episodes (`ep01` – `ep07`, including the newly rendered v3.5 `ep04`)** are already pre-loaded in `queue/episodes_queue.json` and `queue/episodes_queue.csv` with their exact Google Drive File IDs, Hindi titles, descriptions, tags, and Instagram captions!

---

## Folder Structure

```text
auto_publisher_kit/
├── .github/workflows/
│   ├── daily_publish.yml       # Runs daily at 6:30 PM IST + 1-click manual trigger
│   └── refresh_ig_token.yml    # Auto-refreshes your 60-day Instagram token twice a month
├── queue/
│   ├── episodes_queue.json     # Pre-filled queue for Ep01–Ep07 (real Drive IDs + metadata)
│   └── episodes_queue.csv      # Spreadsheet-friendly view synced automatically after each post
├── scripts/
│   ├── get_google_refresh_token.py  # One-time helper to get Google Drive + YouTube token
│   ├── publish_next.py              # Main publisher (Drive -> YouTube Shorts + IG Reels)
│   └── refresh_ig_token.py          # Automatic Meta/Instagram long-lived token refresher
└── requirements.txt
```

---

## Step-by-Step One-Time Setup (Takes ~15–20 Minutes Once)

### Step 1: Create Your GitHub Repository
1. Create a new GitHub repository (e.g. `osho-shorts-autopublisher`).
   - *Tip*: Keep it **Private** if you use `IG_AUTH_MODE=facebook` (default, direct binary upload to Meta — no public video link needed!). Only make it Public if you specifically choose `IG_AUTH_MODE=instagram` and want temporary GitHub Release staging.
2. Upload/push all files from this `auto_publisher_kit/` folder to the `main` branch.

---

### Step 2: Get Your Google Drive + YouTube OAuth Secrets (Free)
1. Go to [Google Cloud Console](https://console.cloud.google.com/) → **Create a New Project** (e.g. `Osho Auto Publisher`).
2. Go to **APIs & Services → Library** and enable **both**:
   - **YouTube Data API v3**
   - **Google Drive API**
3. Go to **APIs & Services → OAuth consent screen**:
   - Choose **External**, fill App Name & your email.
   - Under **Test users**, add **your own Gmail/YouTube account email** *(important while in Testing mode — also click "Publish App" if you don't want testing refresh tokens to expire after 7 days!)*.
4. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - Application type: **Desktop app** → Download the JSON file as `client_secret.json` on your computer.
5. On your computer, run once:
   ```bash
   pip install -r requirements.txt
   python scripts/get_google_refresh_token.py --client-secrets client_secret.json
   ```
   A browser tab will open — sign in with the Google account that owns your Google Drive folder + YouTube Channel, approve permissions, and copy the 3 printed values:
   - `GOOGLE_CLIENT_ID`
   - `GOOGLE_CLIENT_SECRET`
   - `GOOGLE_REFRESH_TOKEN`

---

### Step 3: Get Your Instagram Reels API Token (Free)
Make sure your Instagram Page is switched to a **Professional Account (Creator or Business)** and linked to a Facebook Page (recommended so direct binary `rupload.facebook.com` works with zero external file hosting for 70–90 MB videos!):

1. Go to [Meta for Developers](https://developers.facebook.com/apps/) → **Create App** → Select **Other** → **Business**.
2. Add the **Instagram Graph API** product to your app.
3. Open [Graph API Explorer](https://developers.facebook.com/tools/explorer/):
   - Select your App in the top-right dropdown.
   - Add permissions:
     - `instagram_basic`
     - `instagram_content_publish`
     - `pages_show_list`
     - `pages_read_engagement`
   - Click **Generate Access Token** and select your Facebook Page + Instagram Account.
4. Convert that short-lived token into a **60-day Long-Lived User Token**:
   - Click the blue `(i)` icon next to your token in Graph API Explorer → **Open in Access Token Tool** → click **Extend Access Token** at the bottom → copy the long-lived `IG_ACCESS_TOKEN`.
5. Find your **`IG_USER_ID`** (a numeric ID like `1784140...`):
   - In Graph API Explorer, run `GET /me/accounts?fields=name,instagram_business_account` → copy `instagram_business_account.id` as `IG_USER_ID`.

*(Alternative without a Facebook Page: In Meta App Dashboard → **Instagram → API setup with Instagram login**, generate an Instagram User token with `instagram_business_basic` + `instagram_business_content_publish`, copy your numeric Instagram Account ID as `IG_USER_ID`, and set repository variable `IG_AUTH_MODE = instagram`.)*

---

### Step 4: Add Secrets to GitHub Actions
In your GitHub repo, go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret Name | Value |
| :--- | :--- |
| `GOOGLE_CLIENT_ID` | Printed in Step 2 |
| `GOOGLE_CLIENT_SECRET` | Printed in Step 2 |
| `GOOGLE_REFRESH_TOKEN` | Printed in Step 2 |
| `IG_USER_ID` | Your numeric `instagram_business_account.id` from Step 3 |
| `IG_ACCESS_TOKEN` | Your 60-day Long-Lived Token from Step 3 |
| `META_APP_ID` *(optional, for auto-refresh)* | Your Meta App ID |
| `META_APP_SECRET` *(optional, for auto-refresh)* | Your Meta App Secret |
| `GH_PAT_FOR_SECRETS` *(optional, for auto-refresh)* | Fine-grained GitHub PAT with **Secrets: Read & Write** on this repo |

---

### Step 5: Test Safely with 1 Click (`Dry Run`), Then Go Live!
1. Open your GitHub repo → **Actions** tab → **Daily Auto-Publish (YouTube Shorts + Instagram Reels)**.
2. Click **Run workflow**:
   - First test: check **`dry_run = true`** → click **Run workflow**. Verify it prints `Selected Episode: ep01` and passes validation in ~15 seconds.
   - Publish immediately anytime: leave `dry_run = false` (optionally pick `episode = ep04` or `platforms = both`) → click **Run workflow**!
3. Otherwise, do nothing — **every single day at 6:30 PM IST**, GitHub Actions will automatically pick the next unpublished episode (`ep01` → `ep02` → `ep03` → `ep04` → `ep05` → `ep06` → `ep07`), publish it to **both YouTube Shorts and Instagram Reels**, and commit the live URLs into `queue/episodes_queue.json` & `queue/episodes_queue.csv`!

---

## Adding Future Episodes (Episode 08, 09, ...)
Whenever we render a new episode into your Google Drive folder, just append one block to `queue/episodes_queue.json` with `"drive_file_id"`, `"youtube_title"`, `"youtube_description"`, `"youtube_tags"`, `"instagram_caption"`, `"youtube_posted": false`, and `"instagram_posted": false` — the daily scheduler picks it up automatically!
