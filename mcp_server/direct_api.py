"""Optional direct Meta Graph API v27.0 fallback for Facebook Automation MCP.

Activated automatically when FB_PAGE_1..5_TOKEN (and FB_PAGE_1..5_ID / config/pages.json)
are present in the MCP server environment. Never exposes raw tokens in outputs or errors.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import requests

from .github_bridge import redact_secrets

DEFAULT_GRAPH_VERSION = "v27.0"
REPO_ROOT = Path(__file__).resolve().parent.parent


class DirectAPIError(RuntimeError):
    """Error raised when a direct Meta Graph API call fails."""


class FacebookDirectClient:
    """Thin Meta Graph API v27.0 wrapper for read-only checks, comments, and caption edits."""

    def __init__(
        self,
        *,
        repo_root: Path | None = None,
        env: dict[str, str] | None = None,
        session: requests.Session | None = None,
    ) -> None:
        self.repo_root = repo_root or REPO_ROOT
        self.env = os.environ if env is None else env
        self._session = session or requests.Session()

    def _load_config(self) -> dict[str, Any]:
        cfg_path = self.repo_root / "config" / "pages.json"
        if cfg_path.exists():
            return json.loads(cfg_path.read_text(encoding="utf-8"))
        return {"graph_api_version": DEFAULT_GRAPH_VERSION, "pages": []}

    @property
    def graph_version(self) -> str:
        cfg = self._load_config()
        return (
            self.env.get("GRAPH_API_VERSION")
            or cfg.get("graph_api_version")
            or DEFAULT_GRAPH_VERSION
        ).strip()

    @property
    def base_url(self) -> str:
        return f"https://graph.facebook.com/{self.graph_version}"

    def _all_pages(self) -> list[dict[str, Any]]:
        cfg = self._load_config()
        result = []
        for entry in cfg.get("pages", []):
            slot = str(entry.get("slot") or "").strip()
            page_id_env = str(entry.get("page_id_env") or "").strip()
            token_env = str(entry.get("token_env") or "").strip()
            page_id = (self.env.get(page_id_env) or str(entry.get("page_id") or "")).strip()
            token = (self.env.get(token_env) or "").strip()
            result.append(
                {
                    "slot": slot,
                    "name": str(entry.get("name") or slot).strip(),
                    "page_id": page_id,
                    "token": token,
                    "enabled": bool(entry.get("enabled", True)),
                }
            )
        return result

    def _secrets(self) -> list[str]:
        return [p["token"] for p in self._all_pages() if p["token"]] + [
            v
            for k, v in self.env.items()
            if ("TOKEN" in k.upper() or "SECRET" in k.upper()) and v and len(v) >= 8
        ]

    def configured_slots(self) -> list[str]:
        return [p["slot"] for p in self._all_pages() if p["page_id"] and p["token"]]

    @property
    def configured(self) -> bool:
        return bool(self.configured_slots())

    def _resolve_page(self, page_ref: str) -> dict[str, Any]:
        needle = page_ref.strip().lower()
        pages = self._all_pages()
        for page in pages:
            if (
                page["slot"].lower() == needle
                or page["name"].lower() == needle
                or page["page_id"].lower() == needle
            ):
                if not page["page_id"] or not page["token"]:
                    raise DirectAPIError(
                        f"Page '{page['slot']}' ({page['name']}) token env var is not configured."
                    )
                return page
        raise DirectAPIError(
            f"Unknown page '{page_ref}'. Available slots: {[p['slot'] for p in pages]}"
        )

    def _graph_get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        try:
            resp = self._session.get(url, params=params, timeout=25)
            body = resp.json() if resp.content else {}
        except Exception as exc:
            raise DirectAPIError(
                f"Meta Graph GET failed: {redact_secrets(str(exc), self._secrets())}"
            ) from None
        if resp.status_code >= 400 or (isinstance(body, dict) and "error" in body):
            msg = (
                body.get("error", {}).get("message")
                if isinstance(body, dict) and isinstance(body.get("error"), dict)
                else str(body)
            )
            raise DirectAPIError(
                f"Meta Graph HTTP {resp.status_code}: {redact_secrets(str(msg), self._secrets())}"
            )
        return body

    def _graph_post(self, path: str, data: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        try:
            resp = self._session.post(url, data=data, timeout=25)
            body = resp.json() if resp.content else {}
        except Exception as exc:
            raise DirectAPIError(
                f"Meta Graph POST failed: {redact_secrets(str(exc), self._secrets())}"
            ) from None
        if resp.status_code >= 400 or (isinstance(body, dict) and "error" in body):
            msg = (
                body.get("error", {}).get("message")
                if isinstance(body, dict) and isinstance(body.get("error"), dict)
                else str(body)
            )
            raise DirectAPIError(
                f"Meta Graph HTTP {resp.status_code}: {redact_secrets(str(msg), self._secrets())}"
            )
        return body

    def check_tokens(self) -> list[dict[str, Any]]:
        """Read-only token verification across all configured Facebook Pages."""
        results = []
        for page in self._all_pages():
            if not page["page_id"] or not page["token"]:
                results.append(
                    {
                        "slot": page["slot"],
                        "name": page["name"],
                        "page_id": page["page_id"],
                        "status": "not_configured",
                    }
                )
                continue
            try:
                data = self._graph_get(
                    page["page_id"],
                    {
                        "fields": "id,name,followers_count,fan_count",
                        "access_token": page["token"],
                    },
                )
                results.append(
                    {
                        "slot": page["slot"],
                        "name": data.get("name", page["name"]),
                        "page_id": data.get("id", page["page_id"]),
                        "status": "ok",
                        "followers_count": data.get("followers_count"),
                        "likes_count": data.get("fan_count"),
                    }
                )
            except DirectAPIError as exc:
                results.append(
                    {
                        "slot": page["slot"],
                        "name": page["name"],
                        "page_id": page["page_id"],
                        "status": "error",
                        "error": redact_secrets(str(exc), self._secrets()),
                    }
                )
        return results

    def list_recent_comments(
        self,
        page_ref: str,
        *,
        post_limit: int = 10,
        comment_limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Fetch recent comments across a Page's published videos/posts (read-only)."""
        page = self._resolve_page(page_ref)
        posts_resp = self._graph_get(
            f"{page['page_id']}/published_posts",
            {
                "fields": "id,message,created_time,permalink_url",
                "limit": max(1, min(int(post_limit), 25)),
                "access_token": page["token"],
            },
        )
        comments_out: list[dict[str, Any]] = []
        cap = max(1, min(int(comment_limit), 50))
        for post in posts_resp.get("data", []):
            if len(comments_out) >= cap:
                break
            post_id = post.get("id")
            if not post_id:
                continue
            c_resp = self._graph_get(
                f"{post_id}/comments",
                {
                    "fields": "id,from,message,created_time,comment_count",
                    "order": "reverse_chronological",
                    "limit": min(10, cap - len(comments_out)),
                    "access_token": page["token"],
                },
            )
            for c in c_resp.get("data", []):
                comments_out.append(
                    {
                        "page_slot": page["slot"],
                        "page_name": page["name"],
                        "post_id": post_id,
                        "post_permalink": post.get("permalink_url"),
                        "comment_id": c.get("id"),
                        "author": (c.get("from") or {}).get("name"),
                        "message": c.get("message"),
                        "created_time": c.get("created_time"),
                        "reply_count": c.get("comment_count", 0),
                    }
                )
        return comments_out

    def reply_to_comment(self, page_ref: str, comment_id: str, message: str) -> dict[str, Any]:
        """Post a reply to a Facebook comment via Meta Graph API v27.0."""
        page = self._resolve_page(page_ref)
        msg = message.strip()
        if not msg:
            raise DirectAPIError("Reply message cannot be empty.")
        resp = self._graph_post(
            f"{comment_id.strip()}/comments",
            {"message": msg, "access_token": page["token"]},
        )
        return {
            "page_slot": page["slot"],
            "page_name": page["name"],
            "parent_comment_id": comment_id.strip(),
            "reply_id": resp.get("id"),
            "status": "posted",
        }

    def update_video_caption(
        self,
        page_ref: str,
        video_id: str,
        *,
        title: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Update a Facebook video or Reel title/description via Meta Graph API v27.0."""
        page = self._resolve_page(page_ref)
        payload: dict[str, Any] = {"access_token": page["token"]}
        updated_fields: list[str] = []
        if title is not None:
            payload["title"] = title
            updated_fields.append("title")
        if description is not None:
            payload["description"] = description
            updated_fields.append("description")
        if not updated_fields:
            raise DirectAPIError("Provide at least one field to update: title or description.")

        resp = self._graph_post(video_id.strip(), payload)
        return {
            "page_slot": page["slot"],
            "page_name": page["name"],
            "video_id": video_id.strip(),
            "updated_fields": updated_fields,
            "success": bool(resp.get("success", True)),
        }
