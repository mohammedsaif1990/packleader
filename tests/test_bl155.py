"""BL-155: heredoc / here-string text is not a sleep call."""

import io
import os
import unittest
from unittest import mock

from packleader import guard_sleep
from tests.test_guard_sleep import _payload


class Bl155StripBodiesTest(unittest.TestCase):
    def test_t1_heredoc_text_not_counted(self):
        cases = [
            "cat > brief.md <<'EOF'\nwait then\nsleep 120\nEOF",
            "cat > b.md <<\"EOF\"\nsleep 120\nEOF",
            "cat <<-EOF > b.md\n\tsleep 120\n\tEOF",
            "cat <<EOF > b.md\nsleep 120\nEOF\r",
            "cat <<EOF > b.md\nsleep 120",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertIsNone(guard_sleep.longest_sleep(command))

    def test_t2_after_terminator_counts(self):
        self.assertEqual(
            guard_sleep.longest_sleep("python - <<EOF\nx = 1\nEOF\nsleep 90"),
            90.0,
        )
        self.assertEqual(
            guard_sleep.longest_sleep(
                "cat <<A <<B > f\nsleep 100\nA\nsleep 200\nB\nsleep 70"
            ),
            70.0,
        )

    def test_t3_shell_fed_body_kept(self):
        self.assertEqual(
            guard_sleep.longest_sleep("bash <<EOF\nsleep 120\nEOF"), 120.0
        )
        self.assertEqual(
            guard_sleep.longest_sleep(
                "/usr/bin/bash <<'EOF'\nsleep 120\nEOF"
            ),
            120.0,
        )
        self.assertIsNone(
            guard_sleep.longest_sleep("x <<<\"sleep 120\"")
        )

    def test_t4_powershell_here_string(self):
        self.assertIsNone(
            guard_sleep.longest_sleep(
                "$t = @'\nStart-Sleep 120\n'@\nSet-Content x $t"
            )
        )
        self.assertIsNone(
            guard_sleep.longest_sleep("$t = @\"\nsleep 90\n\"@")
        )
        self.assertEqual(
            guard_sleep.longest_sleep("$t = @'\nx\n'@\nStart-Sleep 75"),
            75.0,
        )

    def test_t5_hook_allows_heredoc_text(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_NO_GUARD", None)
            os.environ.pop("PACKLEADER_NO_HOOK", None)
            out = io.StringIO()
            code = guard_sleep.run(
                io.StringIO(
                    _payload(
                        "Bash", "cat > brief.md <<'EOF'\nsleep 120\nEOF"
                    )
                ),
                out=out,
            )
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), "")

    def test_t6_strip_text_bodies(self):
        self.assertEqual(
            guard_sleep._strip_text_bodies("ls -l\nsleep 5"),
            "ls -l\nsleep 5",
        )
        self.assertEqual(
            guard_sleep._strip_text_bodies("cat <<EOF\na\nb\nEOF\nls"),
            "cat <<EOF\nEOF\nls",
        )

    def test_t7_kept_body_opens_nothing(self):
        self.assertEqual(
            guard_sleep.longest_sleep("bash <<EOF\ncat <<X\nEOF\nsleep 80"),
            80.0,
        )
        self.assertEqual(
            guard_sleep.longest_sleep("bash <<A\ncat <<B\nA\nsleep 1\nB"),
            1.0,
        )


if __name__ == "__main__":
    unittest.main()
