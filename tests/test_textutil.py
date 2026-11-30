"""纯函数单元测试：python -m unittest discover -s tests -v"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402

from snapask.theme import C, F, S  # noqa: E402
from snapask.textutil import (  # noqa: E402
    friendly_http_error,
    image_to_data_url,
    is_blank,
    mostly_same,
    parse_json_loose,
)


class TestParseJsonLoose(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(parse_json_loose('{"a": 1}'), {"a": 1})

    def test_fenced(self):
        self.assertEqual(parse_json_loose('```json\n{"a": 2}\n```'), {"a": 2})

    def test_with_noise(self):
        self.assertEqual(parse_json_loose('好的：{"a": 3} 完毕'), {"a": 3})

    def test_invalid(self):
        self.assertEqual(parse_json_loose("不是 json"), {})


class _Resp:
    def __init__(self, code, payload=None, text=""):
        self.status_code = code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class TestFriendlyError(unittest.TestCase):
    def test_401_has_action(self):
        msg = friendly_http_error(_Resp(401, {"error": {"message": "bad key"}}))
        self.assertIn("API Key", msg)
        self.assertIn("重新填写", msg)

    def test_429_hint(self):
        msg = friendly_http_error(_Resp(429, {"error": {"message": "slow down"}}))
        self.assertIn("频繁", msg)

    def test_unknown_code(self):
        msg = friendly_http_error(_Resp(418, None, "teapot"))
        self.assertIn("418", msg)


class TestImageHelpers(unittest.TestCase):
    def test_data_url_prefix(self):
        url = image_to_data_url(Image.new("RGB", (8, 8), "#fff"))
        self.assertTrue(url.startswith("data:image/png;base64,"))

    def test_data_url_roundtrip_size(self):
        url = image_to_data_url(Image.new("RGB", (64, 32), "#3366ff"))
        self.assertGreater(len(url), 100)

    def test_is_blank(self):
        self.assertTrue(is_blank(Image.new("RGB", (40, 40), "#ffffff")))
        img = Image.new("RGB", (40, 40), "#ffffff")
        for x in range(0, 40, 4):
            img.putpixel((x, x), (0, 0, 0))
        self.assertFalse(is_blank(img))

    def test_mostly_same(self):
        a = Image.new("RGB", (32, 32), "#ffffff")
        b = Image.new("RGB", (32, 32), "#ffffff")
        self.assertTrue(mostly_same(a, b))
        c = Image.new("RGB", (32, 32), "#000000")
        self.assertFalse(mostly_same(a, c))


class TestScaleHelpers(unittest.TestCase):
    def test_s_positive(self):
        self.assertGreaterEqual(S(10), 1)

    def test_f_negative(self):
        self.assertLess(F(14), 0)

    def test_theme_keys(self):
        for key in ("window", "text", "accent", "dim", "dimmer"):
            self.assertIn(key, C)


if __name__ == "__main__":
    unittest.main()
