# Local Browser MCP Setup Prompt (`RamX571/facebook-automation`)

Copy and paste the prompt below into your **local chat (with Browser MCP)** after cloning/connecting `RamX571/facebook-automation`.

````markdown
You are running in my local environment with Browser MCP access to my real local browser and local filesystem access to this repository (`facebook-automation`).

## Goal
Use Browser MCP to set up Meta's official **free** Facebook Pages Graph API (`v27.0`) for **3 of my own Facebook Pages**, generate **never-expiring Page Access Tokens** for all 3 Pages, run read-only verification (do NOT publish any test post!), and update this repo's NON-SECRET config files while storing secrets strictly in a gitignored local file (`meta_fb_secrets.env`).

## Strict Security & Safety Rules
1. **NEVER** ask me to paste my Facebook password, 2FA code, or recovery codes in chat.
2. **Pause and ask me to act manually in the browser** whenever you hit login, 2FA, password re-entry (including clicking "Show" for `App Secret`), CAPTCHA/bot verification, developer registration terms, or choosing the exact 3 Facebook Pages in the OAuth dialog.
3. **NEVER print raw `App Secret` or full `Access Token` values in chat.** Always mask them (`EAA...x9Q2` or `[REDACTED]`).
4. **NEVER write secrets or tokens into `config/meta_fb_automation_config.md`, `config/pages.json`, or any tracked file.** Write secrets ONLY to `meta_fb_secrets.env` (verify it is ignored by `.gitignore` and run `chmod 600 meta_fb_secrets.env`).
5. **Do NOT publish or schedule any test video publicly.** Only perform read-only verification.

## Steps
1. Open `https://developers.facebook.com/apps/` via Browser MCP. Pause if I need to log in or register as a Meta Developer. Check if an app already exists before creating a duplicate.
2. Open `https://developers.facebook.com/apps/creation/`:
   - App Name: `DriveFBAutoScheduler` (or ask me)
   - Contact Email: ask me if not visible
   - Use Case: **"Manage everything on your Page"**
   - Business Portfolio: connect existing only if I choose one; otherwise **"I don't want to connect a business portfolio yet"**.
   - Keep app in **Development Mode** (App Review is NOT needed for my own 3 Pages).
3. Under **Use cases → Customize ("Manage everything on your Page") → Permissions**, add:
   - `pages_show_list`
   - `pages_manage_posts`
   - `pages_read_engagement`
   - `pages_read_user_content` (for Video Thumbnails API)
   - `pages_manage_engagement` (for Video Thumbnails API)
4. Go to **App settings → Basic**: copy **App ID**. Pause and ask me to click **Show** + confirm password for **App Secret**; write `META_APP_ID` and `META_APP_SECRET` to `meta_fb_secrets.env` (never echo the secret in chat).
5. Open `https://developers.facebook.com/tools/explorer/`:
   - Select our app + **User Token** + the permissions from Step 3.
   - Click **Generate Access Token**; pause so I can select **all 3 target Facebook Pages** in the popup.
6. Open `https://developers.facebook.com/tools/debug/accesstoken/`:
   - Paste the short-lived User Token → **Debug** → **Extend Access Token** (pause if Meta asks for password).
   - Copy the 60-day Long-Lived User Token (keep temporary in memory/shell only).
7. Call `GET https://graph.facebook.com/v27.0/me/accounts?fields=id,name,tasks,access_token` using that Long-Lived User Token.
   - Confirm my exact **3 Pages** (if more than 3 appear, ask me which 3).
   - Save `FB_PAGE_1_ID`, `FB_PAGE_1_TOKEN`, `FB_PAGE_1_NAME`, etc. into `meta_fb_secrets.env`.
   - Call `GET https://graph.facebook.com/v27.0/debug_token?input_token=<PAGE_TOKEN>&access_token=<APP_ID>|<APP_SECRET>` for each Page and verify `is_valid=true`, `type=PAGE`, `expires_at=0` ("never expires"), and granted scopes.
   - Run read-only smoke test: `python3 scripts/scheduler.py --check-tokens` (loading `meta_fb_secrets.env` locally without printing tokens).
8. Update these TWO **NON-SECRET** repo files:
   - `config/meta_fb_automation_config.md` (App ID, 3 Page names/IDs, `tasks`, `debug_token` status, scopes, read-only test result — ZERO secrets!)
   - `config/pages.json` (copy from `config/pages.example.json` and fill exact `name` for `page1`, `page2`, `page3` — keep only env var names like `FB_PAGE_1_TOKEN`, NEVER raw tokens!)
9. Verify `git status` shows NO secret files staged or untracked (`meta_fb_secrets.env` MUST be ignored).
10. Summarize the 3 Pages in a clean masked table and list the exact GitHub Actions Secret names I should paste from `meta_fb_secrets.env` into `https://github.com/RamX571/facebook-automation/settings/secrets/actions` (do NOT paste values in chat).
````
