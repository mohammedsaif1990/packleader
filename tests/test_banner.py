"""Banner rendering and stream handling (Do 2)."""

import contextlib
import io
import os
import unittest
from unittest import mock

from packleader import banner


class _Cp1252Stream(io.StringIO):
    encoding = "cp1252"

    def isatty(self):
        return False


class _Utf8Stream(io.StringIO):
    encoding = "utf-8"

    def isatty(self):
        return False


class BannerRenderTest(unittest.TestCase):
    def test_t3_plain_render_layout(self):
        text = banner.render(colour=False, block=False)
        lines = text.splitlines()
        self.assertEqual(len(lines), 7)
        for row in lines[:5]:
            self.assertTrue(row.strip())
            self.assertTrue(set(row) <= set("# "))
        self.assertEqual(lines[5], "")
        self.assertIn("v0.0.10  plan. judge. build. prove.", lines[6])
        self.assertTrue(lines[0].startswith("  #### "))
        self.assertIn("v0.0.10  plan. judge. build. prove.", text)
        self.assertNotIn("\033", text)


class BannerShowTest(unittest.TestCase):
    def test_t4_show_stream_handling(self):
        stream = io.StringIO()
        banner.show(stream)
        plain = stream.getvalue()
        self.assertNotIn("\033", plain)
        narrow = _Cp1252Stream()
        banner.show(narrow)
        narrow_text = narrow.getvalue()
        self.assertIn("#", narrow_text)
        self.assertNotIn("█", narrow_text)
        wide = _Utf8Stream()
        banner.show(wide)
        wide_text = wide.getvalue()
        self.assertIn("█", wide_text)


if __name__ == "__main__":
    unittest.main()
