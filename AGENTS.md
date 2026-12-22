# AGENTS.md — Cloud Agent Start & Quality Protocol

Read `AGENTS.md`, `config/pages.json`, `config/meta_fb_automation_config.md`, and inspect `scripts/scheduler.py` / `.github/workflows/schedule_videos.yml` thoroughly before making changes so everything is implemented professionally and accurately.

## Repo & Secrets Status (`RamX571/facebook-automation`, private)
- **Meta App:** `DrivePageAutoScheduler` (ID `1509015648093779`, Development mode, Graph API `v27.0`, Business ID `1694802562239012` / `Que Doc`).
- **Already stored as GitHub Actions Encrypted Secrets (2026-12-22, all 5 Pages verified `expires_at: 0`, HTTP 200 PASS):**
  - `META_APP_ID`, `META_APP_SECRET`, `META_BUSINESS_ID`
  - `FB_PAGE_1_{NAME,ID,TOKEN}` → `BlinkShift` (`1559876567189510`)
  - `FB_PAGE_2_{NAME,ID,TOKEN}` → `FlipSide Frames` (`1401617123045294`)
  - `FB_PAGE_3_{NAME,ID,TOKEN}` → `PauseLock USA` (`1434761316397045`)
  - `FB_PAGE_4_{NAME,ID,TOKEN}` → `Elena` (`1498068426721790`)
  - `FB_PAGE_5_{NAME,ID,TOKEN}` → `"Que Doc "` (`1496423673554416`, trailing space in Meta)
- **Google Drive setup (LIVE & VERIFIED 2026-12-22):** `GDRIVE_SERVICE_ACCOUNT_JSON` is stored in GitHub Actions Secrets (`fb-bot@fb-auto-518502.iam.gserviceaccount.com`, Viewer access on `Facebook ` folder). Per-Page queue mode (`config/pages.json`) needs no `GDRIVE_EXPORT_FOLDER_ID`; `page1` (`BlinkShift`, from `video_17`), `page2` (`FlipSide Frames`), and `page3` (`PauseLock USA`) are active (2 Reels/day each), while `page4` (`Elena`, no Drive folder) and `page5` (`Que Doc`, manual approval + 4K rule) remain paused. Run `50961754333` scheduled the first 12 Reels (`thumb=uploaded` on all 12).
- **Token longevity:** `expires_at: 0` (never expires), `data_access_expires_at: 2027-03-22 07:11 IST`. User opted in to **all current & future Pages** during OAuth; for a 6th Page later, run one `GET /v27.0/me/accounts` call, add `FB_PAGE_6_{NAME,ID,TOKEN}` secrets + slot in `config/pages.json` + env in `.github/workflows/schedule_videos.yml`.

## When the User Types `start` (or `स्टार्ट`)
Handle the full setup thoroughly and professionally:
1. **Audit repository & GitHub Secrets (names only):** Run `gh secret list` to confirm Meta secrets exist and identify which Google Drive secrets are missing. **NEVER ask the user to paste Facebook tokens in chat.**
2. **Deep-read Google Drive instructions (via `gdrive`):** Locate and read the user's Google Drive **`Facebook`** folder → **`Facebook Page`** and every subfolder (`1st`, `2nd`, `3rd`, etc.), sheet, JSON, CSV, and instruction document inside it. Extract exact Page mapping, video types (Reel vs Long Video), captions, thumbnails, Done folder, IP/copyright rules, and posting schedule (`Asia/Kolkata`, IST).
3. **Adapt repo cleanly to match Drive layout:**
   - Map every Drive folder/video rule to the exact Page slot in `config/pages.json` (`page1`–`page5`).
   - If Drive uses separate Export/Done folders per Page (or custom metadata formats), cleanly upgrade `scripts/scheduler.py`, update `tests/test_scheduler.py`, run the full unit test suite, and commit/push the tested changes.
   - Align the `cron:` schedule in `.github/workflows/schedule_videos.yml` with the exact posting cadence and peak windows defined in Drive.
4. **Complete Google Drive secrets:** Guide the user cleanly through setting `GDRIVE_SERVICE_ACCOUNT_JSON` and the Drive folder ID secret(s) in GitHub Actions Secrets (or via secure credential card). Never commit secrets to Git.
5. **End-to-end verification (via GitHub Actions `workflow_dispatch`):**
   - Run `check_tokens=true` → confirm all 5 Pages `[PASS]`.
   - Run `dry_run=true` → inspect logs thoroughly and confirm every video, caption, thumbnail, Page route, and timestamp resolves properly.
   - Verify **1 single Reel** (including cover/thumbnail behavior) before bulk scheduling, then run `dry_run=false` once approved/aligned with Drive instructions.
6. **Ongoing automation & reporting:** Keep GitHub Actions cron running autonomously with `state/scheduled_log.json` deduplication, and give concise, actionable status summaries.

## Strict Routing & Reach-First Growth Standards (User Priority #1)
- **Exact Page Routing:** Always upload/schedule each video + metadata **strictly to the matching Facebook Page** named in its Drive subfolder (`1st`/`2nd`/`3rd`/etc.) or metadata (`page`/`pages`). Never cross-post or guess a Page.
- **Reach & Viral Optimization (Before Scheduling):** Optimize every Reel/Video thoroughly for **organic Facebook Reach first**:
  - **Specs & Quality:** `.mp4`, `9:16`, `1080×1920`, `24–60 fps`, no third-party watermarks, original/IP-safe content (hold copyrighted/reused clips that risk reach or monetization).
  - **Hook & Retention:** Strong visual + curiosity hook in the first 1–2s; tight pacing, zero dead intros.
  - **Caption, Title & CTA:** Scroll-stopping first line (survives `...more` cut), concise engaging caption + 1 clear question/CTA to drive comments and shares, and 3–5 targeted niche hashtags (no spam stuffing).
  - **Cover / Thumbnail:** High-contrast, clean cover (`≤10 MB`) with readable focal point; verify custom Reel thumbnail upload succeeds before relying on it in bulk.
  - **Spacing & Timing:** Never burst uploads back-to-back; space posts several hours apart at target-audience peak windows.
- **Analytics & Continuous Improvement:** Review published performance to double down on winning hooks, video lengths, topics, covers, and time slots. (`pages_read_engagement` is active; if deep Reach/Views/Retention Insights are needed via API later, recommend adding `read_insights` in Meta App Dashboard → Use cases → Manage Pages.)

## Hard Safety Rules
- NEVER commit `.env`, Service Account JSON, App Secret, or tokens to Git.
- NEVER print raw secrets/tokens in chat or logs.
- GitHub Actions Secrets are encrypted & unreadable from chat; run Meta API operations through `.github/workflows/schedule_videos.yml`.
- Error codes: `190` → reconnect token (or switch to Business System User at `business.facebook.com/settings/system-users`); `368` → STOP immediately (policy block).
- Do NOT publish unsolicited test posts.
