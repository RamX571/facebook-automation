import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import scheduler  # noqa: E402


class SchedulerHelpersTest(unittest.TestCase):
    def setUp(self):
        self.pages = [
            scheduler.PageConfig(slot="page1", page_id_env="FB_PAGE_1_ID", token_env="FB_PAGE_1_TOKEN", page_id="101", token="tok1", name="Alpha Page"),
            scheduler.PageConfig(slot="page2", page_id_env="FB_PAGE_2_ID", token_env="FB_PAGE_2_TOKEN", page_id="102", token="tok2", name="Beta Page"),
            scheduler.PageConfig(slot="page3", page_id_env="FB_PAGE_3_ID", token_env="FB_PAGE_3_TOKEN", page_id="103", token="tok3", name="Gamma Page"),
        ]

    def test_parse_scheduled_time_iso_and_ist_naive(self):
        ts_iso = scheduler.parse_scheduled_time("2026-12-25T18:30:00+05:30")
        ts_naive = scheduler.parse_scheduled_time("2026-12-25 18:30", "Asia/Kolkata")
        ts_utc = scheduler.parse_scheduled_time("2026-12-25T13:00:00Z")
        self.assertEqual(ts_iso, ts_naive)
        self.assertEqual(ts_iso, ts_utc)
        self.assertEqual(scheduler.parse_scheduled_time(1800000000), 1800000000)
        with self.assertRaises(ValueError):
            scheduler.parse_scheduled_time("not-a-date")

    def test_validate_schedule_window_reel_and_video(self):
        now = 1_800_000_000
        self.assertEqual(scheduler.validate_schedule_window(now + 300, "reel", now)[0], "too_soon")
        self.assertEqual(scheduler.validate_schedule_window(now + 900, "reel", now)[0], "ok")
        self.assertEqual(scheduler.validate_schedule_window(now + 35 * 86400, "reel", now)[0], "too_far")
        self.assertEqual(scheduler.validate_schedule_window(now + 35 * 86400, "video", now)[0], "ok")
        self.assertEqual(scheduler.validate_schedule_window(now + 190 * 86400, "video", now)[0], "too_far")

    def test_resolve_target_pages(self):
        self.assertEqual(scheduler.resolve_target_pages("all", self.pages), ["page1", "page2", "page3"])
        self.assertEqual(scheduler.resolve_target_pages("page1, Beta Page, 103", self.pages), ["page1", "page2", "page3"])
        self.assertEqual(scheduler.resolve_target_pages(["page2", "page2", "page1"], self.pages), ["page2", "page1"])
        with self.assertRaises(ValueError):
            scheduler.resolve_target_pages("unknown_page", self.pages)

    def test_build_jobs_sidecar_precedence_and_csv(self):
        files = [
            {"id": "v1", "name": "clip1.mp4", "mimeType": "video/mp4"},
            {"id": "j1", "name": "clip1.json", "mimeType": "application/json"},
            {"id": "t1", "name": "clip1.jpg", "mimeType": "image/jpeg"},
            {"id": "v2", "name": "clip2.mp4", "mimeType": "video/mp4"},
            {"id": "v3", "name": "orphan.mp4", "mimeType": "video/mp4"},
        ]
        sidecar = {
            "j1": {
                "pages": ["page1", "page2"],
                "type": "reel",
                "title": "Sidecar Title",
                "description": "From JSON",
                "scheduled_time": "2026-12-25T18:30:00+05:30",
            }
        }
        csv_text = (
            "video_file,page,type,title,description,scheduled_time,thumbnail_file\n"
            "clip1.mp4,page3,video,CSV Ignored,Should lose to sidecar,2026-12-26 10:00,\n"
            "clip2.mp4,all,video,CSV Title,From CSV,2026-12-27 12:00,\n"
        )
        csv_rows = scheduler.parse_csv_metadata(csv_text)
        jobs, warnings = scheduler.build_jobs_from_drive_listing(files, sidecar, csv_rows, self.pages)

        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0].title, "Sidecar Title")
        self.assertEqual(jobs[0].thumbnail_file_id, "t1")
        self.assertEqual(jobs[0].page_slots, ["page1", "page2"])
        self.assertEqual(jobs[1].title, "CSV Title")
        self.assertEqual(jobs[1].page_slots, ["page1", "page2", "page3"])
        self.assertTrue(any("orphan.mp4" in w for w in warnings))

    def test_redact_secrets_and_error_classification(self):
        raw = "OAuth failed for EAABsbCS1iHgBO1234567890ABCDEF and custom_secret_value"
        redacted = scheduler.redact_secrets(raw, ["custom_secret_value"])
        self.assertNotIn("EAABsbCS1iHgBO1234567890ABCDEF", redacted)
        self.assertNotIn("custom_secret_value", redacted)
        self.assertEqual(scheduler.classify_meta_error(190), "token_invalid")
        self.assertEqual(scheduler.classify_meta_error(368), "policy_block")
        self.assertEqual(scheduler.classify_meta_error(80001), "rate_limit")
        self.assertEqual(scheduler.classify_meta_error(200), "permission_error")

    def test_state_persistence_and_deduplication(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "scheduled_log.json"
            state = scheduler.load_state(state_path)
            self.assertEqual(scheduler.scheduled_keys(state), set())
            state["scheduled"].append({"drive_file_id": "v1", "page_slot": "page1"})
            scheduler.save_state(state_path, state)

            reloaded = scheduler.load_state(state_path)
            self.assertEqual(scheduler.scheduled_keys(reloaded), {"v1:page1"})

    def test_allow_unconfigured_exits_zero(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            rc = scheduler.main(["--allow-unconfigured"])
            self.assertEqual(rc, 0)
            rc_tok = scheduler.main(["--check-tokens", "--allow-unconfigured"])
            self.assertEqual(rc_tok, 0)

    def test_config_example_loads_cleanly(self):
        cfg, pages = scheduler.load_config(scheduler.EXAMPLE_CONFIG_PATH)
        self.assertEqual(cfg["graph_api_version"], "v27.0")
        self.assertEqual(len(pages), 3)
        self.assertEqual([p.slot for p in pages], ["page1", "page2", "page3"])

    def test_active_pages_config_loads_five_pages(self):
        cfg, pages = scheduler.load_config(scheduler.DEFAULT_CONFIG_PATH)
        self.assertEqual(cfg["graph_api_version"], "v27.0")
        self.assertEqual(len(pages), 5)
        self.assertEqual([p.slot for p in pages], ["page1", "page2", "page3", "page4", "page5"])
        self.assertEqual(pages[0].name, "BlinkShift")
        self.assertEqual(pages[4].name, "Que Doc")


if __name__ == "__main__":
    unittest.main()
