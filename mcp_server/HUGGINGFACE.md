# Hugging Face Spaces Free Deploy Guide (Facebook Automation MCP)

Deploy `RamX571/facebook-automation` MCP server **100% free (no credit card)** on **Hugging Face Spaces (Docker)**.

## Space Frontmatter (`README.md` in your Space)
```yaml
---
title: Facebook Automation MCP
emoji: "\U0001F4F1"
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 8080
pinned: false
---
```

## Required Encrypted Space Secrets
Set under **Space → Settings → Variables and secrets → New secret**:
- `MCP_AUTH_TOKEN` — strong random Bearer token (e.g. `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`)
- `GITHUB_TOKEN` — fine-grained GitHub PAT (`Actions: Read & write`, `Contents: Read` on `RamX571/facebook-automation`)

## Space Variables
- `GITHUB_REPOSITORY` = `RamX571/facebook-automation`
- `GITHUB_BRANCH` = `main`
- `PORT` = `8080`

## Live Remote MCP URL
```text
https://<hf-username>-facebook-automation-mcp.hf.space/mcp
```
Health check:
```text
https://<hf-username>-facebook-automation-mcp.hf.space/health
```
Use header `Authorization: Bearer <MCP_AUTH_TOKEN>` in **Gemini**, **Claude**, and **ChatGPT** apps!

## Files Needed at Space Root
Copy `mcp_server/Dockerfile` to `Dockerfile` at the Space root, along with `config/`, `state/`, `scripts/`, `mcp_server/`, and the Space `README.md` frontmatter above.
*(Note: For ChatGPT/Claude/Gemini remote connectors to reach the URL without an HF token, use a **Public** Space protected by a strong `MCP_AUTH_TOKEN`!)*
