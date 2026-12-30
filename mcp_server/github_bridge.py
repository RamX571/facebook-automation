"""GitHub Actions & repository-state bridge for Facebook Automation MCP.

Allows the MCP server to read configs/stats/scheduled logs/comment history and
dispatch any Facebook automation workflow using only GITHUB_TOKEN without exposing
Meta Page tokens or Google Drive Service Account keys.
Falls back to reading local repository files when GitHub credentials are absent.
"""

from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

DEFAULT_REPO = "RamX571/facebook-automation"
DEFAULT_BRANCH = "main"
GITHUB_API_BASE = "https://api.github.com"

ALLOWED_WORKFLOWS = {
    "schedule_videos.yml",
    "collect_stats.yml",
    "comment_reply.yml",
    "inspect_reels.yml",
    "analyze_pages.yml",
}


def redact_secrets(text: str, extra_secrets: list[str] | None = None) -> str:
    """Mask Meta tokens, GitHub tokens, and credentials before returning output."""
    cleaned = str(text or "")
    for secret in extra_secrets or []:
        if secret and len(secret) >= 8:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = re.sub(r"EAA[A-Za-z0-9_-]{12,}", "EAA...[REDACTED]", cleaned)
    cleaned = re.sub(r"(access_token=)[^&\s\"']+", r"\1[REDACTED]", cleaned)
    cleaned = re.sub(r"gh[pousr]_[A-Za-z0-9_]{16,}", "[REDACTED_GH_TOKEN]", cleaned)
    cleaned = re.sub(r"github_pat_[A-Za-z0-9_]{20,}", "[REDACTED_GH_TOKEN]", cleaned)
    cleaned = re.sub(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", r"\1[REDACTED]", cleaned, flags=re.IGNORECASE)
    return cleaned


class GitHubBridgeError(RuntimeError):
    """Error raised when a GitHub API operation fails."""


class GitHubBridge:
    """Client for reading repo state and dispatching Facebook automation workflows."""

    def __init__(
        self,
        *,
        token: str | None = None,
        repository: str | None = None,
        branch: str | None = None,
        repo_root: Path | None = None,
        session: requests.Session | None = None,
    ) -> None:
        self.token = (token if token is not None else os.environ.get("GITHUB_TOKEN", "")).strip()
        self.repository = (
            repository
            if repository is not None
            else os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO)
        ).strip()
        self.branch = (
            branch if branch is not None else os.environ.get("GITHUB_BRANCH", DEFAULT_BRANCH)
        ).strip()
        self.repo_root = repo_root or Path(__file__).resolve().parent.parent
        self._session = session or requests.Session()

    @property
    def configured(self) -> bool:
        return bool(self.token and "/" in self.repository)

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "facebook-automation-mcp/1.0",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _secrets(self) -> list[str]:
        return [self.token] if self.token else []

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        expected_statuses: tuple[int, ...] = (200,),
        timeout: int = 20,
    ) -> requests.Response:
        url = f"{GITHUB_API_BASE}{path}"
        try:
            resp = self._session.request(
                method,
                url,
                headers=self._headers(),
                params=params,
                json=json_body,
                timeout=timeout,
            )
        except Exception as exc:
            raise GitHubBridgeError(
                f"GitHub API request failed: {redact_secrets(str(exc), self._secrets())}"
            ) from None

        if resp.status_code not in expected_statuses:
            detail = ""
            try:
                body = resp.json()
                detail = str(body.get("message") or body)
            except Exception:
                detail = resp.text[:400]
            raise GitHubBridgeError(
                f"GitHub API HTTP {resp.status_code} on {method} {path}: "
                f"{redact_secrets(detail, self._secrets())}"
            )
        return resp

    def read_text_file(self, relative_path: str, *, default: str = "") -> tuple[str, str]:
        """Read UTF-8 file from GitHub Contents API when configured, else local checkout."""
        rel = relative_path.lstrip("/")
        if self.configured:
            encoded = "/".join(quote(part, safe="") for part in rel.split("/"))
            try:
                resp = self._request(
                    "GET",
                    f"/repos/{self.repository}/contents/{encoded}",
                    params={"ref": self.branch},
                )
                payload = resp.json()
                content_b64 = payload.get("content", "")
                if content_b64:
                    raw = base64.b64decode(content_b64).decode("utf-8")
                    return raw, f"github:{self.repository}@{self.branch}"
            except GitHubBridgeError:
                local_path = self.repo_root / rel
                if not local_path.exists():
                    raise

        local_path = self.repo_root / rel
        if local_path.exists():
            return local_path.read_text(encoding="utf-8"), "local_repo"
        return default, "missing"

    def read_json_file(self, relative_path: str, *, default: Any = None) -> tuple[Any, str]:
        """Read JSON file from GitHub Contents API when configured, else local checkout."""
        text, src = self.read_text_file(relative_path, default="")
        if src == "missing" or not text.strip():
            return default, src
        return json.loads(text), src

    def list_workflow_runs(
        self,
        workflow_file: str = "",
        *,
        limit: int = 10,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        """List recent GitHub Actions runs across all workflows or a single workflow file."""
        if not self.configured:
            raise GitHubBridgeError(
                "GITHUB_TOKEN is not configured. Set GITHUB_TOKEN (with actions:read/write) "
                "to query GitHub Actions runs."
            )
        per_page = max(1, min(int(limit), 50))
        params: dict[str, Any] = {"per_page": per_page}
        if status:
            params["status"] = status.strip()

        wf_clean = workflow_file.strip()
        if wf_clean:
            if wf_clean not in ALLOWED_WORKFLOWS:
                raise GitHubBridgeError(
                    f"Unsupported workflow '{wf_clean}'. Allowed: {sorted(ALLOWED_WORKFLOWS)}"
                )
            path = f"/repos/{self.repository}/actions/workflows/{quote(wf_clean, safe='')}/runs"
        else:
            path = f"/repos/{self.repository}/actions/runs"

        resp = self._request("GET", path, params=params)
        data = resp.json()
        return [
            {
                "id": run.get("id"),
                "run_number": run.get("run_number"),
                "name": run.get("name"),
                "event": run.get("event"),
                "status": run.get("status"),
                "conclusion": run.get("conclusion"),
                "head_branch": run.get("head_branch"),
                "created_at": run.get("created_at"),
                "updated_at": run.get("updated_at"),
                "html_url": run.get("html_url"),
            }
            for run in data.get("workflow_runs", [])[:per_page]
        ]

    def get_workflow_run(self, run_id: int) -> dict[str, Any]:
        """Get status and job details for a specific GitHub Actions run."""
        if not self.configured:
            raise GitHubBridgeError("GITHUB_TOKEN is not configured.")
        run = self._request("GET", f"/repos/{self.repository}/actions/runs/{int(run_id)}").json()
        jobs_payload = self._request(
            "GET",
            f"/repos/{self.repository}/actions/runs/{int(run_id)}/jobs",
            params={"per_page": 30},
        ).json()
        jobs = [
            {
                "id": job.get("id"),
                "name": job.get("name"),
                "status": job.get("status"),
                "conclusion": job.get("conclusion"),
                "started_at": job.get("started_at"),
                "completed_at": job.get("completed_at"),
                "steps": [
                    {
                        "name": step.get("name"),
                        "status": step.get("status"),
                        "conclusion": step.get("conclusion"),
                    }
                    for step in job.get("steps", [])
                ],
            }
            for job in jobs_payload.get("jobs", [])
        ]
        return {
            "id": run.get("id"),
            "run_number": run.get("run_number"),
            "name": run.get("name"),
            "event": run.get("event"),
            "status": run.get("status"),
            "conclusion": run.get("conclusion"),
            "head_branch": run.get("head_branch"),
            "created_at": run.get("created_at"),
            "updated_at": run.get("updated_at"),
            "html_url": run.get("html_url"),
            "jobs": jobs,
        }

    def has_active_run(self, workflow_file: str) -> dict[str, Any] | None:
        for state in ("in_progress", "queued", "waiting"):
            runs = self.list_workflow_runs(workflow_file, limit=3, status=state)
            if runs:
                return runs[0]
        return None

    def dispatch_workflow(
        self,
        workflow_file: str,
        *,
        inputs: dict[str, Any] | None = None,
        allow_concurrent: bool = False,
    ) -> dict[str, Any]:
        """Trigger workflow_dispatch for an allowlisted Facebook automation workflow."""
        if workflow_file not in ALLOWED_WORKFLOWS:
            raise GitHubBridgeError(
                f"Unsupported workflow '{workflow_file}'. Allowed: {sorted(ALLOWED_WORKFLOWS)}"
            )
        if not self.configured:
            raise GitHubBridgeError(
                "GITHUB_TOKEN is not configured. Set GITHUB_TOKEN (with actions:write) "
                "to trigger GitHub Actions workflows."
            )
        if not allow_concurrent:
            active = self.has_active_run(workflow_file)
            if active:
                return {
                    "dispatched": False,
                    "reason": "already_running",
                    "message": (
                        f"Workflow '{workflow_file}' already has an active run "
                        f"(#{active.get('run_number')}, status={active.get('status')}). "
                        "Wait for it to finish or pass allow_concurrent=true."
                    ),
                    "active_run": active,
                }

        normalized_inputs: dict[str, str] = {}
        for key, value in (inputs or {}).items():
            if value is None:
                continue
            if isinstance(value, bool):
                normalized_inputs[key] = "true" if value else "false"
            else:
                normalized_inputs[key] = str(value)

        self._request(
            "POST",
            f"/repos/{self.repository}/actions/workflows/{quote(workflow_file, safe='')}/dispatches",
            json_body={"ref": self.branch, "inputs": normalized_inputs},
            expected_statuses=(204,),
        )
        return {
            "dispatched": True,
            "repository": self.repository,
            "workflow": workflow_file,
            "ref": self.branch,
            "inputs": normalized_inputs,
            "actions_url": f"https://github.com/{self.repository}/actions/workflows/{workflow_file}",
        }
