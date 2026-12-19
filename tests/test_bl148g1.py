"""BL-148g1: `pl waitfor --probe` waits for free memory, free disk or a host."""

import io
import os
import socket
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

from packleader import cli, probe, waitfor
from tests.support import temp_dir


class Bl148g1ParseTest(unittest.TestCase):
    def test_bl148g1_t1_parse(self):
        self.assertEqual(
            probe.parse("memory:2048"), {"kind": "memory", "mb": 2048}
        )
        self.assertEqual(probe.parse("MEMORY:10")["kind"], "memory")
        self.assertEqual(
            probe.parse("disk:500"), {"kind": "disk", "mb": 500, "path": "."}
        )
        self.assertEqual(
            probe.parse("disk:500:C:\\work")["path"], "C:\\work"
        )
        self.assertEqual(
            probe.parse("network:example.org:443"),
            {"kind": "network", "host": "example.org", "port": 443},
        )
        self.assertEqual(
            probe.parse("network:[::1]:8080")["host"], "::1"
        )
        for bad in (
            "memory",
            "memory:0",
            "memory:x",
            "disk:-1",
            "network:host",
            "network::80",
            "network:h:0",
            "network:h:70000",
            "cpu:5",
        ):
            with self.assertRaises(probe.ProbeError):
                probe.parse(bad)
        try:
            probe.parse("cpu:5")
        except probe.ProbeError as exc:
            self.assertIn("unknown probe kind 'cpu'", str(exc))
        else:
            self.fail("cpu:5 should raise ProbeError")


class Bl148g1MemoryTest(unittest.TestCase):
    def test_bl148g1_t2_memory_check(self):
        self.assertEqual(
            probe.check({"kind": "memory", "mb": 2048}, avail=lambda: 4096),
            (True, "4096 MB free, need 2048"),
        )
        self.assertEqual(
            probe.check({"kind": "memory", "mb": 2048}, avail=lambda: 1000),
            (False, "1000 MB free, need 2048"),
        )
        if os.name != "nt" and not sys.platform.startswith("linux"):
            self.skipTest("memory probe needs Windows or Linux")
        value = probe.available_mb()
        self.assertIsInstance(value, int)
        self.assertGreater(value, 0)


class Bl148g1DiskTest(unittest.TestCase):
    def test_bl148g1_t3_disk_check(self):
        with temp_dir(prefix="pl-test-bl148g1-t3-") as tmp:
            self.assertTrue(
                probe.check({"kind": "disk", "mb": 1, "path": tmp})[0]
            )
            ok, detail = probe.check(
                {"kind": "disk", "mb": 10 ** 12, "path": tmp}
            )
            self.assertFalse(ok)
            self.assertIn("need 1000000000000", detail)
            missing = os.path.join(tmp, "no-such-dir")
            ok, detail = probe.check(
                {"kind": "disk", "mb": 1, "path": missing}
            )
            self.assertFalse(ok)
            self.assertIn("cannot read free disk at", detail)


class Bl148g1NetworkTest(unittest.TestCase):
    def test_bl148g1_t4_network_check(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        try:
            port = srv.getsockname()[1]
            self.assertEqual(
                probe.check(
                    {"kind": "network", "host": "127.0.0.1", "port": port}
                ),
                (True, "connected to 127.0.0.1:%d" % port),
            )
        finally:
            srv.close()

        def _refused(addr, timeout=5):
            raise ConnectionRefusedError(111, "refused")

        port = 9
        self.assertEqual(
            probe.check(
                {"kind": "network", "host": "127.0.0.1", "port": port},
                connect=_refused,
            ),
            (False, "cannot reach 127.0.0.1:%d: refused" % port),
        )


class Bl148g1WaitforTest(unittest.TestCase):
    def test_bl148g1_t5_waitfor_probe(self):
        results = [(False, "a"), (False, "b"), (True, "c")]

        def _check(parsed):
            return results.pop(0)

        sleeps = []
        lines = []
        code = waitfor.run(
            probe="memory:2048",
            check=_check,
            sleep=sleeps.append,
            out=lines.append,
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(sleeps), 2)
        self.assertEqual(lines, ["PROBE memory:2048 passed (c)"])

        ticks = [0, 30, 61]
        timeout_lines = []
        code = waitfor.run(
            probe="memory:2048",
            check=lambda parsed: (False, "1000 MB free, need 2048"),
            sleep=lambda s: None,
            clock=lambda: ticks.pop(0),
            timeout_min=1,
            out=timeout_lines.append,
        )
        self.assertEqual(code, 3)
        self.assertEqual(
            timeout_lines[-1],
            "TIMEOUT after 1 min waiting for PROBE memory:2048; "
            "last check: 1000 MB free, need 2048",
        )

    def test_bl148g1_t6_waitfor_probe_errors(self):
        lines = []
        errs = []
        code = waitfor.run(
            probe="cpu:5", err=errs.append, out=lines.append
        )
        self.assertEqual(code, 2)
        self.assertEqual(lines, [])
        self.assertTrue(errs[0].startswith("pl waitfor: unknown probe kind"))

        self.assertEqual(waitfor.run(pid=1, probe="memory:1"), 2)

        def _boom(parsed):
            raise probe.ProbeError("the memory probe needs Windows or Linux")

        errs2 = []
        code = waitfor.run(
            probe="memory:1", check=_boom, err=errs2.append
        )
        self.assertEqual(code, 2)
        self.assertIn(
            "the memory probe needs Windows or Linux", errs2[0]
        )


class Bl148g1CliTest(unittest.TestCase):
    def test_bl148g1_t7_cli_and_manual(self):
        with temp_dir(prefix="pl-test-bl148g1-t7-") as tmp:
            with redirect_stdout(io.StringIO()) as out:
                with redirect_stderr(io.StringIO()):
                    code = cli.main(["waitfor", "--probe", "disk:1:" + tmp])
            self.assertEqual(code, 0)
            self.assertTrue(out.getvalue().startswith("PROBE disk:1:"))
        with redirect_stdout(io.StringIO()):
            with redirect_stderr(io.StringIO()) as err:
                code = cli.main(
                    ["waitfor", "--pid", "1", "--probe", "disk:1"]
                )
        self.assertEqual(code, 2)
        self.assertIn(
            "give exactly one of --pid, --file and --probe", err.getvalue()
        )
        with redirect_stdout(io.StringIO()):
            with redirect_stderr(io.StringIO()):
                code = cli.main(["waitfor", "--probe", "bogus:1"])
        self.assertEqual(code, 2)
        with open("docs/manual.md", encoding="utf-8", newline="") as handle:
            manual = handle.read()
        self.assertIn("pl waitfor --probe memory:2048 --timeout 30", manual)


if __name__ == "__main__":
    unittest.main()
