# Facebook Automation Remote MCP Server

Is MCP server se aap apni **Gemini**, **Claude**, aur **ChatGPT** apps ko seedha `RamX571/facebook-automation` (5 Pages: `BlinkShift`, `FlipSide Frames`, `PauseLock USA`, `Elena`, `Que Doc`) se connect kar sakte hain (remote HTTPS **Streamable HTTP `/mcp`** ya local `stdio`).

## Dual Mode Architecture

1. **GitHub Actions Bridge Mode (Recommended — Safest)**
   - Sirf `GITHUB_TOKEN` (fine-grained PAT: `Actions: Read & write`, `Contents: Read`) chahiye.
   - Saare Meta Page tokens & Google Drive Service Account keys GitHub Actions mein hi encrypted rehte hain.
   - MCP server stats, scheduled logs, replied comments, page inventory, workflow runs padhta hai aur `schedule_videos.yml`, `collect_stats.yml`, `comment_reply.yml`, `inspect_reels.yml`, `analyze_pages.yml` trigger karta hai.
2. **Direct Meta Graph API `v27.0` Mode (Optional Fallback)**
   - Agar `FB_PAGE_1..5_TOKEN` env vars set hon, to live token check, live comments reading, direct comment reply, aur Reel/video caption edit bhi bina workflow wait ke ho jaata hai.

## Available MCP Tools

| Tool | Type | Description |
| :--- | :---: | :--- |
| `get_automation_status` | Read-only | Mode, totals, next post, page errors, recent workflow runs |
| `list_pages` | Read-only | All 5 Pages with schedule times, followers, scheduled counts, errors |
| `get_page_stats` | Read-only | Detailed stats + optional `stats_history.json` trend |
| `list_scheduled_videos` | Read-only | `state/scheduled_log.json` entries (filter by page/status/limit) |
| `list_replied_comments` | Read-only | Recent auto-replies from `state/replied_comments.json` |
| `list_workflow_runs` | Read-only | Recent runs across all or a specific workflow file |
| `get_workflow_run` | Read-only | Job/step details for a specific `run_id` |
| `trigger_scheduler` | Action | Trigger `schedule_videos.yml` (`dry_run=true` default, or `check_tokens=true`) |
| `trigger_stats_collection` | Action | Trigger `collect_stats.yml` |
| `trigger_comment_reply` | Action | Trigger `comment_reply.yml` (`dry_run=true` default) |
| `trigger_inspect_reels` | Action | Trigger `inspect_reels.yml` (`inspect`, `clean_markdown_titles`, `update_blinkshift`) |
| `trigger_analyze_pages` | Action | Trigger `analyze_pages.yml` |
| `check_live_tokens` | Read-only | Direct Meta Graph API v27.0 token check (if direct tokens set) |
| `list_live_comments` | Read-only | Live comments on a Page (if direct tokens set) |
| `reply_to_comment` | Action | Reply to a comment directly via Graph API v27.0 |
| `update_reel_caption` | Action | Update Reel/video title or description via Graph API v27.0 |

**Resources:** `facebook://config/pages`, `facebook://state/page-stats`, `facebook://state/scheduled-log`, `facebook://state/replied-comments`, `facebook://state/inventory`  
**Health Check:** `GET /health`

---

## Step 1: Deploy to a Live HTTPS URL

Remote MCP connectors in **ChatGPT**, **Claude**, and **Gemini** apps require a public **HTTPS** endpoint (`/mcp`).

### Option A: Google Cloud Run (Recommended)
```bash
gcloud run deploy facebook-automation-mcp \
  --source . \
  --dockerfile mcp_server/Dockerfile \
  --region asia-south1 \
  --allow-unauthenticated \
  --set-env-vars "GITHUB_REPOSITORY=RamX571/facebook-automation,GITHUB_BRANCH=main" \
  --set-env-vars "MCP_AUTH_TOKEN=<STRONG_RANDOM_TOKEN>,GITHUB_TOKEN=<FINE_GRAINED_GH_PAT>"
```
*(Tip: Production mein `--set-secrets` use karein. Endpoint milega: `https://<service-url>/mcp`)*

