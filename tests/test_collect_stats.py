import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import collect_stats  # noqa: E402


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload
        self.content = json.dumps(payload).encode("utf-8")
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, routes):
        self.routes = routes

    def get(self, url, params=None, timeout=30):
        for key, resp in self.routes.items():
            if url == key:
                return resp
        return FakeResponse(404, {"error": {"code": 803, "message": f"Unexpected URL {url}"}})


class CollectStatsTests(unittest.TestCase):
    def test_redact_hides_tokens(self):
        secret = "EAABsbCS1iHgBO1234567890ABCDEF"
        out = collect_stats.redact(f"bad access_token={secret} raw={secret}", [secret])
        self.assertNotIn(secret, out)
        self.assertIn("[REDACTED]", out)

    def test_parse_meta_timestamp(self):
        self.assertEqual(collect_stats.parse_meta_timestamp(1798278000), 1798278000)
        self.assertEqual(collect_stats.parse_meta_timestamp("1798278000"), 1798278000)
        self.assertEqual(
            collect_stats.parse_meta_timestamp("2026-12-26T09:40:00Z"),
            1798278000,
        )
        self.assertIsNone(collect_stats.parse_meta_timestamp("not-a-date"))

    def test_collect_page_stats_ok_with_pagination(self):
        now_ts = 1798278000
        base = "https://graph.facebook.com/v27.0"
        page_cfg = {
            "slot": "page1",
            "name": "BlinkShift",
            "page_id": "1001",
            "page_id_env": "FB_PAGE_1_ID",
            "token_env": "FB_PAGE_1_TOKEN",
            "enabled": True,
            "schedule_times": ["05:00", "18:30"],
        }
        session = FakeSession(
            {
                f"{base}/1001": FakeResponse(
                    200,
                    {
                        "id": "1001",
                        "name": "BlinkShift",
                        "username": "blinkshiftusa",
                        "category": "Reel creator",
                        "link": "https://www.facebook.com/blinkshiftusa",
                        "followers_count": 42,
                        "fan_count": 38,
                    },
                ),
                f"{base}/1001/videos": FakeResponse(
                    200,
                    {
                        "data": [
                            {"id": "v1", "published": True},
                            {"id": "v2", "published": False},
                        ],
                        "paging": {"next": f"{base}/1001/videos?after=cursor1"},
                    },
                ),
                f"{base}/1001/videos?after=cursor1": FakeResponse(
                    200,
                    {"data": [{"id": "v3", "published": True}, {"id": "v1", "published": True}]},
                ),
                f"{base}/1001/scheduled_posts": FakeResponse(
                    200,
                    {
                        "data": [
                            {"id": "1001_1", "scheduled_publish_time": now_ts + 7200},
                            {"id": "1001_2", "scheduled_publish_time": now_ts + 3600},
                            {"id": "1001_3", "scheduled_publish_time": now_ts - 600},
                        ]
                    },
                ),
            }
        )
        with mock.patch.dict("os.environ", {"FB_PAGE_1_ID": "1001", "FB_PAGE_1_TOKEN": "tok_secret_123456"}):
            rec = collect_stats.collect_page_stats(session, base, page_cfg, ["tok_secret_123456"], now_ts)

        self.assertEqual(rec["status"], "ok")
        self.assertEqual(rec["followers_count"], 42)
        self.assertEqual(rec["likes_count"], 38)
        self.assertEqual(rec["videos_uploaded"], 2)  # v1 deduped, v2 unpublished excluded
        self.assertEqual(rec["videos_scheduled"], 3)
        self.assertEqual(rec["next_post_at"], collect_stats.unix_to_iso_utc(now_ts + 3600))
        self.assertEqual(rec["page_url"], "https://www.facebook.com/blinkshiftusa")

    def test_collect_page_stats_missing_credentials_returns_nulls(self):
        page_cfg = {
            "slot": "page4",
            "name": "Elena",
            "page_id": "2002",
            "public_profile_id": "61596983800399",
            "page_id_env": "FB_PAGE_4_ID",
            "token_env": "FB_PAGE_4_TOKEN",
            "enabled": True,
        }
        with mock.patch.dict("os.environ", {}, clear=True):
            rec = collect_stats.collect_page_stats(FakeSession({}), "https://graph.facebook.com/v27.0", page_cfg, [], 1798278000)

        self.assertEqual(rec["status"], "missing_credentials")
        self.assertIsNone(rec["followers_count"])
        self.assertIsNone(rec["likes_count"])
        self.assertIsNone(rec["videos_uploaded"])
        self.assertIsNone(rec["videos_scheduled"])
        self.assertIsNone(rec["next_post_at"])
        self.assertIn("61596983800399", rec["page_url"])

    def test_partial_failure_keeps_nulls_and_redacts(self):
        now_ts = 1798278000
        base = "https://graph.facebook.com/v27.0"
        secret_tok = "EAABsbCS1iHgBO_SECRET_TOKEN_XYZ"
        page_cfg = {
            "slot": "page2",
            "name": "FlipSide Frames",
            "page_id": "1002",
            "page_id_env": "FB_PAGE_2_ID",
            "token_env": "FB_PAGE_2_TOKEN",
            "enabled": True,
        }
        session = FakeSession(
            {
                f"{base}/1002": FakeResponse(200, {"id": "1002", "name": "FlipSide Frames", "followers_count": 5, "fan_count": 4}),
                f"{base}/1002/videos": FakeResponse(400, {"error": {"code": 200, "message": f"denied {secret_tok}"}}),
                f"{base}/1002/scheduled_posts": FakeResponse(200, {"data": []}),
            }
        )
        with mock.patch.dict("os.environ", {"FB_PAGE_2_ID": "1002", "FB_PAGE_2_TOKEN": secret_tok}):
            rec = collect_stats.collect_page_stats(session, base, page_cfg, [secret_tok], now_ts)

        self.assertEqual(rec["status"], "partial")
        self.assertEqual(rec["followers_count"], 5)
        self.assertIsNone(rec["videos_uploaded"])
        self.assertEqual(rec["videos_scheduled"], 0)
        self.assertNotIn(secret_tok, rec["error"])

    def test_build_stats_payload_totals_null_safe(self):
        now_ts = 1798278000
        pages = [
            {"slot": "page1", "name": "A", "status": "ok", "followers_count": None, "likes_count": None, "videos_uploaded": None, "videos_scheduled": None, "next_post_at": None},
            {"slot": "page2", "name": "B", "status": "ok", "followers_count": 10, "likes_count": 8, "videos_uploaded": 3, "videos_scheduled": 2, "next_post_at": collect_stats.unix_to_iso_utc(now_ts + 1800)},
        ]
        payload = collect_stats.build_stats_payload({"timezone": "Asia/Kolkata"}, pages, "v27.0", now_ts)
        self.assertEqual(payload["totals"]["configured_pages"], 2)
        self.assertEqual(payload["totals"]["connected_pages"], 2)
        self.assertEqual(payload["totals"]["followers_count"], 10)
        self.assertEqual(payload["totals"]["next_post_page"]["slot"], "page2")

        all_null = [
            {"slot": "page1", "name": "A", "status": "error", "followers_count": None, "likes_count": None, "videos_uploaded": None, "videos_scheduled": None, "next_post_at": None}
        ]
        p2 = collect_stats.build_stats_payload({}, all_null, "v27.0", now_ts)
        self.assertIsNone(p2["totals"]["followers_count"])
        self.assertIsNone(p2["totals"]["likes_count"])
        self.assertEqual(p2["totals"]["connected_pages"], 0)

    def test_allow_unconfigured_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "page_stats.json"
            with mock.patch.dict("os.environ", {}, clear=True):
                rc = collect_stats.main(["--allow-unconfigured", "--output", str(out)])
            self.assertEqual(rc, 0)
            self.assertFalse(out.exists())

    def test_is_page_deleted_or_inaccessible(self):
        self.assertTrue(
            collect_stats.is_page_deleted_or_inaccessible(
                {"code": 190, "subcode": None, "message": "This Page access token belongs to a Page that is not accessible."}
            )
        )
        self.assertTrue(
            collect_stats.is_page_deleted_or_inaccessible(
                {"code": 190, "subcode": 492, "message": "The user must be an administrator, editor, or moderator of the page."}
            )
        )
        self.assertTrue(
            collect_stats.is_page_deleted_or_inaccessible(
                {"code": 100, "subcode": 33, "message": "Unsupported get request. Object does not exist"}
            )
        )
        self.assertTrue(collect_stats.is_page_deleted_or_inaccessible({"code": 803, "subcode": None, "message": "Alias missing"}))
        # Transient or generic session errors must NOT remove Pages
        self.assertFalse(collect_stats.is_page_deleted_or_inaccessible({"code": 4, "subcode": None, "message": "Rate limit"}))
        self.assertFalse(collect_stats.is_page_deleted_or_inaccessible({"code": 190, "subcode": 460, "message": "Password changed"}))
        self.assertFalse(collect_stats.is_page_deleted_or_inaccessible({"code": None, "subcode": None, "message": "Connection reset"}))

    def test_collect_all_pages_auto_discovers_new_and_removes_deleted_via_user_token(self):
        now_ts = 1798278000
        base = "https://graph.facebook.com/v27.0"
        user_tok = "EAAB_USER_SUPER_SECRET_TOKEN_999"
        new_page_tok = "EAAB_NEW_PAGE_SECRET_TOKEN_888"
        cfg = {
            "timezone": "Asia/Kolkata",
            "pages": [
                {"slot": "page1", "name": "Keep Page", "page_id": "101", "page_id_env": "FB_PAGE_1_ID", "token_env": "FB_PAGE_1_TOKEN", "enabled": True, "schedule_times": ["05:00"]},
                {"slot": "page2", "name": "Deleted Page", "page_id": "102", "page_id_env": "FB_PAGE_2_ID", "token_env": "FB_PAGE_2_TOKEN", "enabled": True, "schedule_times": ["06:00"]},
            ],
        }
        session = FakeSession(
            {
                f"{base}/me/accounts": FakeResponse(
                    200,
                    {
                        "data": [
                            {"id": "101", "name": "Keep Page", "access_token": "tok_keep_123456"},
                        ],
                        "paging": {"next": f"{base}/me/accounts?after=page2"},
                    },
                ),
                f"{base}/me/accounts?after=page2": FakeResponse(
                    200,
                    {
                        "data": [
                            {"id": "999", "name": "Brand New Page", "access_token": new_page_tok},
                        ]
                    },
                ),
                f"{base}/101": FakeResponse(200, {"id": "101", "name": "Keep Page", "followers_count": 10, "fan_count": 9}),
                f"{base}/101/videos": FakeResponse(200, {"data": [{"id": "v1", "published": True}]}),
                f"{base}/101/scheduled_posts": FakeResponse(200, {"data": []}),
                f"{base}/999": FakeResponse(200, {"id": "999", "name": "Brand New Page", "followers_count": 50, "fan_count": 45}),
                f"{base}/999/videos": FakeResponse(200, {"data": []}),
                f"{base}/999/scheduled_posts": FakeResponse(200, {"data": [{"id": "999_1", "scheduled_publish_time": now_ts + 3600}]}),
            }
        )
        env = {"FB_USER_TOKEN": user_tok}
        records, removed, discovery = collect_stats.collect_all_pages(session, base, cfg, env, [user_tok], now_ts)

        self.assertEqual(discovery["mode"], "user_token")
        self.assertEqual(discovery["status"], "ok")
        self.assertEqual(discovery["discovered_count"], 1)
        self.assertEqual(discovery["removed_count"], 1)
        self.assertEqual([r["page_id"] for r in records], ["101", "999"])
        self.assertEqual(records[0]["slot"], "page1")
        self.assertFalse(records[0]["auto_discovered"])
        self.assertEqual(records[1]["slot"], "auto_999")
        self.assertTrue(records[1]["auto_discovered"])
        self.assertEqual(records[1]["followers_count"], 50)
        self.assertEqual(removed[0]["page_id"], "102")
        self.assertEqual(removed[0]["reason"], "not_in_account_access")
        dumped = json.dumps({"records": records, "removed": removed, "discovery": discovery})
        self.assertNotIn(user_tok, dumped)
        self.assertNotIn(new_page_tok, dumped)

    def test_collect_all_pages_fallback_prunes_inaccessible_pages_without_user_token(self):
        now_ts = 1798278000
        base = "https://graph.facebook.com/v27.0"
        cfg = {
            "pages": [
                {"slot": "page1", "name": "Gone Page", "page_id": "201", "page_id_env": "FB_PAGE_1_ID", "token_env": "FB_PAGE_1_TOKEN", "enabled": True},
                {"slot": "page2", "name": "Alive Page", "page_id": "202", "page_id_env": "FB_PAGE_2_ID", "token_env": "FB_PAGE_2_TOKEN", "enabled": True},
            ]
        }
        session = FakeSession(
            {
                f"{base}/201": FakeResponse(400, {"error": {"code": 190, "message": "This Page access token belongs to a Page that is not accessible."}}),
                f"{base}/202": FakeResponse(200, {"id": "202", "name": "Alive Page", "followers_count": 7, "fan_count": 7}),
                f"{base}/202/videos": FakeResponse(200, {"data": []}),
                f"{base}/202/scheduled_posts": FakeResponse(200, {"data": []}),
            }
        )
        env = {"FB_PAGE_1_ID": "201", "FB_PAGE_1_TOKEN": "tok1_secret_123456", "FB_PAGE_2_ID": "202", "FB_PAGE_2_TOKEN": "tok2_secret_123456"}
        records, removed, discovery = collect_stats.collect_all_pages(session, base, cfg, env, [], now_ts)

        self.assertEqual(discovery["mode"], "page_secrets")
        self.assertEqual([r["slot"] for r in records], ["page2"])
        self.assertEqual([r["slot"] for r in removed], ["page1"])
        self.assertEqual(removed[0]["reason"], "inaccessible_or_deleted")

    def test_main_exits_zero_when_all_pages_confirmed_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "pages.json"
            out_path = Path(tmp) / "page_stats.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "graph_api_version": "v27.0",
                        "timezone": "Asia/Kolkata",
                        "pages": [
                            {"slot": "page1", "name": "Deleted Page", "page_id": "301", "page_id_env": "FB_PAGE_1_ID", "token_env": "FB_PAGE_1_TOKEN", "enabled": True}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            fake_session = FakeSession(
                {
                    "https://graph.facebook.com/v27.0/301": FakeResponse(
                        400, {"error": {"code": 190, "message": "This Page access token belongs to a Page that is not accessible."}}
                    )
                }
            )
            fake_requests = mock.MagicMock()
            fake_requests.Session.return_value = fake_session
            with mock.patch.dict("os.environ", {"FB_PAGE_1_ID": "301", "FB_PAGE_1_TOKEN": "tok_secret_123456"}, clear=True):
                with mock.patch.dict(sys.modules, {"requests": fake_requests}):
                    rc = collect_stats.main(["--config", str(cfg_path), "--output", str(out_path)])

            self.assertEqual(rc, 0)
            payload = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["pages"], [])
            self.assertEqual(payload["totals"]["configured_pages"], 0)
            self.assertEqual(payload["totals"]["connected_pages"], 0)
            self.assertEqual(len(payload["removed_pages"]), 1)

    def test_collect_all_pages_me_accounts_error_falls_back_to_page_secrets(self):
        now_ts = 1798278000
        base = "https://graph.facebook.com/v27.0"
        cfg = {
            "pages": [
                {"slot": "page1", "name": "Alive Page", "page_id": "401", "page_id_env": "FB_PAGE_1_ID", "token_env": "FB_PAGE_1_TOKEN", "enabled": True}
            ]
        }
        session = FakeSession(
            {
                f"{base}/me/accounts": FakeResponse(400, {"error": {"code": 190, "subcode": 460, "message": "Session expired"}}),
                f"{base}/401": FakeResponse(200, {"id": "401", "name": "Alive Page", "followers_count": 3, "fan_count": 2}),
                f"{base}/401/videos": FakeResponse(200, {"data": []}),
                f"{base}/401/scheduled_posts": FakeResponse(200, {"data": []}),
            }
        )
        env = {"FB_USER_TOKEN": "expired_tok_123456", "FB_PAGE_1_ID": "401", "FB_PAGE_1_TOKEN": "page_tok_123456"}
        records, removed, discovery = collect_stats.collect_all_pages(session, base, cfg, env, [], now_ts)

        self.assertEqual(discovery["status"], "error")
        self.assertEqual([r["slot"] for r in records], ["page1"])
        self.assertEqual(removed, [])


if __name__ == "__main__":
    unittest.main()
