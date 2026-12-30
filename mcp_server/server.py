"""MCP Server for RamX571/facebook-automation (Remote Streamable HTTP + Local stdio).

Compatible with Gemini, Claude, and ChatGPT remote MCP connectors via stateless
Streamable HTTP (/mcp) with Bearer / X-API-Key authentication.
"""

from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from . import __version__
from .direct_api import DirectAPIError, FacebookDirectClient
from .github_bridge import (
    ALLOWED_WORKFLOWS,
    GitHubBridge,
    GitHubBridgeError,
    redact_secrets,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

READ_ONLY_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
)
DISPATCH_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=False,
    openWorldHint=True,
)
UPDATE_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
)


def _json_text(payload: Any) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False)


def _mode_summary(bridge: GitHubBridge, direct: FacebookDirectClient) -> str:
    gh_ok = bridge.configured
    fb_ok = direct.configured
    if gh_ok and fb_ok:
        return "dual (github_bridge + direct_api)"
    if gh_ok:
        return "github_bridge"
    if fb_ok:
        return "direct_api"
    return "local_state"


def _parse_csv_env(name: str, default: list[str]) -> list[str]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


class BearerAuthMiddleware:
    """Pure ASGI auth middleware accepting Authorization: Bearer or X-API-Key."""

    def __init__(self, app: ASGIApp, token: str, public_paths: set[str] | None = None) -> None:
        self.app = app
        self.token = token
        self.public_paths = public_paths or {"/health"}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = scope.get("method", "").upper()
        if path in self.public_paths or method == "OPTIONS":
            await self.app(scope, receive, send)
            return

        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", [])
        }
        provided = ""
        auth_header = headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            provided = auth_header[7:].strip()
        if not provided:
            provided = headers.get("x-api-key", "").strip()

        if not provided or not hmac.compare_digest(provided, self.token):
            response = JSONResponse(
                {
                    "error": "unauthorized",
                    "message": "Provide a valid Authorization: Bearer <MCP_AUTH_TOKEN> or X-API-Key header.",
                },
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)


def _match_page(entry: dict[str, Any], needle: str) -> bool:
    if not needle:
        return True
    q = needle.strip().lower()
    return (
        str(entry.get("slot") or entry.get("page_slot") or "").lower() == q
        or q in str(entry.get("name") or entry.get("page_name") or "").lower()
        or str(entry.get("page_id") or "").lower() == q
    )


