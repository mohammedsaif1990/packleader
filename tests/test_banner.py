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
        self.assertIn("v0.0.13  plan. judge. build. prove.", lines[6])
        self.assertTrue(lines[0].startswith("  #### "))
        self.assertIn("v0.0.13  plan. judge. build. prove.", text)
        self.assertNotIn("\033", text)


class BannerShowTest(unittest.TestCase):
    def test_t4_show_stream_handling(self):
        with mock.patch.dict(os.environ, clear=False):
            for _key in ("NO_COLOR", "FORCE_COLOR", "COLUMNS", "TERM"):
                os.environ.pop(_key, None)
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


class Bl11Test(unittest.TestCase):
    def test_bl11_t1_columns_from_stream(self):
        with mock.patch.dict(os.environ, clear=False):
            for _key in ("NO_COLOR", "FORCE_COLOR", "COLUMNS", "TERM"):
                os.environ.pop(_key, None)

            class _Fd7:
                def fileno(self):
                    return 7

            with mock.patch.object(banner.os, "get_terminal_size", return_value=os.terminal_size((123, 40))) as gts:
                self.assertEqual(banner._columns(_Fd7()), 123)
                gts.assert_called_with(7)
            with mock.patch.object(banner.os, "get_terminal_size", return_value=os.terminal_size((123, 40))):
                self.assertEqual(banner._columns(io.StringIO()), 80)
            os.environ["COLUMNS"] = "150"
            with mock.patch.object(banner.os, "get_terminal_size", return_value=os.terminal_size((123, 40))) as gts:
                self.assertEqual(banner._columns(_Fd7()), 150)
                gts.assert_not_called()
            os.environ["COLUMNS"] = "abc"
            with mock.patch.object(banner.os, "get_terminal_size", return_value=os.terminal_size((123, 40))) as gts:
                self.assertEqual(banner._columns(_Fd7()), 123)
                gts.assert_called_with(7)
            os.environ["COLUMNS"] = "0"
            with mock.patch.object(banner.os, "get_terminal_size", return_value=os.terminal_size((123, 40))) as gts:
                self.assertEqual(banner._columns(_Fd7()), 123)
                gts.assert_called_with(7)

    def test_bl11_t2_force_colour(self):
        with mock.patch.dict(os.environ, clear=False):
            for _key in ("NO_COLOR", "FORCE_COLOR", "COLUMNS", "TERM"):
                os.environ.pop(_key, None)
            os.environ["FORCE_COLOR"] = "1"
            self.assertTrue(banner.use_colour(io.StringIO()))
            forced = io.StringIO()
            banner.show(forced)
            self.assertIn("\033[", forced.getvalue())
            for value in ("0", " False ", "no", "off", ""):
                os.environ["FORCE_COLOR"] = value
                self.assertFalse(banner.use_colour(io.StringIO()), msg=value)
            os.environ["FORCE_COLOR"] = "1"
            os.environ["TERM"] = "dumb"
            self.assertTrue(banner.use_colour(io.StringIO()))

    def test_bl11_t3_no_color_wins(self):
        with mock.patch.dict(os.environ, clear=False):
            for _key in ("NO_COLOR", "FORCE_COLOR", "COLUMNS", "TERM"):
                os.environ.pop(_key, None)
            os.environ["NO_COLOR"] = "1"
            os.environ["FORCE_COLOR"] = "1"
            self.assertFalse(banner.use_colour(io.StringIO()))
            stream = io.StringIO()
            banner.show(stream)
            self.assertNotIn("\033", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
