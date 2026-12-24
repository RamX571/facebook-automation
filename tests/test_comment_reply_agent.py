import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import comment_reply_agent as agent


class CommentReplyAgentTests(unittest.TestCase):
    def test_spam_and_abuse_detection(self):
        self.assertEqual(agent.is_spam_or_abusive("Check https://spam.example now"), (True, "spam_pattern"))
        self.assertEqual(agent.is_spam_or_abusive("DM me on WhatsApp for crypto"), (True, "spam_pattern"))
        self.assertEqual(agent.is_spam_or_abusive("total scam fraud"), (True, "abusive"))
        self.assertEqual(agent.is_spam_or_abusive(""), (True, "empty"))
        self.assertEqual(agent.is_spam_or_abusive("Got it first try!"), (False, ""))
        self.assertEqual(agent.is_spam_or_abusive("Cube #8"), (False, ""))
        self.assertEqual(agent.is_spam_or_abusive("🔥🔥"), (False, ""))

    def test_intent_detection(self):
        self.assertEqual(agent.detect_intent("Cube 8"), "number_guess")
        self.assertEqual(agent.detect_intent("7"), "number_guess")
        self.assertEqual(agent.detect_intent("YES first try!"), "success")
        self.assertEqual(agent.detect_intent("Too hard, I missed it"), "challenge_miss")
        self.assertEqual(agent.detect_intent("How did you paint that drum?"), "question")
        self.assertEqual(agent.detect_intent("This is amazing!"), "praise")
        self.assertEqual(agent.detect_intent("So many childhood memories"), "nostalgia_agree")
        self.assertEqual(agent.detect_intent("🔥😍"), "emoji")

    def test_generate_english_reply_is_deterministic_and_page_aware(self):
        r1 = agent.generate_english_reply("page1", "First try!", "c1")
        r2 = agent.generate_english_reply("page1", "First try!", "c1")
        self.assertEqual(r1, r2)
        self.assertTrue(len(r1) > 10)
        # Ensure all 5 configured page slots return non-empty English replies
        for slot in ("page1", "page2", "page3", "page4", "page5"):
            reply = agent.generate_english_reply(slot, "Awesome video!", f"test_{slot}")
            self.assertTrue(len(reply) > 10)

    def test_redact_masks_meta_tokens(self):
        token = "EAABsbCS1iHgBO1234567890ABCDEF"
        out = agent.redact(f"error access_token={token} raw={token}", [token])
        self.assertNotIn(token, out)
        self.assertIn("[REDACTED]", out)


if __name__ == "__main__":
    unittest.main()