### Option B: Render / Railway / Fly.io
- Root directory: repo root (`.`)
- Dockerfile path: `mcp_server/Dockerfile`
- Env vars set karein (`mcp_server/.env.example` dekhein):
  - `MCP_AUTH_TOKEN`
  - `GITHUB_TOKEN`
  - `GITHUB_REPOSITORY=RamX571/facebook-automation`
  - *(Optional)* `FB_PAGE_1..5_ID`, `FB_PAGE_1..5_TOKEN`

### Local Run (Testing / stdio)
```bash
pip install -r mcp_server/requirements.txt

# Remote HTTP mode locally
export MCP_AUTH_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export GITHUB_TOKEN="github_pat_..."
python3 -m mcp_server --transport streamable-http --port 8001

# Stdio mode (Claude Desktop / Gemini CLI)
python3 -m mcp_server --transport stdio
```

---

## Step 2: Connect from Gemini, Claude & ChatGPT Apps

Apne deployed URL ko replace karein: `https://<FACEBOOK_MCP_HOST>/mcp`

### 1. ChatGPT App (Developer Mode / Custom MCP Connector)
1. **Settings → Apps / Connectors → Developer mode** enable karein.
2. **Create Connector / Add MCP Server**:
   - **Name:** `Facebook Automation`
   - **MCP Server URL:** `https://<FACEBOOK_MCP_HOST>/mcp`
   - **Authentication:** Bearer Token / API Key header (`Authorization: Bearer <MCP_AUTH_TOKEN>`)

### 2. Claude App (claude.ai / Claude Desktop / Claude Code)
- **Claude.ai / Mobile / Desktop Custom Connector:**
  - **Settings → Connectors → Add custom connector**
  - URL: `https://<FACEBOOK_MCP_HOST>/mcp`
  - Header: `Authorization: Bearer <MCP_AUTH_TOKEN>`
- **Claude Code (CLI):**
  ```bash
  claude mcp add --transport http facebook-automation https://<FACEBOOK_MCP_HOST>/mcp \
    --header "Authorization: Bearer <MCP_AUTH_TOKEN>"
  ```
- **Claude Desktop (`claude_desktop_config.json` — local stdio):**
  ```json
  {
    "mcpServers": {
      "facebook-automation": {
        "command": "python3",
        "args": ["-m", "mcp_server", "--transport", "stdio"],
        "cwd": "/path/to/facebook-automation",
        "env": {
          "GITHUB_TOKEN": "github_pat_...",
          "GITHUB_REPOSITORY": "RamX571/facebook-automation"
        }
      }
    }
  }
  ```

### 3. Gemini App / Gemini CLI (Unified Config for Both YouTube + Facebook)
```json
{
  "mcpServers": {
    "youtube-automation": {
      "httpUrl": "https://<YOUTUBE_MCP_HOST>/mcp",
      "headers": {
        "Authorization": "Bearer <MCP_AUTH_TOKEN>"
      }
    },
    "facebook-automation": {
      "httpUrl": "https://<FACEBOOK_MCP_HOST>/mcp",
      "headers": {
        "Authorization": "Bearer <MCP_AUTH_TOKEN>"
      }
    }
  }
}
```

---

## Security Notes
- `MCP_AUTH_TOKEN` HTTP mode mein **required** hai (fail-closed by default).
- Meta tokens (`EAA...`), `access_token=...`, aur GitHub tokens errors mein automatically redact hote hain.
- `trigger_scheduler` aur `trigger_comment_reply` default `dry_run=true` rakhte hain aur overlapping runs ko block karte hain.
- `.env` aur secrets kabhi GitHub par commit mat karein.
