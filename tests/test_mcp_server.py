"""Unit tests for Facebook Automation remote MCP server (offline)."""

from __future__ import annotations

import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from mcp_server.github_bridge import GitHubBridge, GitHubBridgeError, redact_secrets

try:
    from starlette.testclient import TestClient

    from mcp_server.direct_api import FacebookDirectClient
    from mcp_server.server import build_http_app, create_server

    HAS_MCP = True
except ModuleNotFoundError:
    HAS_MCP = False

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestRedaction(unittest.TestCase):
    def test_redacts_meta_and_github_tokens(self) -> None:
        raw = (
            "EAABsbCS1iHgBO1234567890abcdef "
            "access_token=mysecretvalue123&fields=id "
            "ghp_abcdefghijklmnopqrstuvwxyz123456 "
            "Authorization: Bearer top-secret-bearer"
        )
        cleaned = redact_secrets(raw, ["top-secret-bearer"])
        self.assertNotIn("EAABsbCS1iHgBO1234567890abcdef", cleaned)
        self.assertNotIn("mysecretvalue123", cleaned)
        self.assertNotIn("ghp_abcdefghijklmnopqrstuvwxyz123456", cleaned)
        self.assertNotIn("top-secret-bearer", cleaned)


class TestGitHubBridge(unittest.TestCase):
    def test_read_json_and_text_fall_back_to_local_repo(self) -> None:
        bridge = GitHubBridge(token="", repository="RamX571/facebook-automation", repo_root=REPO_ROOT)
        self.assertFalse(bridge.configured)
        stats, src = bridge.read_json_file("state/page_stats.json")
        self.assertEqual(src, "local_repo")
        self.assertIn("pages", stats)

        inv, inv_src = bridge.read_text_file("state/page_inventory.md")
        self.assertEqual(inv_src, "local_repo")
        self.assertIn("BlinkShift", inv)

    def test_rejects_disallowed_workflow(self) -> None:
        bridge = GitHubBridge(token="ghp_test_token_1234567890", repo_root=REPO_ROOT)
        with self.assertRaises(GitHubBridgeError):
            bridge.dispatch_workflow("malicious.yml")

    def test_dispatch_blocks_concurrent_run(self) -> None:
        bridge = GitHubBridge(token="ghp_test_token_1234567890", repo_root=REPO_ROOT)
        bridge.has_active_run = MagicMock(  # type: ignore[method-assign]
            return_value={"id": 42, "run_number": 7, "status": "queued"}
        )
        res = bridge.dispatch_workflow("schedule_videos.yml", inputs={"dry_run": True})
        self.assertFalse(res["dispatched"])
        self.assertEqual(res["reason"], "already_running")

    def test_dispatch_succeeds_with_normalized_inputs(self) -> None:
        mock_session = MagicMock()
        list_resp = MagicMock(status_code=200)
        list_resp.json.return_value = {"workflow_runs": []}
        dispatch_resp = MagicMock(status_code=204)
        mock_session.request.side_effect = [list_resp, list_resp, list_resp, dispatch_resp]

        bridge = GitHubBridge(
            token="ghp_test_token_1234567890",
            repository="RamX571/facebook-automation",
            branch="main",
            repo_root=REPO_ROOT,
            session=mock_session,
        )
        res = bridge.dispatch_workflow(
            "schedule_videos.yml",
            inputs={"dry_run": True, "check_tokens": False},
        )
        self.assertTrue(res["dispatched"])
        self.assertEqual(res["inputs"], {"dry_run": "true", "check_tokens": "false"})


