"""BL-108: pl reads and writes UTF-8 on every console (T1-T8)."""

import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli


def _stream(data=b"", encoding="cp1252", errors="strict"):
    raw = io.BytesIO(data)
    return (
        io.TextIOWrapper(raw, encoding=encoding, errors=errors, newline="\n"),
        raw,
    )


def _env(**extra):
    return mock.patch.dict(os.environ, extra)


class Bl108Test(unittest.TestCase):
    def test_bl108_t1_stdout_and_stderr_become_utf8(self):
        stdin_wrapper, _stdin_raw = _stream()
        stdout_wrapper, stdout_raw = _stream()
        stderr_wrapper, stderr_raw = _stream()
        with mock.patch.object(sys, "stdin", stdin_wrapper):
            with mock.patch.object(sys, "stdout", stdout_wrapper):
                with mock.patch.object(sys, "stderr", stderr_wrapper):
                    cli._utf8_streams()
                    print("a \u2192 b")
                    print("x \u2192", file=sys.stderr)
                    stdout_wrapper.flush()
                    stderr_wrapper.flush()
                    self.assertEqual(stdout_raw.getvalue(), b"a \xe2\x86\x92 b\n")
                    self.assertEqual(stderr_raw.getvalue(), b"x \xe2\x86\x92\n")
                    self.assertEqual(stdout_wrapper.encoding, "utf-8")
                    self.assertEqual(stdout_wrapper.errors, "replace")
                    self.assertEqual(stderr_wrapper.encoding, "utf-8")
                    self.assertEqual(stderr_wrapper.errors, "replace")

    def test_bl108_t2_entry_prints_what_the_code_page_cannot(self):
        stdin_wrapper, _stdin_raw = _stream()
        stdout_wrapper, stdout_raw = _stream()
        stderr_wrapper, _stderr_raw = _stream()
        received = []

        def fake_main(argv):
            received.append(argv)
            print("score \u2192 8")
            return 0

        with mock.patch.object(sys, "stdin", stdin_wrapper):
            with mock.patch.object(sys, "stdout", stdout_wrapper):
                with mock.patch.object(sys, "stderr", stderr_wrapper):
                    with _env(PACKLEADER_NO_HOOK="1"):
                        os.environ.pop("PYTHONIOENCODING", None)
                        with mock.patch.object(cli, "main", side_effect=fake_main):
                            result = cli.entry(["status"])
        stdout_wrapper.flush()
        self.assertEqual(result, 0)
        self.assertEqual(received, [["status"]])
        self.assertEqual(stdout_raw.getvalue(), b"score \xe2\x86\x92 8\n")

    def test_bl108_t3_what_utf8_cannot_code_is_replaced(self):
        stdin_wrapper, _stdin_raw = _stream()
        stdout_wrapper, stdout_raw = _stream()
        stderr_wrapper, _stderr_raw = _stream()
        with mock.patch.object(sys, "stdin", stdin_wrapper):
            with mock.patch.object(sys, "stdout", stdout_wrapper):
                with mock.patch.object(sys, "stderr", stderr_wrapper):
                    cli._utf8_streams()
                    print("a\udc80b")
                    stdout_wrapper.flush()
                    self.assertEqual(stdout_raw.getvalue(), b"a?b\n")

    def test_bl108_t4_stdin_is_read_as_utf8(self):
        stdin_wrapper, _stdin_raw = _stream('{"k": "\u0641"}'.encode("utf-8"))
        stdout_wrapper, _stdout_raw = _stream()
        stderr_wrapper, _stderr_raw = _stream()
        with mock.patch.object(sys, "stdin", stdin_wrapper):
            with mock.patch.object(sys, "stdout", stdout_wrapper):
                with mock.patch.object(sys, "stderr", stderr_wrapper):
                    cli._utf8_streams()
                    self.assertEqual(json.loads(sys.stdin.read()), {"k": "\u0641"})
        fresh_stdin, _fresh_stdin_raw = _stream(b"a\xffb")
        fresh_stdout, _fresh_stdout_raw = _stream()
        fresh_stderr, _fresh_stderr_raw = _stream()
        with mock.patch.object(sys, "stdin", fresh_stdin):
            with mock.patch.object(sys, "stdout", fresh_stdout):
                with mock.patch.object(sys, "stderr", fresh_stderr):
                    cli._utf8_streams()
                    self.assertEqual(sys.stdin.read(), "a\ufffdb")

    def test_bl108_t5_pythonioencoding_is_respected(self):
        stdin_wrapper, _stdin_raw = _stream()
        stdout_wrapper, _stdout_raw = _stream()
        stderr_wrapper, _stderr_raw = _stream()
        with _env(PYTHONIOENCODING="cp1252"):
            with mock.patch.object(sys, "stdin", stdin_wrapper):
                with mock.patch.object(sys, "stdout", stdout_wrapper):
                    with mock.patch.object(sys, "stderr", stderr_wrapper):
                        cli._utf8_streams()
                        self.assertEqual(stdin_wrapper.encoding, "cp1252")
                        self.assertEqual(stdin_wrapper.errors, "strict")
                        self.assertEqual(stdout_wrapper.encoding, "cp1252")
                        self.assertEqual(stdout_wrapper.errors, "strict")
                        self.assertEqual(stderr_wrapper.encoding, "cp1252")
                        self.assertEqual(stderr_wrapper.errors, "strict")
        fresh_stdin, _fresh_stdin_raw = _stream()
        fresh_stdout, _fresh_stdout_raw = _stream()
        fresh_stderr, _fresh_stderr_raw = _stream()
        with _env(PYTHONIOENCODING=""):
            with mock.patch.object(sys, "stdin", fresh_stdin):
                with mock.patch.object(sys, "stdout", fresh_stdout):
                    with mock.patch.object(sys, "stderr", fresh_stderr):
                        cli._utf8_streams()
                        self.assertEqual(fresh_stdin.encoding, "utf-8")
                        self.assertEqual(fresh_stdin.errors, "replace")
                        self.assertEqual(fresh_stdout.encoding, "utf-8")
                        self.assertEqual(fresh_stdout.errors, "replace")
                        self.assertEqual(fresh_stderr.encoding, "utf-8")
                        self.assertEqual(fresh_stderr.errors, "replace")

    def test_bl108_t6_other_streams_are_skipped(self):
        class _ClosedStream:
            def reconfigure(self, **kwargs):
                raise ValueError("closed")

        with mock.patch.object(sys, "stdin", None):
            with mock.patch.object(sys, "stdout", io.StringIO()):
                with mock.patch.object(sys, "stderr", _ClosedStream()):
                    self.assertIsNone(cli._utf8_streams())

        class _GoneStream:
            def reconfigure(self, **kwargs):
                raise OSError("gone")

        with mock.patch.object(sys, "stdin", None):
            with mock.patch.object(sys, "stdout", io.StringIO()):
                with mock.patch.object(sys, "stderr", _GoneStream()):
                    self.assertIsNone(cli._utf8_streams())

    def test_bl108_t7_entry_sets_the_streams_before_the_hook_check(self):
        stdin_wrapper, _stdin_raw = _stream()
        stdout_wrapper, _stdout_raw = _stream()
        stderr_wrapper, _stderr_raw = _stream()
        order = []
        with mock.patch.object(sys, "stdin", stdin_wrapper):
            with mock.patch.object(sys, "stdout", stdout_wrapper):
                with mock.patch.object(sys, "stderr", stderr_wrapper):
                    with _env():
                        os.environ.pop("PYTHONIOENCODING", None)
                        os.environ.pop("PACKLEADER_NO_HOOK", None)
                        with mock.patch.object(
                            cli,
                            "_utf8_streams",
                            side_effect=lambda: order.append("streams"),
                        ):
                            with mock.patch.object(
                                cli.install_check,
                                "status",
                                side_effect=lambda: order.append("status") or "source",
                            ):
                                with mock.patch.object(
                                    cli,
                                    "main",
                                    side_effect=lambda argv: order.append("main") or 0,
                                ):
                                    result = cli.entry([])
        self.assertEqual(result, 0)
        self.assertEqual(order, ["streams", "status", "main"])

    def test_bl108_t8_a_real_process(self):
        env = dict(os.environ)
        env.pop("PYTHONIOENCODING", None)
        env.pop("PYTHONUTF8", None)
        code = (
            "import sys; from packleader import cli; cli._utf8_streams(); "
            "print(sys.stdin.encoding, sys.stdout.encoding, "
            "sys.stdout.errors, sys.stderr.encoding, sys.stderr.errors); "
            "print('\\u2192')"
        )
        completed = subprocess.run(
            [sys.executable, "-c", code],
            env=env,
            cwd=Path(__file__).resolve().parent.parent,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=60,
        )
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(
            completed.stdout.replace(b"\r\n", b"\n"),
            b"utf-8 utf-8 replace utf-8 replace\n\xe2\x86\x92\n",
        )
