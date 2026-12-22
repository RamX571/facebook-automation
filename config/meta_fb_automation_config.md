# Meta Facebook Pages Graph API Automation Config (`v27.0`)

> **Safe to share — ZERO secrets stored here.** All Meta secrets & tokens are encrypted inside **GitHub Actions Secrets** on `RamX571/facebook-automation` (private) and backed up locally in gitignored `meta_fb_secrets.env` (`chmod 600`).

---

## 1. App Summary

| Field | Value |
| --- | --- |
| **App Name** | `DrivePageAutoScheduler` *(renamed from `DriveFBAutoScheduler` because Meta disallows `"FB"` in app names)* |
| **App ID** | `1509015648093779` |
| **App Mode / Status** | `Development` (`Unpublished` — no App Review required for your own Pages) |
| **Use Case** | `Manage everything on your Page` |
| **Graph API Version** | `v27.0` |
| **Business Portfolio (Observed via API)** | `Que Doc` (`1694802562239012`) |
| **Setup Date** | `2026-12-22` (`Asia/Kolkata`, IST) |
| **Video Types Supported** | Both **Reels** and **Long / Normal Videos** |

### Granted Permissions (All `Ready for testing` & Active)
`pages_show_list`, `pages_manage_posts`, `pages_read_engagement`, `pages_read_user_content`, `pages_manage_engagement`, `business_management`, `public_profile`.

---

## 2. Connected Facebook Pages (All 5 Verified Pages)

All 5 Pages passed `debug_token` and both read-only smoke tests (`GET /{page_id}?fields=id,name` and `GET /{page_id}/scheduled_posts?limit=1` → HTTP `200`).

| Slot | Exact Page Name | Page ID | Tasks (Key) | `is_valid` | `expires_at` | `data_access_expires_at` | Read-Only Test | GitHub Secret Names |
| :--- | :--- | :--- | :--- | :---: | :---: | :--- | :---: | :--- |
| `page1` | `BlinkShift` | `1559876567189510` | `CREATE_CONTENT`, `MANAGE` +5 | `true` | `0` (Never) | `2027-03-22 07:11 IST` | `PASS` | `FB_PAGE_1_{NAME,ID,TOKEN}` |
| `page2` | `FlipSide Frames` | `1401617123045294` | `CREATE_CONTENT`, `MANAGE` +5 | `true` | `0` (Never) | `2027-03-22 07:11 IST` | `PASS` | `FB_PAGE_2_{NAME,ID,TOKEN}` |
| `page3` | `PauseLock USA` | `1434761316397045` | `CREATE_CONTENT`, `MANAGE` +5 | `true` | `0` (Never) | `2027-03-22 07:11 IST` | `PASS` | `FB_PAGE_3_{NAME,ID,TOKEN}` |
| `page4` | `Elena` | `1498068426721790` | `CREATE_CONTENT`, `MANAGE` +5 | `true` | `0` (Never) | `2027-03-22 07:11 IST` | `PASS` | `FB_PAGE_4_{NAME,ID,TOKEN}` |
| `page5` | `"Que Doc "` *(trailing space)* | `1496423673554416` | `CREATE_CONTENT`, `MANAGE` +6 | `true` | `0` (Never) | `2027-03-22 07:11 IST` | `PASS` | `FB_PAGE_5_{NAME,ID,TOKEN}` |

### Future / Newly Created Pages
Because **"Opt in to all current and future Pages"** (and Businesses) was selected during OAuth, newly created Pages (or admin-shared Pages) are automatically authorized for `DrivePageAutoScheduler`. To add a 6th Page (`page6`), fetch its never-expiring token via `GET https://graph.facebook.com/v27.0/me/accounts?fields=id,name,tasks,access_token&limit=100`, store `FB_PAGE_6_{NAME,ID,TOKEN}` as GitHub Actions Secrets, add the slot to `config/pages.json`, and wire those env vars into `.github/workflows/schedule_videos.yml`.

---

## 3. GitHub Actions Secrets Inventory (Names Only)

- **Meta (Already Set):** `META_APP_ID`, `META_APP_SECRET`, `META_BUSINESS_ID`, `FB_PAGE_1_{NAME,ID,TOKEN}` .. `FB_PAGE_5_{NAME,ID,TOKEN}` (18 encrypted secrets total).
- **Google Drive (Already Set & Verified):** `GDRIVE_SERVICE_ACCOUNT_JSON` (per-Page folder IDs live in `config/pages.json`; `GDRIVE_EXPORT_FOLDER_ID` and `GDRIVE_DONE_FOLDER_ID` are only needed for flat shared-folder mode).

---

## 4. Official Meta Graph API Endpoints Used (`v27.0`)
- **Page Videos:** `POST https://graph.facebook.com/v27.0/{page_id}/videos` (schedule window: 10 min – 180 days, `published=false` + `scheduled_publish_time`, inline `thumb` or `/{video_id}/thumbnails` ≤10 MB; chunked resumable upload >20 MB).
- **Page Reels (3-step):**
  1. `POST https://graph.facebook.com/v27.0/{page_id}/video_reels` (`upload_phase=start`)
  2. `POST https://rupload.facebook.com/video-upload/v27.0/{video_id}` (`Authorization: OAuth <PAGE_TOKEN>`, `offset: 0`, `file_size`)
  3. `POST https://graph.facebook.com/v27.0/{page_id}/video_reels` (`upload_phase=finish`, `video_state=SCHEDULED`, window: 10 min – 29 days, max 30 API Reels / 24h / Page).
- **Custom Thumbnail:** `POST https://graph.facebook.com/v27.0/{video_id}/thumbnails` (`is_preferred=true`, `source=@thumb.jpg`, best-effort on Reels).
- **Read Scheduled Queue:** `GET https://graph.facebook.com/v27.0/{page_id}/scheduled_posts`
- **Deprecated host:** `graph-video.facebook.com` is NOT used.

## 5. Error Handling & Password Resilience
- `190`: Token invalid/revoked (e.g., Facebook password changed) → re-run OAuth Steps 5–6 or switch to a Business Portfolio System User token (`business.facebook.com/settings/system-users`).
- `10` / `200` / `283`: Missing permission/task.
- `100`: Invalid parameter or schedule window out of range.
- `4` / `17` / `32` / `80001`: Rate limit → backoff.
- `368`: Policy block → stop immediately.
