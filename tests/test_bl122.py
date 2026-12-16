"""Retry a refused Windows file replace for a moment (BL-122)."""

import json
import os
import unittest
from pathlib import Path
from unittest import mock

from packleader import fsreplace
from packleader import rules
from packleader.pipeline import state
from tests.support import temp_dir


def _flaky(times):
    real = os.replace
    count = {"n": 0}

    def fake(src, dst):
        if count["n"] < times:
            count["n"] += 1
            raise PermissionError(13, "Access is denied")
        return real(src, dst)

    return fake


class T1RetriesThenSucceedsTest(unittest.TestCase):
    def test_bl122_t1_retries_then_succeeds(self):
        with temp_dir(prefix="pl-test-bl122-t1-") as tmp:
            src = os.path.join(tmp, "a.txt")
            dst = os.path.join(tmp, "b.txt")
            Path(src).write_text("new", encoding="utf-8", newline="\n")
            Path(dst).write_text("old", encoding="utf-8", newline="\n")
            with mock.patch(
                "packleader.fsreplace.os.replace",
                side_effect=_flaky(2),
            ) as replace_mock:
                with mock.patch(
                    "packleader.fsreplace.time.sleep"
                ) as sleep_mock:
                    fsreplace.replace(src, dst)
            self.assertEqual(
                Path(dst).read_text(encoding="utf-8"), "new"
            )
            self.assertFalse(os.path.exists(src))
            self.assertEqual(replace_mock.call_count, 3)
            self.assertEqual(sleep_mock.call_count, 2)
            for call in sleep_mock.call_args_list:
                self.assertEqual(call, mock.call(fsreplace.PAUSE_S))


class T2GivesUpAfterAllTriesTest(unittest.TestCase):
    def test_bl122_t2_gives_up_after_all_tries(self):
        with temp_dir(prefix="pl-test-bl122-t2-") as tmp:
            src = os.path.join(tmp, "a.txt")
            dst = os.path.join(tmp, "b.txt")
            Path(src).write_text("new", encoding="utf-8", newline="\n")
            Path(dst).write_text("old", encoding="utf-8", newline="\n")
            with mock.patch(
                "packleader.fsreplace.os.replace",
                side_effect=_flaky(100),
            ) as replace_mock:
                with mock.patch(
                    "packleader.fsreplace.time.sleep"
                ) as sleep_mock:
                    with self.assertRaises(PermissionError):
                        fsreplace.replace(src, dst)
            self.assertEqual(replace_mock.call_count, fsreplace.TRIES)
            self.assertEqual(
                sleep_mock.call_count, fsreplace.TRIES - 1
            )
            self.assertEqual(
                Path(dst).read_text(encoding="utf-8"), "old"
            )


class T3OtherErrorsAreNotRetriedTest(unittest.TestCase):
    def test_bl122_t3_other_errors_are_not_retried(self):
        with temp_dir(prefix="pl-test-bl122-t3-") as tmp:
            missing = os.path.join(tmp, "missing.txt")
            dst = os.path.join(tmp, "b.txt")
            Path(dst).write_text("old", encoding="utf-8", newline="\n")
            with mock.patch(
                "packleader.fsreplace.time.sleep"
            ) as sleep_mock:
                with self.assertRaises(FileNotFoundError):
                    fsreplace.replace(missing, dst)
            sleep_mock.assert_not_called()


class T4StateSaveSurvivesOneRefusalTest(unittest.TestCase):
    def test_bl122_t4_state_save_survives_one_refusal(self):
        with temp_dir(prefix="pl-test-bl122-t4-") as tmp:
            batch = os.path.join(tmp, "batch")
            os.mkdir(batch)
            with mock.patch(
                "packleader.fsreplace.os.replace",
                side_effect=_flaky(1),
            ):
                with mock.patch("packleader.fsreplace.time.sleep"):
                    state.save(batch, {"members": {}})
            text = Path(os.path.join(batch, "state.json")).read_text(
                encoding="utf-8"
            )
            self.assertIn("members", text)
            self.assertEqual(json.loads(text), {"members": {}})


class T5HookRegistrationSurvivesOneRefusalTest(unittest.TestCase):
    def test_bl122_t5_hook_registration_survives_one_refusal(self):
        with temp_dir(prefix="pl-test-bl122-t5-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            with mock.patch("pathlib.Path.home", return_value=home):
                with mock.patch(
                    "packleader.fsreplace.os.replace",
                    side_effect=_flaky(1),
                ):
                    with mock.patch(
                        "packleader.fsreplace.time.sleep"
                    ):
                        self.assertEqual(rules.ensure_hook(), "added")
            settings = home / ".claude" / "settings.json"
            data = json.loads(settings.read_text(encoding="utf-8"))
            commands = []
            for item in data["hooks"]["SessionStart"]:
                for hook in item["hooks"]:
                    commands.append(hook["command"])
            self.assertIn("pl rules show", commands)


if __name__ == "__main__":
    unittest.main()
