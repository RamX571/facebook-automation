import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_dashboard_data as bdd  # noqa: E402


class BuildDashboardDataTests(unittest.TestCase):
    def test_clean_display_text_strips_markdown(self):
        self.assertEqual(
            bdd.clean_display_text("`Can You Lock This *Truck*?`"),
            "Can You Lock This Truck?",
        )
        self.assertTrue(bdd.clean_display_text("a" * 50, max_len=12).endswith("\u2026"))

    def test_build_all_sanitizes_private_fields_and_merges_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "pages.json"
            stats = root / "page_stats.json"
            history = root / "stats_history.json"
            sched = root / "scheduled_log.json"
            replied = root / "replied_comments.json"
            out_dir = root / "docs" / "data"

            cfg.write_text(
                json.dumps(
                    {
                        "timezone": "Asia/Kolkata",
                        "graph_api_version": "v27.0",
                        "pages": [
                            {
                                "slot": "page1",
                                "name": "BlinkShift",
                                "page_id": "1559",
                                "token_env": "FB_PAGE_1_TOKEN",
                                "export_folder_id": "SECRET_DRIVE_FOLDER_ID",
                                "parent_folder_id": "SECRET_PARENT_ID",
                                "enabled": True,
                                "schedule_times": ["05:00", "18:30"],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            stats.write_text(
                json.dumps(
                    {
                        "generated_at": "2026-12-27T06:00:00Z",
                        "totals": {
                            "configured_pages": 1,
                            "connected_pages": 1,
                            "followers_count": 12,
                            "likes_count": 10,
                            "videos_uploaded": 5,
                            "videos_scheduled": 4,
                        },
                        "pages": [
                            {
                                "slot": "page1",
                                "name": "BlinkShift",
                                "followers_count": 12,
                                "likes_count": 10,
                                "videos_uploaded": 5,
                                "videos_scheduled": 4,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            history.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "points": [
                            {
                                "t": "2026-12-26T12:00:00Z",
                                "followers": 8,
                                "likes": 7,
                                "uploaded": 3,
                                "scheduled": 6,
                                "connected": 1,
                                "pages": {"page1": {"f": 8, "l": 7, "u": 3, "s": 6}},
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            sched.write_text(
                json.dumps(
                    {
                        "scheduled": [
                            {
                                "drive_file_id": "SECRET_DRIVE_FILE_ID",
                                "file_name": "final.mp4",
                                "subfolder_name": "video_1",
                                "page_slot": "page1",
                                "video_type": "reel",
                                "fb_video_id": "999",
                                "title": "`Test Reel`",
                                "scheduled_publish_time": 1800000000,
                                "scheduled_time_local": "2027-01-15T18:30:00+05:30",
                                "thumbnail_status": "uploaded",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            replied.write_text(
                json.dumps(
                    {
                        "replied": {
                            "COMMENTER_ID_123": {
                                "page_slot": "page1",
                                "object_id": "OBJ_1",
                                "reply": "Great guess!",
                                "replied_at": "2026-12-26T10:00:00Z",
                            }
                        },
                        "first_comments": {
                            "POST_ID_1": {
                                "page_slot": "page1",
                                "posted_at": "2026-12-26T09:00:00Z",
                                "comment_preview": "Drop your pick!",
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )

            summary = bdd.build_all(cfg, stats, history, sched, replied, out_dir, now_ts=1798350000)
            self.assertEqual(summary["history_points"], 2)
            self.assertEqual(summary["upcoming"], 1)
            self.assertEqual(summary["replies"], 1)
            self.assertEqual(summary["first_comments"], 1)

            feed_raw = (out_dir / "dashboard_feed.json").read_text(encoding="utf-8")
            self.assertNotIn("SECRET_DRIVE_FOLDER_ID", feed_raw)
            self.assertNotIn("SECRET_PARENT_ID", feed_raw)
            self.assertNotIn("SECRET_DRIVE_FILE_ID", feed_raw)
            self.assertNotIn("FB_PAGE_1_TOKEN", feed_raw)
            self.assertNotIn("COMMENTER_ID_123", feed_raw)

            feed = json.loads(feed_raw)
            self.assertEqual(feed["queue"][0]["title"], "Test Reel")
            self.assertEqual(feed["engagement"]["by_page"]["page1"]["replies"], 1)

            hist = json.loads((out_dir / "stats_history.json").read_text(encoding="utf-8"))
            self.assertEqual(len(hist["points"]), 2)
            self.assertEqual(hist["points"][0]["t"], "2026-12-26T12:00:00Z")
            self.assertEqual(hist["points"][1]["t"], "2026-12-27T06:00:00Z")

    def test_build_all_excludes_deleted_and_includes_auto_discovered_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "pages.json"
            stats = root / "page_stats.json"
            history = root / "stats_history.json"
            sched = root / "scheduled_log.json"
            replied = root / "replied_comments.json"
            out_dir = root / "docs" / "data"

            cfg.write_text(
                json.dumps(
                    {
                        "timezone": "Asia/Kolkata",
                        "graph_api_version": "v27.0",
                        "pages": [
                            {"slot": "page1", "name": "Keep", "page_id": "101", "enabled": True, "schedule_times": ["05:00"]},
                            {"slot": "page2", "name": "Deleted", "page_id": "102", "enabled": True, "schedule_times": ["06:00"]},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            stats.write_text(
                json.dumps(
                    {
                        "generated_at": "2026-12-30T06:00:00Z",
                        "discovery": {"mode": "user_token", "status": "ok", "discovered_count": 1, "removed_count": 1},
                        "totals": {"configured_pages": 2, "connected_pages": 2, "followers_count": 20, "likes_count": 20, "videos_uploaded": 2, "videos_scheduled": 1},
                        "pages": [
                            {"slot": "page1", "name": "Keep", "page_id": "101", "enabled": True, "status": "ok"},
                            {"slot": "auto_999", "name": "New Page", "page_id": "999", "enabled": True, "auto_discovered": True, "status": "ok", "page_url": "https://www.facebook.com/999"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            history.write_text(json.dumps({"schema_version": 1, "points": []}), encoding="utf-8")
            sched.write_text(
                json.dumps(
                    {
                        "scheduled": [
                            {"page_slot": "page1", "title": "Keep Reel", "scheduled_publish_time": 1800000000, "thumbnail_status": "uploaded"},
                            {"page_slot": "page2", "title": "Ghost Reel", "scheduled_publish_time": 1800000600, "thumbnail_status": "uploaded"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            replied.write_text(
                json.dumps(
                    {
                        "replied": {
                            "c1": {"page_slot": "page1", "reply": "Kept", "replied_at": "2026-12-30T05:00:00Z"},
                            "c2": {"page_slot": "page2", "reply": "Ghost", "replied_at": "2026-12-30T05:10:00Z"},
                        },
                        "first_comments": {},
                    }
                ),
                encoding="utf-8",
            )

            bdd.build_all(cfg, stats, history, sched, replied, out_dir, now_ts=1798350000)
            feed = json.loads((out_dir / "dashboard_feed.json").read_text(encoding="utf-8"))
            self.assertEqual([p["slot"] for p in feed["pages_meta"]], ["page1", "auto_999"])
            self.assertTrue(feed["pages_meta"][1]["auto_discovered"])
            self.assertEqual([q["slot"] for q in feed["queue"]], ["page1"])
            self.assertEqual(feed["queue_summary"]["total_logged"], 1)
            self.assertEqual(feed["engagement"]["replies_total"], 1)
            self.assertEqual(list(feed["engagement"]["by_page"].keys()), ["page1"])
            self.assertEqual(feed["discovery"]["discovered_count"], 1)


if __name__ == "__main__":
    unittest.main()