def create_server(
    *,
    bridge: GitHubBridge | None = None,
    direct: FacebookDirectClient | None = None,
    repo_root: Path | None = None,
) -> MCPServer:
    """Create and configure the Facebook Automation MCPServer instance."""
    root = repo_root or REPO_ROOT
    gh = bridge or GitHubBridge(repo_root=root)
    fb = direct or FacebookDirectClient(repo_root=root)

    mcp = MCPServer(
        name="facebook-automation",
        title="Facebook Automation MCP",
        description=(
            "Control and monitor RamX571/facebook-automation across all 5 Facebook Pages "
            "(BlinkShift, FlipSide Frames, PauseLock USA, Elena, Que Doc): stats, schedules, "
            "Reels inspection, auto comment replies, and GitHub Actions workflows."
        ),
        instructions=(
            "Start with read-only tools (get_automation_status, list_pages, get_page_stats, "
            "list_scheduled_videos, list_workflow_runs). "
            "Workflow dispatch tools (trigger_scheduler, trigger_comment_reply) default to "
            "dry_run=true for safety; only set dry_run=false when the user explicitly requests "
            "a live action on Facebook."
        ),
        version=__version__,
    )

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "service": "facebook-automation-mcp",
                "version": __version__,
                "repository": gh.repository,
                "mode": _mode_summary(gh, fb),
                "auth_required": bool(os.environ.get("MCP_AUTH_TOKEN", "").strip()),
                "github_bridge_configured": gh.configured,
                "direct_meta_pages_configured": fb.configured_slots(),
            }
        )

    @mcp.tool(
        name="get_automation_status",
        description=(
            "Get overall Facebook automation status across all 5 Pages: active mode, totals, "
            "next scheduled post, errored pages, and recent GitHub Actions runs."
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def get_automation_status() -> str:
        stats, stats_src = gh.read_json_file("state/page_stats.json", default={})
        pages_cfg, pages_src = gh.read_json_file("config/pages.json", default={})

        page_errors = [
            {
                "slot": p.get("slot"),
                "name": p.get("name"),
                "error": redact_secrets(str(p.get("error") or "")),
            }
            for p in (stats or {}).get("pages", [])
            if p.get("status") == "error" or p.get("error")
        ]

        recent_runs: list[dict[str, Any]] = []
        runs_note: str | None = None
        if gh.configured:
            try:
                recent_runs = gh.list_workflow_runs(limit=8)
            except GitHubBridgeError as exc:
                runs_note = redact_secrets(str(exc))
        else:
            runs_note = "Set GITHUB_TOKEN to fetch live GitHub Actions workflow runs."

        payload: dict[str, Any] = {
            "repository": gh.repository,
            "branch": gh.branch,
            "mode": _mode_summary(gh, fb),
            "capabilities": {
                "github_bridge": gh.configured,
                "direct_meta_api_pages": fb.configured_slots(),
            },
            "sources": {"pages_config": pages_src, "page_stats": stats_src},
            "stats_generated_at": (stats or {}).get("generated_at"),
            "timezone": (pages_cfg or {}).get("timezone", "Asia/Kolkata"),
            "totals": (stats or {}).get("totals", {}),
            "page_errors": page_errors,
            "available_workflows": sorted(ALLOWED_WORKFLOWS),
            "recent_workflow_runs": recent_runs,
        }
        if runs_note:
            payload["workflow_runs_note"] = runs_note
        return _json_text(payload)

    @mcp.tool(
        name="list_pages",
        description=(
            "List all configured Facebook Pages merged with their latest stats, schedule times, "
            "and health status (no tokens or secrets exposed)."
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def list_pages() -> str:
        pages_cfg, cfg_src = gh.read_json_file("config/pages.json", default={})
        stats, stats_src = gh.read_json_file("state/page_stats.json", default={})
        stats_by_slot = {p.get("slot"): p for p in (stats or {}).get("pages", [])}

        merged = []
        for p in (pages_cfg or {}).get("pages", []):
            slot = p.get("slot")
            st = stats_by_slot.get(slot, {})
            merged.append(
                {
                    "slot": slot,
                    "name": p.get("name"),
                    "page_id": p.get("page_id"),
                    "enabled": p.get("enabled"),
                    "schedule_times": p.get("schedule_times", []),
                    "default_type": p.get("default_type"),
                    "start_from_video": p.get("start_from_video"),
                    "status": st.get("status"),
                    "followers_count": st.get("followers_count"),
                    "likes_count": st.get("likes_count"),
                    "videos_uploaded": st.get("videos_uploaded"),
                    "videos_scheduled": st.get("videos_scheduled"),
                    "next_post_at": st.get("next_post_at"),
                    "error": redact_secrets(str(st.get("error") or "")) if st.get("error") else None,
                    "direct_token_loaded": slot in fb.configured_slots(),
                }
            )
        return _json_text(
            {
                "sources": {"pages_config": cfg_src, "page_stats": stats_src},
                "stats_generated_at": (stats or {}).get("generated_at"),
                "count": len(merged),
                "pages": merged,
            }
        )

    @mcp.tool(
        name="get_page_stats",
        description=(
            "Get detailed stats for all or a specific Facebook Page, optionally including "
            "historical snapshots from state/stats_history.json."
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def get_page_stats(
        page_slot: str = "",
        include_history: bool = False,
        history_limit: int = 10,
    ) -> str:
        stats, src = gh.read_json_file("state/page_stats.json", default={})
        pages = [p for p in (stats or {}).get("pages", []) if _match_page(p, page_slot)]
        payload: dict[str, Any] = {
            "source": src,
            "generated_at": (stats or {}).get("generated_at"),
            "totals": (stats or {}).get("totals", {}),
            "pages": pages,
        }
        if include_history:
            history, h_src = gh.read_json_file("state/stats_history.json", default={})
            snapshots = []
            if isinstance(history, dict):
                snapshots = list(history.get("snapshots") or history.get("history") or [])
            elif isinstance(history, list):
                snapshots = history
            cap = max(1, min(int(history_limit), 50))
            payload["history_source"] = h_src
            payload["history"] = snapshots[-cap:]
        return _json_text(payload)

    @mcp.tool(
        name="list_scheduled_videos",
        description="List scheduled and uploaded Facebook videos/Reels from state/scheduled_log.json.",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def list_scheduled_videos(
        page_slot: str = "",
        status: str = "",
        limit: int = 25,
    ) -> str:
        log_data, src = gh.read_json_file("state/scheduled_log.json", default={"scheduled": []})
        entries = list((log_data or {}).get("scheduled", [])) if isinstance(log_data, dict) else []
        if page_slot.strip():
            entries = [e for e in entries if _match_page(e, page_slot)]
        if status.strip():
            st_q = status.strip().lower()
            entries = [e for e in entries if str(e.get("status", "")).lower() == st_q]

        cap = max(1, min(int(limit), 100))
        latest = list(reversed(entries))[:cap]
        return _json_text(
            {
                "source": src,
                "total_matching": len(entries),
                "returned": len(latest),
                "videos": latest,
            }
        )

    @mcp.tool(
        name="list_replied_comments",
        description="List recent auto-replied comments recorded in state/replied_comments.json.",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def list_replied_comments(page_slot: str = "", limit: int = 20) -> str:
        data, src = gh.read_json_file("state/replied_comments.json", default={"replied": {}})
        replied_map = (data or {}).get("replied", {}) if isinstance(data, dict) else {}
        items = []
        for cid, entry in replied_map.items():
            if not isinstance(entry, dict):
                continue
            item = {"comment_id": cid, **entry}
            if page_slot.strip() and not _match_page(item, page_slot):
                continue
            items.append(item)

        items.sort(key=lambda x: str(x.get("replied_at") or ""), reverse=True)
        cap = max(1, min(int(limit), 100))
        return _json_text(
            {
                "source": src,
                "total_matching": len(items),
                "returned": min(len(items), cap),
                "comments": items[:cap],
            }
        )

    @mcp.tool(
        name="list_workflow_runs",
        description=(
            "List recent GitHub Actions runs. Optionally filter by workflow file "
            "(schedule_videos.yml, collect_stats.yml, comment_reply.yml, inspect_reels.yml, analyze_pages.yml)."
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def list_workflow_runs(workflow_file: str = "", limit: int = 10, status: str = "") -> str:
        try:
            runs = gh.list_workflow_runs(
                workflow_file.strip(),
                limit=limit,
                status=status.strip() or None,
            )
            return _json_text(
                {
                    "repository": gh.repository,
                    "workflow_filter": workflow_file.strip() or "all",
                    "count": len(runs),
                    "runs": runs,
                }
            )
        except GitHubBridgeError as exc:
            return _json_text({"error": redact_secrets(str(exc))})

    @mcp.tool(
        name="get_workflow_run",
        description="Get detailed status and job steps for a specific GitHub Actions run ID.",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def get_workflow_run(run_id: int) -> str:
        try:
            return _json_text(gh.get_workflow_run(run_id))
        except GitHubBridgeError as exc:
            return _json_text({"error": redact_secrets(str(exc))})

    @mcp.tool(
        name="trigger_scheduler",
        description=(
            "Trigger schedule_videos.yml on GitHub Actions. Defaults to dry_run=true for safety. "
            "Set check_tokens=true for a read-only Meta token check."
        ),
        annotations=DISPATCH_ANNOTATIONS,
    )
    def trigger_scheduler(
        dry_run: bool = True,
        check_tokens: bool = False,
        allow_concurrent: bool = False,
    ) -> str:
        try:
            return _json_text(
                gh.dispatch_workflow(
                    "schedule_videos.yml",
                    inputs={"dry_run": bool(dry_run), "check_tokens": bool(check_tokens)},
                    allow_concurrent=allow_concurrent,
                )
            )
        except GitHubBridgeError as exc:
            return _json_text({"error": redact_secrets(str(exc))})

    @mcp.tool(
        name="trigger_stats_collection",
        description="Trigger collect_stats.yml on GitHub Actions to refresh Facebook Page stats.",
        annotations=DISPATCH_ANNOTATIONS,
    )
    def trigger_stats_collection(allow_concurrent: bool = False) -> str:
        try:
            return _json_text(
                gh.dispatch_workflow("collect_stats.yml", allow_concurrent=allow_concurrent)
            )
        except GitHubBridgeError as exc:
            return _json_text({"error": redact_secrets(str(exc))})

    @mcp.tool(
        name="trigger_comment_reply",
        description=(
            "Trigger comment_reply.yml on GitHub Actions. Defaults to dry_run=true so replies "
            "are previewed before posting live."
        ),
        annotations=DISPATCH_ANNOTATIONS,
    )
    def trigger_comment_reply(
        dry_run: bool = True,
        lookback_hours: int = 168,
        allow_concurrent: bool = False,
    ) -> str:
        hours = max(1, min(int(lookback_hours), 720))
        try:
            return _json_text(
                gh.dispatch_workflow(
                    "comment_reply.yml",
                    inputs={"dry_run": bool(dry_run), "lookback_hours": str(hours)},
                    allow_concurrent=allow_concurrent,
                )
            )
        except GitHubBridgeError as exc:
            return _json_text({"error": redact_secrets(str(exc))})

    @mcp.tool(
        name="trigger_inspect_reels",
        description=(
            "Trigger inspect_reels.yml on GitHub Actions "
            "(action: 'inspect', 'clean_markdown_titles', or 'update_blinkshift')."
        ),
        annotations=DISPATCH_ANNOTATIONS,
    )
    def trigger_inspect_reels(
        action: str = "inspect",
        updates_json: str = "{}",
        allow_concurrent: bool = False,
    ) -> str:
        norm_action = action.strip().lower()
        if norm_action not in {"inspect", "update_blinkshift", "clean_markdown_titles"}:
            return _json_text(
                {
                    "error": (
                        f"Invalid action '{action}'. Allowed: inspect, "
                        "update_blinkshift, clean_markdown_titles."
                    )
                }
            )
        try:
            parsed = json.loads(updates_json or "{}")
            if not isinstance(parsed, dict):
                return _json_text({"error": "updates_json must be a JSON object."})
        except json.JSONDecodeError as exc:
            return _json_text({"error": f"Invalid updates_json: {exc}"})

        try:
            return _json_text(
                gh.dispatch_workflow(
                    "inspect_reels.yml",
                    inputs={"action": norm_action, "updates_json": json.dumps(parsed)},
                    allow_concurrent=allow_concurrent,
                )
            )
        except GitHubBridgeError as exc:
            return _json_text({"error": redact_secrets(str(exc))})

    @mcp.tool(
        name="trigger_analyze_pages",
        description="Trigger analyze_pages.yml on GitHub Actions for read-only Page diagnostics.",
        annotations=DISPATCH_ANNOTATIONS,
    )
    def trigger_analyze_pages(allow_concurrent: bool = False) -> str:
        try:
            return _json_text(
                gh.dispatch_workflow("analyze_pages.yml", allow_concurrent=allow_concurrent)
            )
        except GitHubBridgeError as exc:
            return _json_text({"error": redact_secrets(str(exc))})

    @mcp.tool(
        name="check_live_tokens",
        description=(
            "Run a live read-only Meta Graph API v27.0 token check when FB_PAGE_*_TOKEN env vars "
            "are loaded directly on this MCP server."
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def check_live_tokens() -> str:
        if not fb.configured:
            return _json_text(
                {
                    "error": (
                        "Direct FB_PAGE_*_TOKEN env vars are not configured on this MCP server. "
                        "Use trigger_scheduler(check_tokens=true) to run the check via GitHub Actions."
                    )
                }
            )
        return _json_text({"graph_api_version": fb.graph_version, "pages": fb.check_tokens()})

    @mcp.tool(
        name="list_live_comments",
        description=(
            "Fetch recent comments directly from a Facebook Page via Meta Graph API v27.0 "
            "(requires direct FB_PAGE_*_TOKEN env var)."
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def list_live_comments(page: str, post_limit: int = 10, comment_limit: int = 20) -> str:
        if not fb.configured:
            return _json_text(
                {
                    "error": (
                        "Direct FB_PAGE_*_TOKEN env vars are not set. "
                        "Use list_replied_comments for history or trigger_comment_reply(dry_run=true)."
                    )
                }
            )
        try:
            comments = fb.list_recent_comments(
                page, post_limit=post_limit, comment_limit=comment_limit
            )
            return _json_text({"page": page, "count": len(comments), "comments": comments})
        except DirectAPIError as exc:
            return _json_text({"error": redact_secrets(str(exc))})

    @mcp.tool(
        name="reply_to_comment",
        description=(
            "Reply directly to a specific Facebook comment via Meta Graph API v27.0 "
            "(requires direct FB_PAGE_*_TOKEN env var)."
        ),
        annotations=DISPATCH_ANNOTATIONS,
    )
    def reply_to_comment(page: str, comment_id: str, message: str) -> str:
        if not fb.configured:
            return _json_text(
                {
                    "error": (
                        "Direct FB_PAGE_*_TOKEN env vars are not set on this MCP server. "
                        "Use trigger_comment_reply via GitHub Actions instead."
                    )
                }
            )
        try:
            return _json_text(fb.reply_to_comment(page, comment_id, message))
        except DirectAPIError as exc:
            return _json_text({"error": redact_secrets(str(exc))})

    @mcp.tool(
        name="update_reel_caption",
        description=(
            "Update a Facebook video/Reel title or description directly via Meta Graph API v27.0 "
            "(requires direct FB_PAGE_*_TOKEN env var)."
        ),
        annotations=UPDATE_ANNOTATIONS,
    )
    def update_reel_caption(
        page: str,
        video_id: str,
        title: str | None = None,
        description: str | None = None,
    ) -> str:
        if not fb.configured:
            return _json_text(
                {
                    "error": (
                        "Direct FB_PAGE_*_TOKEN env vars are not set on this MCP server. "
                        "Use trigger_inspect_reels via GitHub Actions instead."
                    )
                }
            )
        try:
            return _json_text(
                fb.update_video_caption(page, video_id, title=title, description=description)
            )
        except DirectAPIError as exc:
            return _json_text({"error": redact_secrets(str(exc))})

    @mcp.resource("facebook://config/pages", mime_type="application/json")
    def resource_pages() -> str:
        data, _ = gh.read_json_file("config/pages.json", default={})
        return _json_text(data)

    @mcp.resource("facebook://state/page-stats", mime_type="application/json")
    def resource_stats() -> str:
        data, _ = gh.read_json_file("state/page_stats.json", default={})
        return _json_text(data)

    @mcp.resource("facebook://state/scheduled-log", mime_type="application/json")
    def resource_scheduled_log() -> str:
        data, _ = gh.read_json_file("state/scheduled_log.json", default={"scheduled": []})
        return _json_text(data)

    @mcp.resource("facebook://state/replied-comments", mime_type="application/json")
    def resource_replied_comments() -> str:
        data, _ = gh.read_json_file("state/replied_comments.json", default={"replied": {}})
        return _json_text(data)

    @mcp.resource("facebook://state/inventory", mime_type="text/markdown")
    def resource_inventory() -> str:
        text, _ = gh.read_text_file("state/page_inventory.md", default="")
        return text

    return mcp


def build_http_app(
    *,
    auth_token: str | None = None,
    allow_unauthenticated: bool = False,
    bridge: GitHubBridge | None = None,
    direct: FacebookDirectClient | None = None,
    repo_root: Path | None = None,
) -> ASGIApp:
    """Build the stateless Streamable HTTP ASGI app with optional Bearer auth & CORS."""
    token = (auth_token if auth_token is not None else os.environ.get("MCP_AUTH_TOKEN", "")).strip()
    allow_no_auth = allow_unauthenticated or (
        os.environ.get("MCP_ALLOW_UNAUTHENTICATED", "").strip().lower() in {"1", "true", "yes"}
    )
    if not token and not allow_no_auth:
        raise RuntimeError(
            "MCP_AUTH_TOKEN is required for remote HTTP transport. "
            "Generate a strong random token and set MCP_AUTH_TOKEN, or explicitly set "
            "MCP_ALLOW_UNAUTHENTICATED=true only behind an authenticated proxy."
        )

    allowed_hosts_raw = os.environ.get("MCP_ALLOWED_HOSTS", "").strip()
    if allowed_hosts_raw == "*":
        transport_security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    elif allowed_hosts_raw:
        hosts = _parse_csv_env("MCP_ALLOWED_HOSTS", [])
        origins = _parse_csv_env("MCP_ALLOWED_ORIGINS", [])
        transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=hosts,
            allowed_origins=origins,
            validate_origin=bool(origins),
        )
    else:
        transport_security = TransportSecuritySettings(enable_dns_rebinding_protection=False)

    mcp = create_server(bridge=bridge, direct=direct, repo_root=repo_root)
    app: ASGIApp = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=transport_security,
        host="0.0.0.0",
    )

    cors_origins = _parse_csv_env("MCP_ALLOWED_ORIGINS", ["*"])
    app = CORSMiddleware(
        app,
        allow_origins=cors_origins,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-API-Key",
            "Mcp-Session-Id",
            "Mcp-Protocol-Version",
        ],
        expose_headers=["Mcp-Session-Id", "Mcp-Protocol-Version"],
    )

    if token:
        app = BearerAuthMiddleware(app, token=token, public_paths={"/health"})

    return app
