# AGENTS.md — Low-Quota Cloud Agent Start Protocol

> **Quota Rule (READ FIRST):** Do NOT read `scripts/scheduler.py` (1,124 lines), `README.md`, or `tests/` unless modifying them. Reading this file + `config/pages.json` is enough to start.

## Repo & Secrets Status (`RamX571/facebook-automation`, private)
- **Meta App:** `DrivePageAutoScheduler` (ID `1509015648093779`, Development mode, Graph API `v27.0`, Business ID `1694802562239012` / `Que Doc`).
- **Already stored as GitHub Actions Encrypted Secrets (2026-12-22, all 5 Pages verified `expires_at: 0`, HTTP 200 PASS):**
  - `META_APP_ID`, `META_APP_SECRET`, `META_BUSINESS_ID`
  - `FB_PAGE_1_{NAME,ID,TOKEN}` → `BlinkShift` (`1559876567189510`)
  - `FB_PAGE_2_{NAME,ID,TOKEN}` → `FlipSide Frames` (`1401617123045294`)
  - `FB_PAGE_3_{NAME,ID,TOKEN}` → `PauseLock USA` (`1434761316397045`)
  - `FB_PAGE_4_{NAME,ID,TOKEN}` → `Elena` (`1498068426721790`)
  - `FB_PAGE_5_{NAME,ID,TOKEN}` → `"Que Doc "` (`1496423673554416`, trailing space in Meta)
- **Still needed (1-time Google Drive setup):** `GDRIVE_SERVICE_ACCOUNT_JSON`, `GDRIVE_EXPORT_FOLDER_ID`, optional `GDRIVE_DONE_FOLDER_ID`.
- **Token longevity:** `expires_at: 0` (never expires), `data_access_expires_at: 2027-03-22 07:11 IST`. User opted in to **all current & future Pages** during OAuth; for a 6th Page later, run one `GET /v27.0/me/accounts` call, add `FB_PAGE_6_{NAME,ID,TOKEN}` secrets + slot in `config/pages.json` + env in `.github/workflows/schedule_videos.yml`.

## When the User Types `start` (or `स्टार्ट`)
Execute in order with minimal tool calls:
1. **Check GitHub Secrets (names only):** `gh secret list` — confirm Meta secrets exist; note which `GDRIVE_*` secrets are missing. **NEVER ask the user to paste Facebook tokens in chat.**
2. **Read Google Drive instructions (via `gdrive`):** Search Drive for folder `Facebook` → `Facebook Page` (and its 1st / 2nd / 3rd subfolders / instruction docs). Extract upload rules, Page mapping, video types (Reel vs Video), captions, thumbnails, Done folder, and posting schedule (`Asia/Kolkata`, IST).
3. **Align repo to Drive instructions:**
   - Match the Drive folders/rules to `config/pages.json` (`page1`–`page5`).
   - Only read/edit `scripts/scheduler.py` if Drive uses a different layout (e.g., separate Export folder per Page instead of one shared Export folder).
   - Update `cron:` in `.github/workflows/schedule_videos.yml` to match Drive cadence (keep 1–4 runs/day max so private-repo GitHub Actions usage stays well under 2,000 free min/month).
4. **Finish Google Drive secrets:** If `GDRIVE_SERVICE_ACCOUNT_JSON` / `GDRIVE_EXPORT_FOLDER_ID` are missing, guide the user briefly (Service Account key → share Drive folder(s) as Editor → add secrets in GitHub Settings → Secrets → Actions, or via secure credential card). Never commit secrets to Git.
5. **Verify & Activate (via GitHub Actions `workflow_dispatch`):**
   - Run `check_tokens=true` → confirm all 5 Pages `[PASS]`.
   - Run `dry_run=true` → confirm Drive files/metadata parse cleanly.
   - Only after user confirms (or Drive explicitly authorizes live scheduling), run `dry_run=false`.
6. **Leave it running free:** Scheduled GitHub Actions cron runs autonomously with **0 Antigravity AI quota** and commits `state/scheduled_log.json` to prevent duplicates.

## Hard Safety Rules
- NEVER commit `.env`, Service Account JSON, App Secret, or tokens to Git.
- NEVER print raw secrets/tokens in chat or logs.
- GitHub Actions Secrets are encrypted & unreadable from chat; execute Meta API calls via `.github/workflows/schedule_videos.yml`.
- Error codes: `190` → reconnect token (or switch to Business System User at `business.facebook.com/settings/system-users`); `368` → STOP immediately (policy block).
- Do NOT publish unsolicited test posts.
