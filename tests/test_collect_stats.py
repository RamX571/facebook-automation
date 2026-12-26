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


if __name__ == "__main__":
    unittest.main()
