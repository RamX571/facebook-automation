# Facebook Automation (`RamX571/facebook-automation`)

**100% Free** automated pipeline: **Google Drive Export Folder → GitHub Actions (free cron) → Meta Graph API `v27.0` → 5 Facebook Pages** (`BlinkShift`, `FlipSide Frames`, `PauseLock USA`, `Elena`, `Que Doc`).

> **Cloud Chat Quick Start:** Connect this repo in Antigravity Cloud Chat with Google Drive enabled and type **`start`** — the agent reads [`AGENTS.md`](AGENTS.md), inspects the full repo and your Google Drive instructions thoroughly, and completes the remaining setup professionally. All 18 Meta secrets (`META_APP_*`, `FB_PAGE_1..5_*`) are already stored as encrypted GitHub Actions Secrets.

यह सिस्टम आपके **Antigravity AI quota** को बचाता है क्योंकि सारा शेड्यूलिंग काम हर 6 घंटे (या आपकी पसंद के समय) पर **GitHub Actions** अपने आप चलाता है।

---

## Architecture

```text
Google Drive (Export Folder)
   ├── video_01.mp4
   ├── video_01.json        (or schedule.csv / Google Sheet named "schedule")
   └── video_01.jpg         (optional thumbnail, ≤10 MB)
            │
            ▼  (GitHub Actions Free Cron: every 6h)
scripts/scheduler.py
   ├── Checks duplicate ledger (state/scheduled_log.json)
   ├── Validates Meta schedule window (Reels: 10m–29d, Videos: 10m–180d)
   ├── Uploads & schedules via Meta Graph API v27.0
   │      ├── Page 1 (FB_PAGE_1_ID / FB_PAGE_1_TOKEN)
   │      ├── Page 2 (FB_PAGE_2_ID / FB_PAGE_2_TOKEN)
   │      └── Page 3 (FB_PAGE_3_ID / FB_PAGE_3_TOKEN)
   ├── Moves completed files to Drive Done Folder (optional)
   └── Commits updated state/scheduled_log.json back to repo
```

---

## Quick Setup (1-Time Only)

### Step 1: Meta App & 3 Page Tokens (Local Chat + Browser MCP)
1. Is repository ko apni **local chat (Browser MCP enabled)** me connect/clone karein.
2. [`LOCAL_AGENT_PROMPT.md`](LOCAL_AGENT_PROMPT.md) me diya hua prompt local chat me run karein.
3. Wo aapke 3 Facebook Pages ke liye:
   - `config/meta_fb_automation_config.md` aur `config/pages.json` update karega (**zero secrets**).
   - `meta_fb_secrets.env` locally save karega (gitignored, safe!).