@unittest.skipUnless(HAS_MCP, "mcp package not installed")
class TestFacebookMCPServer(unittest.TestCase):
    def _make_server(self, *, token: str = "") -> tuple[object, GitHubBridge, FacebookDirectClient]:
        bridge = GitHubBridge(token=token, repo_root=REPO_ROOT)
        direct = FacebookDirectClient(repo_root=REPO_ROOT, env={})
        return create_server(bridge=bridge, direct=direct, repo_root=REPO_ROOT), bridge, direct

    def test_tools_and_resources_registered(self) -> None:
        mcp, _, _ = self._make_server()
        tools = asyncio.run(mcp.list_tools())
        names = {t.name for t in tools}
        expected_tools = {
            "get_automation_status",
            "list_pages",
            "get_page_stats",
            "list_scheduled_videos",
            "list_replied_comments",
            "list_workflow_runs",
            "get_workflow_run",
            "trigger_scheduler",
            "trigger_stats_collection",
            "trigger_comment_reply",
            "trigger_inspect_reels",
            "trigger_analyze_pages",
            "check_live_tokens",
            "list_live_comments",
            "reply_to_comment",
            "update_reel_caption",
        }
        self.assertTrue(expected_tools.issubset(names))

        resources = asyncio.run(mcp.list_resources())
        uris = {str(r.uri) for r in resources}
        self.assertIn("facebook://config/pages", uris)
        self.assertIn("facebook://state/page-stats", uris)
        self.assertIn("facebook://state/scheduled-log", uris)
        self.assertIn("facebook://state/replied-comments", uris)
        self.assertIn("facebook://state/inventory", uris)

    @staticmethod
    def _extract_text(result: object) -> str:
        content = getattr(result, "content", result)
        return content[0].text  # type: ignore[index]

    def test_status_pages_and_scheduled_videos(self) -> None:
        mcp, _, _ = self._make_server()
        status_out = asyncio.run(mcp.call_tool("get_automation_status", {}))
        status = json.loads(self._extract_text(status_out))
        self.assertEqual(status["repository"], "RamX571/facebook-automation")
        self.assertEqual(status["mode"], "local_state")

        pages_out = asyncio.run(mcp.call_tool("list_pages", {}))
        pages = json.loads(self._extract_text(pages_out))
        self.assertEqual(pages["count"], 5)

        sched_out = asyncio.run(mcp.call_tool("list_scheduled_videos", {"page_slot": "page1", "limit": 5}))
        sched = json.loads(self._extract_text(sched_out))
        self.assertLessEqual(sched["returned"], 5)

    def test_trigger_inspect_reels_validation(self) -> None:
        mcp, bridge, _ = self._make_server(token="ghp_test_token_1234567890")
        bridge.dispatch_workflow = MagicMock(  # type: ignore[method-assign]
            return_value={"dispatched": True, "workflow": "inspect_reels.yml"}
        )

        bad_action = asyncio.run(mcp.call_tool("trigger_inspect_reels", {"action": "drop_all"}))
        self.assertIn("Invalid action", self._extract_text(bad_action))

        bad_json = asyncio.run(mcp.call_tool("trigger_inspect_reels", {"action": "inspect", "updates_json": "[1,2]"}))
        self.assertIn("must be a JSON object", self._extract_text(bad_json))

        ok = asyncio.run(mcp.call_tool("trigger_inspect_reels", {"action": "inspect"}))
        self.assertTrue(json.loads(self._extract_text(ok))["dispatched"])

    def test_http_app_requires_auth_token_by_default(self) -> None:
        with self.assertRaises(RuntimeError):
            build_http_app(auth_token="", allow_unauthenticated=False)

    def test_http_health_and_auth_enforcement(self) -> None:
        bridge = GitHubBridge(token="", repo_root=REPO_ROOT)
        direct = FacebookDirectClient(repo_root=REPO_ROOT, env={})
        app = build_http_app(auth_token="fb-test-secret", bridge=bridge, direct=direct, repo_root=REPO_ROOT)
        with TestClient(app) as client:
            health = client.get("/health")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.json()["status"], "ok")
            self.assertEqual(health.json()["service"], "facebook-automation-mcp")

            unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
            self.assertEqual(unauth.status_code, 401)

            init_payload = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0.0"},
                },
            }
            ok = client.post(
                "/mcp",
                headers={
                    "Authorization": "Bearer fb-test-secret",
                    "Accept": "application/json, text/event-stream",
                },
                json=init_payload,
            )
            self.assertEqual(ok.status_code, 200)
            self.assertIn("facebook-automation", ok.text)

            api_key_ok = client.post(
                "/mcp",
                headers={
                    "X-API-Key": "fb-test-secret",
                    "Accept": "application/json, text/event-stream",
                },
                json=init_payload,
            )
            self.assertEqual(api_key_ok.status_code, 200)


if __name__ == "__main__":
    unittest.main()
