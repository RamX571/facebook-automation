# Meta Facebook Automation Config (NON-SECRET TEMPLATE)

> **Security Rule:** NEVER put `META_APP_SECRET`, `FB_PAGE_*_TOKEN`, or Google Service Account private keys in this file!
> Store all secrets exclusively in **GitHub Repository → Settings → Secrets and variables → Actions** (or local gitignored `meta_fb_secrets.env`).

## 1. Meta Developer App Summary
- **App Name:** `<FILL_BY_LOCAL_AGENT>`
- **App ID:** `<FILL_BY_LOCAL_AGENT>`
- **App Mode:** `Development` (App Review not required for your own 3 Pages)
- **Use Case:** `Manage everything on your Page`
- **Graph API Version:** `v27.0`
- **Setup Date:** `<YYYY-MM-DD>`

## 2. Connected 3 Facebook Pages

| Slot | Page Name | Page ID | Tasks | Token Valid? | Never Expires? (`expires_at=0`) | Granted Scopes | Read-Only Test | GitHub Secret Names |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `page1` | `<PAGE_1_NAME>` | `<PAGE_1_ID>` | `<TASKS>` | `<YES/NO>` | `<YES/NO>` | `<SCOPES>` | `<PASS/FAIL>` | `FB_PAGE_1_ID`, `FB_PAGE_1_TOKEN` |
| `page2` | `<PAGE_2_NAME>` | `<PAGE_2_ID>` | `<TASKS>` | `<YES/NO>` | `<YES/NO>` | `<SCOPES>` | `<PASS/FAIL>` | `FB_PAGE_2_ID`, `FB_PAGE_2_TOKEN` |
| `page3` | `<PAGE_3_NAME>` | `<PAGE_3_ID>` | `<TASKS>` | `<YES/NO>` | `<YES/NO>` | `<SCOPES>` | `<PASS/FAIL>` | `FB_PAGE_3_ID`, `FB_PAGE_3_TOKEN` |

## 3. Google Drive Folders
- **Export Folder ID:** `<GDRIVE_EXPORT_FOLDER_ID>` *(store as GitHub Secret)*
- **Done / Scheduled Folder ID:** `<GDRIVE_DONE_FOLDER_ID>` *(optional, store as GitHub Secret)*
- **Timezone:** `Asia/Kolkata` (`UTC+05:30`)
- **Metadata Format:** Sidecar `<video_name>.json` OR `schedule.csv` OR Google Sheet named `schedule`

## 4. Official Meta Graph API Endpoints Used (`v27.0`)
- **Page Videos:** `POST https://graph.facebook.com/v27.0/{page_id}/videos` (schedule window: 10 min – 180 days, `published=false` + `scheduled_publish_time`)
- **Page Reels (3-step):**
  1. `POST https://graph.facebook.com/v27.0/{page_id}/video_reels` (`upload_phase=start`)
  2. `POST https://rupload.facebook.com/video-upload/v27.0/{video_id}`
  3. `POST https://graph.facebook.com/v27.0/{page_id}/video_reels` (`upload_phase=finish`, `video_state=SCHEDULED`, window: 10 min – 29 days, max 30 API Reels / 24h / Page)
- **Custom Thumbnail:** `POST https://graph.facebook.com/v27.0/{video_id}/thumbnails` (`is_preferred=true`, `source=@thumb.jpg`, max 10 MB)
- **Read Scheduled Queue:** `GET https://graph.facebook.com/v27.0/{page_id}/scheduled_posts`
- **Note:** Deprecated `graph-video.facebook.com` is NOT used.
