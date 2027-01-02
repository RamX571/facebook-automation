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

    def test_active_pages_config_loads_six_pages(self):
        cfg, pages = scheduler.load_config(scheduler.DEFAULT_CONFIG_PATH)
        self.assertEqual(cfg["graph_api_version"], "v27.0")
        self.assertEqual(cfg["schedule_mode"], "queue")
        self.assertEqual(len(pages), 6)
        self.assertEqual([p.slot for p in pages], ["page1", "page2", "page3", "page4", "page5", "page6"])
        self.assertEqual(pages[0].name, "BlinkShift")
        self.assertEqual(pages[4].name, "Que Doc")
        self.assertEqual(pages[5].name, "NES Beats")
        self.assertEqual(pages[5].page_id, "1610582178794263")
        self.assertEqual(pages[5].export_folder_id, "1AZPe6U6sww5YqAO1WOnx3CgsMcW43Sm0")
        self.assertEqual(pages[5].schedule_times, ["01:00"])
        self.assertEqual([p.slot for p in pages if p.enabled], ["page6"])
        self.assertEqual(pages[0].start_from_video, 17)
        self.assertEqual(pages[1].start_from_video, 1)
        self.assertEqual(pages[2].start_from_video, 1)
        self.assertEqual(pages[3].start_from_video, 1)
        self.assertEqual(pages[4].start_from_video, 9)
        self.assertEqual(pages[5].start_from_video, 1)
        self.assertEqual(pages[3].default_type, "reel")
        self.assertEqual(pages[3].export_folder_id, "1aFVkjpRuDdj-B6Emm7pXnoSIkgEZ1afA")
        self.assertEqual(pages[3].schedule_times, ["06:30", "20:30"])
        self.assertEqual(pages[4].schedule_times, ["18:30"])

    def test_parse_markdown_metadata_h1_title_fallback(self):
        md = (
            "# Lion vs Buffalo — Who Wins?\n\n"
            "## Caption\n"
            "Lion vs Buffalo — Who Wins? #Wildlife #Reels\n\n"
            "## Pinned Comment\n"
            "Team Lion or Team Buffalo?\n"
        )
        parsed = scheduler.parse_markdown_metadata(md)
        self.assertEqual(parsed["title"], "Lion vs Buffalo — Who Wins?")
        self.assertIn("#Wildlife", parsed["description"])
        self.assertEqual(parsed["pinned_comment"], "Team Lion or Team Buffalo?")

    def test_resolve_missing_page_tokens_from_user_token(self):
        class FakeResp:
            status_code = 200
            content = b'{"data":[{"id":"1610582178794263","name":"NES Beats","access_token":"tok_dynamic_secret_123456"}]}'
            text = ""
            def json(self):
                return {"data": [{"id": "1610582178794263", "name": "NES Beats", "access_token": "tok_dynamic_secret_123456"}]}

        class FakeSess:
            def get(self, url, params=None, timeout=30):
                return FakeResp()

        pages = [
            scheduler.PageConfig(slot="page1", page_id_env="FB_PAGE_1_ID", token_env="FB_PAGE_1_TOKEN", page_id="101", enabled=False),
            scheduler.PageConfig(slot="page6", page_id_env="FB_PAGE_6_ID", token_env="FB_PAGE_6_TOKEN", page_id="1610582178794263", name="NES Beats", enabled=True),
        ]
        resolved = scheduler.resolve_missing_page_tokens_from_user_token(
            pages, "v27.0", "user_tok_secret_123456", session=FakeSess()
        )
        self.assertEqual(resolved[0].token, "")
        self.assertEqual(resolved[1].token, "tok_dynamic_secret_123456")

    def test_natural_sort_key(self):
        names = ["video_10", "video_2", "video_1", "video_20", "video_3"]
        self.assertEqual(
            sorted(names, key=scheduler.natural_sort_key),
            ["video_1", "video_2", "video_3", "video_10", "video_20"],
        )

    def test_parse_markdown_metadata_variants(self):
        p1_doc = (
            "## 2\\. Viral Title (Copy-Paste)\n\n"
            "```\nINSANE MODE: Track It!\n```\n\n"
            "## 3\\. Ready-to-Copy Caption\n\n"
            "```\nOnly 3% win!\n\n#eyetest #focus\n```\n\n"
            "## 4\\. Pinned First Comment\n\n"
            "```\nDid you get Cup #6?\n```\n"
            "*(Why this works: boosts replies.)*\n"
        )
        m1 = scheduler.parse_markdown_metadata(p1_doc)
        self.assertEqual(m1["title"], "INSANE MODE: Track It!")
        self.assertEqual(m1["description"], "Only 3% win!\n\n#eyetest #focus")
        self.assertEqual(m1["pinned_comment"], "Did you get Cup #6?")

        p2_v1_doc = (
            "### Title Asset\n\nThe Monopoly Banker Wasn't Cheating\n\n"
            "### Ready-to-Copy Social Caption\n\n```\nStory text here.\n```\n\n"
            "### 3-Tier USA Hashtag Matrix\n\n"
            "- Tier 1: `#nostalgia` `#childhood`\n- Tier 2: `#storytime` `#history`\n"
            "### Pinned First Comment (Engagement Seed)\n\n```\nWho flipped the board?\n```\n"
        )
        m2 = scheduler.parse_markdown_metadata(p2_v1_doc)
        self.assertEqual(m2["title"], "The Monopoly Banker Wasn't Cheating")
        self.assertIn("#nostalgia #childhood #storytime #history", m2["description"])
        self.assertEqual(m2["pinned_comment"], "Who flipped the board?")

        p2_v22_doc = (
            "## Plain-Text Titles (Ready to Copy)\n\n"
            "Primary Title: The Grasshopper Wasn't Lazy Alternative Title 1: Dark Truth\n\n"
            "## Ready-to-Copy Caption (Plain Text \\+ 6 Inline USA Hashtags)\n\n"
            "Fable caption here\\! \\#AesopsFables \\#StoryTimeUSA\n\n"
            "## Pinned First Comment (Plain Text)\n\nWhose side are you on?\n"
        )
        m3 = scheduler.parse_markdown_metadata(p2_v22_doc)
        self.assertEqual(m3["title"], "The Grasshopper Wasn't Lazy")
        self.assertEqual(m3["description"], "Fable caption here! #AesopsFables #StoryTimeUSA")
        self.assertEqual(m3["pinned_comment"], "Whose side are you on?")

        p3_v19_plain = (
            "PauseLock USA — Video 19 Upload Package (v3.0)\n\n"
            "Topic: F-22 Raptor Stealth Fighter Jet Wing-Lock\n\n"
            "1. Viral Title (Plain Text — Ready to Copy) "
            "Can You Lock This F-22 Raptor Stealth Jet at 100%? (99% Miss\\!)\n\n"
            "2. Copy-Box Caption (Plain Text with 6 Targeted USA Hashtags) "
            "STOP SCROLLING\\! Only 1% lock this jet\\!\n\n"
            "\\#PauseChallenge \\#F22Raptor \\#USAReels\n\n"
            "3. Pinned First Comment (Plain Text) "
            "How many tries did it take\\?\n\n"
            "4. USA SEO Keywords pause challenge, f22 raptor\n"
        )
        m4 = scheduler.parse_markdown_metadata(p3_v19_plain)
        self.assertEqual(m4["title"], "Can You Lock This F-22 Raptor Stealth Jet at 100%? (99% Miss!)")
        self.assertEqual(
            m4["description"],
            "STOP SCROLLING! Only 1% lock this jet!\n\n#PauseChallenge #F22Raptor #USAReels",
        )
        self.assertEqual(m4["pinned_comment"], "How many tries did it take?")

        p3_bold_multiline = (
            "**1. Viral Title (Plain Text)**\n"
            "Lock This Mustang at 100%!\n\n"
            "**2. Copy-Box Caption (Plain Text):**\n"
            "Classic muscle car test!\n"
            "#PauseChallenge #Mustang\n\n"
            "**3. Pinned First Comment (Plain Text)**\n"
            "First try or second?\n\n"
            "4. Peak USA Posting Times\n- 7:30 AM EST\n"
        )
        m5 = scheduler.parse_markdown_metadata(p3_bold_multiline)
        self.assertEqual(m5["title"], "Lock This Mustang at 100%!")
        self.assertEqual(m5["description"], "Classic muscle car test!\n#PauseChallenge #Mustang")
        self.assertEqual(m5["pinned_comment"], "First try or second?")

        p1_with_checklist = (
            "## Title\n\nTrack the Lime Core\n\n"
            "## Caption\n\nKeep your eyes locked!\n\n#BlinkShift #USA\n\n"
            "## Pinned Comment\n\nWhich prism?\n\n"
            "## Facebook Reels Upload Checklist\n\n1. Open Meta Business Suite...\n"
        )
        m6 = scheduler.parse_markdown_metadata(p1_with_checklist)
        self.assertEqual(m6["title"], "Track the Lime Core")
        self.assertEqual(m6["description"], "Keep your eyes locked!\n\n#BlinkShift #USA")
        self.assertEqual(m6["pinned_comment"], "Which prism?")

        p3_escaped_headings = (
            "\\#\\# Title\n\nPause the 1950s Tow Truck\n\n"
            "\\#\\# Caption\n\nTap right at 100% sync. \\#PauseChallenge \\#USA\n\n"
            "\\#\\# Pinned Comment\n\nHow many tries?\n\n"
            "Algorithm Note: Pinning a question boosts reach.\n"
        )
        m7 = scheduler.parse_markdown_metadata(p3_escaped_headings)
        self.assertEqual(m7["title"], "Pause the 1950s Tow Truck")
        self.assertEqual(m7["description"], "Tap right at 100% sync. #PauseChallenge #USA")
        self.assertEqual(m7["pinned_comment"], "How many tries?")

        p5_description_heading = (
            "## 3 High-CTR Title Options\n\n"
            "1. **Gas Geyser Syndrome? Real Cases! \\#shorts** *(Recommended)*\n\n"
            "## Description (Ready to Copy-Paste)\n\n"
            "Verified case summary.\n\n\\#shorts \\#hindifacts \\#healthfacts\n\n"
            "## Pinned Comment (Binary Engagement Poll)\n\n"
            "Gas or Electric?\n"
        )
        m8 = scheduler.parse_markdown_metadata(p5_description_heading)
        self.assertEqual(m8["title"], "Gas Geyser Syndrome? Real Cases!")
        self.assertEqual(m8["description"], "Verified case summary.\n\n#hindifacts #healthfacts")
        self.assertEqual(m8["pinned_comment"], "Gas or Electric?")

        p6_colon_metadata = (
            "# Crocodile vs Wildebeest — River Ambush! 🐊\n\n"
            "Title: Crocodile vs Wildebeest — Who Wins?\n\n"
            "Caption:\n"
            "A giant Nile crocodile explodes from the river!\n\n"
            "#WildCombat #CrocodileVsWildebeest\n\n"
            "Pinned comment:\n"
            "Next battle: Golden Eagle vs Snake 🦅🐍 — who should win?\n\n"
            "Schedule: 01:00 IST\n"
        )
        m9 = scheduler.parse_markdown_metadata(p6_colon_metadata)
        self.assertEqual(m9["title"], "Crocodile vs Wildebeest — Who Wins?")
        self.assertEqual(m9["description"], "A giant Nile crocodile explodes from the river!\n\n#WildCombat #CrocodileVsWildebeest")
        self.assertEqual(m9["pinned_comment"], "Next battle: Golden Eagle vs Snake 🦅🐍 — who should win?")
        self.assertEqual(m9["scheduled_time"], "01:00 IST")

    def test_select_video_and_thumbnail(self):
        folder_files = [
            {"id": "v_old", "name": "final_v3_2piece.mp4", "mimeType": "video/mp4"},
            {"id": "t1", "name": "thumbnail.png", "mimeType": "image/png"},
            {"id": "t2", "name": "thumbnail_v2.png", "mimeType": "image/png"},
            {"id": "m1", "name": "metadata.md", "mimeType": scheduler.GOOGLE_DOC_MIME},
        ]
        video, thumb, meta = scheduler.select_video_and_thumbnail(folder_files)
        self.assertEqual(video["id"], "v_old")
        self.assertEqual(thumb["id"], "t2")
        self.assertEqual(meta["id"], "m1")

        p2_files = [
            {"id": "v1", "name": "final.mp4", "mimeType": "video/mp4"},
            {"id": "c1", "name": "cover.png", "mimeType": "image/png"},
        ]
        video2, thumb2, meta2 = scheduler.select_video_and_thumbnail(p2_files)
        self.assertEqual(video2["id"], "v1")
        self.assertEqual(thumb2["id"], "c1")
        self.assertIsNone(meta2)

    def test_generate_next_slots_skips_past_and_booked(self):
        # 2026-12-22 07:30 IST = 2026-12-22 02:00 UTC
        now_ts = scheduler.parse_scheduled_time("2026-12-22T07:30:00+05:30")
        booked = [scheduler.parse_scheduled_time("2026-12-22T18:30:00+05:30")]
        slots = scheduler.generate_next_slots(
            ["05:00", "18:30"],
            booked,
            tz_name="Asia/Kolkata",
            now_ts=now_ts,
            days_ahead=3,
            max_slots=3,
        )
        local_slots = [scheduler.format_ist(ts, "Asia/Kolkata") for ts in slots]
        self.assertEqual(
            local_slots,
            [
                "2026-12-23T05:00:00+05:30",
                "2026-12-23T18:30:00+05:30",
                "2026-12-24T05:00:00+05:30",
            ],
        )

    def test_duplicate_detection_against_existing_fb_media(self):
        existing = [
            {
                "id": "9991",
                "source": "reel",
                "title": "INSANE MODE: Only 3% Track The Gold Ball On Their First Try",
                "description": "Only 3% of people track the gold ball without blinking!",
            },
            {
                "id": "9992",
                "source": "video",
                "title": "",
                "description": (
                    "We all grew up thinking Monopoly was just a fun way to bankrupt "
                    "our siblings on rainy weekends. Almost nobody knows it was actually invented in 1904."
                ),
            },
        ]
        # Matches by title even with emojis stripped
        hit1 = scheduler.is_duplicate_of_existing(
            "INSANE MODE: Only 3% Track The Gold Ball On Their First Try 👀🔥",
            "Different caption body",
            existing,
        )
        self.assertIsNotNone(hit1)
        self.assertEqual(hit1["id"], "9991")

        # Matches by caption prefix when title differs/missing
        hit2 = scheduler.is_duplicate_of_existing(
            "Completely New Title",
            "We all grew up thinking Monopoly was just a fun way to bankrupt our siblings on rainy weekends. Extra text #monopoly",
            existing,
        )
        self.assertIsNotNone(hit2)
        self.assertEqual(hit2["id"], "9992")

        # Non-matching video returns None
        miss = scheduler.is_duplicate_of_existing(
            "Can You Pause This Vintage 1940s Gas Pump At 100% Alignment?",
            "99% of people miss this classic 1940s American gas pump by a split second!",
            existing,
        )
        self.assertIsNone(miss)


if __name__ == "__main__":
    unittest.main()
