"""BL-124a _split raw marker and windows double-quote gate warning (T1-T4)."""

import unittest

from packleader import config
from packleader import remote_git
from tests.test_config import _minimal_data


def _win_data(gate):
    data = _minimal_data()
    data["hosts"] = {
        "win": {"ssh": "win-box", "os": "windows", "work_root": "C:/work"}
    }
    data["members"]["api"]["host"] = "win"
    data["members"]["api"]["gates"] = {"lint": gate}
    return data


class T1SplitHidesRawMarkerTest(unittest.TestCase):
    def test_bl124_t1_split_hides_the_raw_marker(self):
        self.assertEqual(
            remote_git._split("listing line\n__PL_RC=\n", "mkdir"),
            (None, "listing line"),
        )
        self.assertEqual(
            remote_git._split("__PL_RC=\n", "mkdir"),
            (None, "mkdir exited ?"),
        )
        self.assertEqual(
            remote_git._split("ok\n__PL_RC=0\n", "mkdir"),
            ("ok", ""),
        )


class T2DoubleQuoteGateWarnsTest(unittest.TestCase):
    def test_bl124_t2_double_quote_gate_on_windows_host_warns(self):
        gate = 'for /r %f in (*.py) do echo "%f"'
        errors, warnings = config.validate(_win_data(gate))
        self.assertFalse([e for e in errors if "gates" in e])
        self.assertIn(
            "members.api.gates.lint: a double quote cannot run on windows "
            "host 'win'; the host refuses it (use single quotes or a script file)",
            warnings,
        )


class T3NoWarningOtherwiseTest(unittest.TestCase):
    def test_bl124_t3_no_warning_without_double_quote_or_on_other_hosts(self):
        errors, warnings = config.validate(_win_data("python -m unittest"))
        self.assertFalse([w for w in warnings if "double quote" in w])

        gate = 'for /r %f in (*.py) do echo "%f"'
        data = _win_data(gate)
        data["hosts"]["win"]["os"] = "linux"
        errors, warnings = config.validate(data)
        self.assertFalse([w for w in warnings if "double quote" in w])

        data = _win_data(gate)
        del data["members"]["api"]["host"]
        errors, warnings = config.validate(data)
        self.assertFalse([w for w in warnings if "double quote" in w])


class T4UnknownHostKeepsOldErrorTest(unittest.TestCase):
    def test_bl124_t4_unknown_host_keeps_only_the_old_error(self):
        gate = 'for /r %f in (*.py) do echo "%f"'
        data = _minimal_data()
        data["hosts"] = {
            "win": {"ssh": "win-box", "os": "windows", "work_root": "C:/work"}
        }
        data["members"]["api"]["host"] = "nowhere"
        data["members"]["api"]["gates"] = {"lint": gate}
        errors, warnings = config.validate(data)
        self.assertIn("members.api.host: unknown host 'nowhere'", errors)
        self.assertFalse([w for w in warnings if "double quote" in w])


if __name__ == "__main__":
    unittest.main()
