import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import comment_reply_agent as agent  # noqa: E402
import page_cleanup  # noqa: E402
import scheduler  # noqa: E402


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload
        self.content = json.dumps(payload).encode("utf-8")
        self.text = json.dumps(payload)
        self.headers = {}

    def json(self):
        return self._payload


class PageCleanupTests(unittest.TestCase):
    def test_is_page_deleted_or_inaccessible(self):
        self.assertTrue(page_cleanup.is_page_deleted_or_inaccessible(803, None, "Alias missing"))
        self.assertTrue(page_cleanup.is_page_deleted_or_inaccessible(100, 33, "Object does not exist"))
        self.assertTrue(page_cleanup.is_page_deleted_or_inaccessible(190, 492, "User must be admin"))
        self.assertTrue(
            page_cleanup.is_page_deleted_or_inaccessible(
                190, None, "This Page access token belongs to a Page that is not accessible."
            )
        )
        # Non-deletion errors must return False
        self.assertFalse(page_cleanup.is_page_deleted_or_inaccessible(190, 460, "Password changed"))
        self.assertFalse(page_cleanup.is_page_deleted_or_inaccessible(4, None, "Application request limit reached"))
        self.assertFalse(page_cleanup.is_page_deleted_or_inaccessible(None, None, "timeout"))

    def test_purge_deleted_pages_data_wipes_all_four_state_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sched_path = root / "scheduled_log.json"
            rep_path = root / "replied_comments.json"
            hist_path = root / "stats_history.json"
            stats_path = root / "page_stats.json"

            sched_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "scheduled": [
                            {"drive_file_id": "d1", "page_slot": "page1", "page_id": "101"},
                            {"drive_file_id": "d2", "page_slot": "page2", "page_id": "102"},
                            {"drive_file_id": "d3", "page_slot": "other", "page_id": "102"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            rep_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "replied": {
                            "c1": {"page_slot": "page1", "reply": "keep"},
                            "c2": {"page_slot": "page2", "reply": "wipe"},
                        },
                        "first_comments": {
                            "v1": {"page_slot": "page1", "comment_preview": "keep"},
                            "v2": {"page_slot": "page2", "comment_preview": "wipe"},
                        },
                    }
                ),
                encoding="utf-8",
            )
            hist_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "points": [
                            {
                                "t": "2026-12-29T00:00:00Z",
                                "followers": 30,
                                "likes": 30,
                                "uploaded": 15,
                                "scheduled": 10,
                                "connected": 2,
                                "pages": {
                                    "page1": {"f": 10, "l": 10, "u": 5, "s": 4},
                                    "page2": {"f": 20, "l": 20, "u": 10, "s": 6},
                                },
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            stats_path.write_text(
                json.dumps(
                    {
                        "totals": {
                            "configured_pages": 2,
                            "connected_pages": 2,
                            "followers_count": 30,
                            "likes_count": 30,
                            "videos_uploaded": 15,
                            "videos_scheduled": 10,
                            "next_post_at": "2026-12-30T10:00:00Z",
                            "next_post_page": {"slot": "page2", "name": "Deleted"},
                        },
                        "pages": [
                            {
                                "slot": "page1",
                                "name": "Keep",
                                "page_id": "101",
                                "status": "ok",
                                "followers_count": 10,
                                "likes_count": 10,
                                "videos_uploaded": 5,
                                "videos_scheduled": 4,
                                "next_post_at": "2026-12-31T10:00:00Z",
                            },
                            {
                                "slot": "page2",
                                "name": "Deleted",
                                "page_id": "102",
                                "status": "ok",
                                "followers_count": 20,
                                "likes_count": 20,
                                "videos_uploaded": 10,
                                "videos_scheduled": 6,
                                "next_post_at": "2026-12-30T10:00:00Z",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )

            counts = page_cleanup.purge_deleted_pages_data(
                [{"slot": "page2", "page_id": "102"}],
                scheduled_log_path=sched_path,
                replied_log_path=rep_path,
                stats_history_path=hist_path,
                page_stats_path=stats_path,
            )
            self.assertEqual(counts["scheduled_removed"], 2)
            self.assertEqual(counts["replied_removed"], 1)
            self.assertEqual(counts["first_comments_removed"], 1)
            self.assertEqual(counts["history_entries_removed"], 1)
            self.assertEqual(counts["page_stats_removed"], 1)

            sched = json.loads(sched_path.read_text(encoding="utf-8"))
            self.assertEqual([r["drive_file_id"] for r in sched["scheduled"]], ["d1"])

            rep = json.loads(rep_path.read_text(encoding="utf-8"))
            self.assertEqual(list(rep["replied"].keys()), ["c1"])
            self.assertEqual(list(rep["first_comments"].keys()), ["v1"])

            hist = json.loads(hist_path.read_text(encoding="utf-8"))
            pt = hist["points"][0]
            self.assertEqual(list(pt["pages"].keys()), ["page1"])
            self.assertEqual(pt["followers"], 10)
            self.assertEqual(pt["uploaded"], 5)
            self.assertEqual(pt["scheduled"], 4)
            self.assertEqual(pt["connected"], 1)

            stats = json.loads(stats_path.read_text(encoding="utf-8"))
            self.assertEqual([p["slot"] for p in stats["pages"]], ["page1"])
            self.assertEqual(stats["totals"]["configured_pages"], 1)
            self.assertEqual(stats["totals"]["followers_count"], 10)
            self.assertEqual(stats["totals"]["next_post_page"]["slot"], "page1")

    def test_fetch_live_page_ids_handles_pagination_and_errors(self):
        class FakeSess:
            def get(self, url, params=None, timeout=30):
                if "after=p2" in url:
                    return FakeResponse(200, {"data": [{"id": "202"}]})
                return FakeResponse(
                    200,
                    {"data": [{"id": "101"}], "paging": {"next": "https://graph.facebook.com/v27.0/me/accounts?after=p2"}},
                )

        ids, err = page_cleanup.fetch_live_page_ids(FakeSess(), "https://graph.facebook.com/v27.0", "tok_secret_123456")
        self.assertIsNone(err)
        self.assertEqual(ids, {"101", "202"})

    def test_comment_agent_stop_scope_detects_deleted_page(self):
        self.assertEqual(
            agent._stop_scope(190, message="HTTP 400 (code=190): This Page access token belongs to a Page that is not accessible."),
            "deleted",
        )
        self.assertEqual(
            agent._stop_scope(190, subcode=492, message="Role required"),
            "deleted",
        )
        self.assertEqual(agent._stop_scope(190, subcode=460, message="Password changed"), "page")
        self.assertEqual(agent._stop_scope(368, None, "Policy block"), "global")

    def test_scheduler_run_per_page_queue_stops_and_purges_deleted_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "scheduled_log.json"
            state = {
                "version": 1,
                "scheduled": [
                    {"drive_file_id": "d_gone", "page_slot": "page1", "page_id": "101", "scheduled_publish_time": 1800000000},
                    {"drive_file_id": "d_keep", "page_slot": "page2", "page_id": "102", "scheduled_publish_time": 1800000000},
                ],
            }
            scheduler.save_state(state_path, state)
            pages = [
                scheduler.PageConfig(
                    slot="page1",
                    page_id_env="FB_PAGE_1_ID",
                    token_env="FB_PAGE_1_TOKEN",
                    page_id="101",
                    token="tok1",
                    name="Deleted Page",
                    enabled=True,
                    export_folder_id="folder1",
                    schedule_times=["05:00"],
                )
            ]
            meta = mock.MagicMock()
            meta.list_live_page_ids.return_value = (set(), None)
            drive = mock.MagicMock()
            with mock.patch.dict("os.environ", {"FB_USER_TOKEN": "user_tok_123456"}):
                rc = scheduler.run_per_page_queue(
                    cfg={"schedule_days_ahead": 7, "max_uploads_per_page_per_run": 4},
                    pages=pages,
                    drive=drive,
                    meta=meta,
                    state=state,
                    state_path=state_path,
                    tz_name="Asia/Kolkata",
                    dry_run=False,
                )

            self.assertEqual(rc, 0)
            drive.list_subfolders.assert_not_called()
            drive.download_to_file.assert_not_called()
            reloaded = scheduler.load_state(state_path)
            self.assertEqual([r["drive_file_id"] for r in reloaded["scheduled"]], ["d_keep"])


if __name__ == "__main__":
    unittest.main()
