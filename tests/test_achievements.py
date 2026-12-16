"""成就与敏感信息模块的纯函数测试。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from snapask.achievements import ACHIEVEMENTS, achievement_progress  # noqa: E402
from snapask.privacy import redact_sensitive, sensitive_hits  # noqa: E402


class TestAchievements(unittest.TestCase):
    def test_all_have_progress_fields(self):
        self.assertEqual(len(ACHIEVEMENTS), 7)
        for key, title, _desc, cond, field, target in ACHIEVEMENTS:
            self.assertTrue(key and title and field)
            self.assertGreater(target, 0)
            self.assertTrue(callable(cond))

    def test_thresholds_are_long_term(self):
        thresholds = {k: (field, target) for k, _t, _d, _c, field, target in ACHIEVEMENTS}
        self.assertEqual(thresholds["capture_10"], ("captures", 100))
        self.assertEqual(thresholds["capture_100"], ("captures", 1000))
        self.assertEqual(thresholds["translate_50"], ("translates", 100))
        self.assertEqual(thresholds["export_10"], ("exports", 50))
        self.assertEqual(thresholds["pin_first"], ("pins", 20))
        self.assertEqual(thresholds["streak_7"], ("streak", 30))

    def test_unlock_boundaries(self):
        conds = {k: cond for k, _t, _d, cond, _f, _g in ACHIEVEMENTS}
        self.assertFalse(conds["capture_10"]({"captures": 99}))
        self.assertTrue(conds["capture_10"]({"captures": 100}))
        self.assertFalse(conds["streak_7"]({"streak": 29}))
        self.assertTrue(conds["streak_7"]({"streak": 30}))

    def test_progress_picks_nearest(self):
        data = {"captures": 8, "translates": 90, "unlocked": ["first_capture"]}
        n, total, nxt = achievement_progress(data)
        self.assertEqual((n, total), (1, 7))
        self.assertEqual(nxt, ("翻译官", 90, 100))

    def test_progress_all_done(self):
        data = {"unlocked": [k for k, *_ in ACHIEVEMENTS]}
        n, _total, nxt = achievement_progress(data)
        self.assertEqual(n, 7)
        self.assertIsNone(nxt)


class TestSensitive(unittest.TestCase):
    def test_hits(self):
        hits = sensitive_hits("手机 13800138000 邮箱 a@b.com key sk-abcdefghijklmnopqrstuv")
        self.assertEqual(sorted(set(hits)), ["API 密钥", "手机号", "邮箱"])

    def test_redact(self):
        out, hits = redact_sensitive("手机 13800138000 邮箱 a@b.com")
        self.assertNotIn("13800138000", out)
        self.assertNotIn("a@b.com", out)
        self.assertEqual(sorted(set(hits)), ["手机号", "邮箱"])

    def test_clean_text_unchanged(self):
        text = "这里没有问题"
        out, hits = redact_sensitive(text)
        self.assertEqual(out, text)
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