### Step 2: Google Drive Service Account (Free, Never Expires)
1. [Google Cloud Console](https://console.cloud.google.com/) me ek free project banayein → **Google Drive API** enable karein.
2. **IAM & Admin → Service Accounts → Create Service Account** → JSON key download karein.
3. Google Drive me apne **`Export`** folder aur optional **`Done`** folder ko us Service Account email (`...@...iam.gserviceaccount.com`) ke saath **Editor** permission dekar share karein.
4. Dono folder ke URL se Folder ID copy karein (URL me `/folders/<FOLDER_ID>` wala hissa).

### Step 3: Add GitHub Actions Secrets
Go to: **Repository → Settings → Secrets and variables → Actions → New repository secret**

| Secret Name | Value | Required? |
| :--- | :--- | :---: |
| `GDRIVE_SERVICE_ACCOUNT_JSON` | Poora Service Account JSON text | Yes |
| `GDRIVE_EXPORT_FOLDER_ID` | Drive Export folder ID | Yes |
| `GDRIVE_DONE_FOLDER_ID` | Drive Done/Scheduled folder ID | Optional |
| `FB_PAGE_1_ID` / `FB_PAGE_1_TOKEN` | Page 1 ID & never-expiring token | Yes |
| `FB_PAGE_2_ID` / `FB_PAGE_2_TOKEN` | Page 2 ID & never-expiring token | Optional |
| `FB_PAGE_3_ID` / `FB_PAGE_3_TOKEN` | Page 3 ID & never-expiring token | Optional |
| `FB_PAGE_1_NAME` .. `FB_PAGE_3_NAME` | Exact Page names for matching by name | Optional |
| `META_APP_ID` / `META_APP_SECRET` | `/debug_token` expiry health check ke liye | Optional |

> **Security:** Kabhi bhi tokens ya Service Account JSON ko code, `.md` file, ya chat me paste mat karein.

### Step 4: Safe Test Run
1. **Actions → Schedule Facebook Videos → Run workflow**
2. Pehle `check_tokens = true` chala kar teeno Pages ka read-only check karein.
3. Phir `dry_run = true` chala kar Drive Export folder ke videos/metadata validate karein.
4. Sab `[OK]` dikhne par `dry_run = false` chala dein — uske baad **cron schedule** khud chalta rahega!

---

## Supported Metadata Formats (Drive Export Folder)

### Option A: Per-video Sidecar JSON (`examples/sample_video.json`)
`my_reel.mp4` ke saath `my_reel.json` aur optional `my_reel.jpg` (≤10 MB) rakhein:

```json
{
  "pages": ["page1", "page2"],
  "type": "auto",
  "title": "Demo Video Title",
  "description": "Caption with emojis and #hashtags",
  "scheduled_time": "2026-12-25T18:30:00+05:30",
  "thumbnail_file": "my_reel.jpg",
  "per_page_overrides": {
    "page2": {
      "scheduled_time": "2026-12-25T19:00:00+05:30",
      "description": "Different caption for Page 2 #reels"
    }
  }
}
```
- `page` / `pages` me `"page1"`, `"page2"`, `"page3"`, `"all"`, exact Page Name, ya Page ID sab chalega.
- `type`: `"reel"`, `"video"`, ya `"auto"` (`ffprobe` se auto-detect; na ho to default `"video"`).

### Option B: Batch CSV or Google Sheet (`examples/schedule.csv`)
Export folder me `schedule.csv` (ya `metadata.csv`) ya usi naam ki **Google Sheet (`schedule` / `metadata`)** rakhein:

```csv
video_file,page,type,title,description,scheduled_time,thumbnail_file
reel_01.mp4,page1,reel,Morning Tip,"Short caption #tips #reels",2026-12-25 10:00,reel_01.jpg
long_01.mp4,"page1,page2,page3",video,Full Tutorial,"Complete guide #tutorial",2026-12-26T18:30:00+05:30,long_01.png
```

---

## Local Development & Tests

```bash
pip install -r scripts/requirements.txt
python -m unittest discover -s tests -v
```

## Notes on Meta Graph API Limits (`v27.0`)
- **Long / Normal Videos (`/{page_id}/videos`):** Schedule 10 min – 180 days ahead; inline custom thumbnail (`thumb`) or `/{video_id}/thumbnails` (≤10 MB). Files >20 MB use chunked resumable upload automatically.
- **Reels (`/{page_id}/video_reels`):** 3-step upload (`graph.facebook.com` + `rupload.facebook.com`), schedule 10 min – 29 days ahead, max **30 API Reels / 24h / Page**. Custom thumbnail upload is best-effort (logs warning if Meta rejects custom cover on a Reel).
- **Future dates beyond limit:** Agar koi video 40 din aage ka scheduled hai (Reel ke liye), to script use cleanly `[defer]` karke chhod deta hai — jab wo 29 din ke window me aayega, agla cron run khud schedule kar dega!
- **Duplicate protection:** `state/scheduled_log.json` har `(drive_file_id, page_slot)` ko track karta hai.
- **Scheduled Posts:** Meta Business Suite (`business.facebook.com`) ke **Planner** me saari scheduled videos dikhengi.
