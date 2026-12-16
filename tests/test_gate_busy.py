"""BL-90 `pl gate` refuses while a listed process runs on the member's host."""

import contextlib
import io
import os
import unittest
from unittest import mock

from packleader import config, gate, remote_git
from packleader.jobs import JobError
from packleader.pipeline import state
from packleader.product import Host, Product
from tests.support import temp_dir
from tests.test_remote_gate import (
    SHA40,
    _FakeRemote,
    _cap_call,
    _new_batch,
    _add_round,
    _posix_host,
    _windows_host,
)


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _pack(root, host_extra="", os_name="linux", local_extra=""):
    if os_name == "windows":
        member_path = "C:/work/app"
        work_root = "C:/work"
    else:
        member_path = "/srv/app"
        work_root = "/srv"
    pack_dir = os.path.join(root, ".packleader")
    os.makedirs(pack_dir, exist_ok=True)
    lines = [
        'version = "0.0.1"',
        "schema = 1",
        'product = "demo"',
        "",
        "[roles.implementer]",
        'agent = "a"',
        "",
        "[hosts.box]",
        'ssh = "box"',
        'os = "%s"' % os_name,
        'work_root = "%s"' % work_root,
    ]
    if host_extra:
        lines.append(host_extra)
    lines.extend(
        [
            "",
            "[members.app]",
            'role = "api"',
            'base = "main"',
            'path = "%s"' % member_path,
            'host = "box"',
            'gates = {test = "echo hi"}',
            "",
            "[agents.a]",
            'rw = ["python", "{prompt}"]',
            "",
        ]
    )
    if local_extra:
        lines.extend(
            [
                "[hosts.local]",
                local_extra,
                "",
            ]
        )
    _write(os.path.join(pack_dir, "product.toml"), "\n".join(lines))


def _round_steps(batch, member="app", n=1):
    data = state.load(batch)
    for rnd in data["members"][member]["rounds"]:
        if rnd["n"] == n:
            steps = rnd.get("steps")
            if not isinstance(steps, dict):
                return {}
            return steps
    raise AssertionError("no round %s for %s" % (n, member))


class T1ConfigBusyTest(unittest.TestCase):
    def test_bl90_t1_config_busy(self):
        with temp_dir(prefix="pl-test-bl90-t1a-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, host_extra='busy = ["GradleWrapperMain"]')
            loaded = config.load(root)
            self.assertEqual(loaded.errors, [], loaded.errors)
        with temp_dir(prefix="pl-test-bl90-t1b-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, host_extra='busy = "x"')
            loaded = config.load(root)
            self.assertTrue(
                any("hosts.box.busy" in msg for msg in loaded.errors),
                loaded.errors,
            )
        with temp_dir(prefix="pl-test-bl90-t1c-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, host_extra='busy = [" "]')
            loaded = config.load(root)
            self.assertTrue(
                any("must not be empty" in msg for msg in loaded.errors),
                loaded.errors,
            )
        with temp_dir(prefix="pl-test-bl90-t1d-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, local_extra='busy = ["x"]')
            loaded = config.load(root)
            self.assertTrue(
                any("not supported" in msg for msg in loaded.errors),
                loaded.errors,
            )


class T2ProductHostBusyTest(unittest.TestCase):
    def test_bl90_t2_product_host_busy(self):
        with temp_dir(prefix="pl-test-bl90-t2-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, host_extra='busy = ["GradleWrapperMain"]')
            product = Product.from_config(config.load(root).data)
            self.assertEqual(product.hosts["box"].busy, ("GradleWrapperMain",))
            self.assertEqual(product.hosts["local"].busy, ())
        self.assertEqual(_posix_host().busy, ())


class T3GateRefusesWhenBusyTest(unittest.TestCase):
    def test_bl90_t3_gate_refuses_when_busy(self):
        with temp_dir(prefix="pl-test-bl90-t3-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, host_extra='busy = ["GradleWrapperMain"]')
            batch = _new_batch(root)
            _add_round(batch, host="box", worktree="/srv/app-wt/fix1")
            fake = _FakeRemote(
                [
                    ("ps -eo", "BUSY 4242 java GradleWrapperMain\n__PL_RC=0"),
                    ("write-tree", SHA40 + "\n__PL_RC=0"),
                ]
            )
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start"
            ) as started:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 2)
            self.assertEqual(started.call_count, 0)
            self.assertIn("4242", err)
            self.assertIn("is busy", err)
            self.assertNotIn("gates", _round_steps(batch))


class T4GateRunsWhenFreeOrUnsetTest(unittest.TestCase):
    def test_bl90_t4_gate_runs_when_free_or_unset(self):
        with temp_dir(prefix="pl-test-bl90-t4a-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, host_extra='busy = ["GradleWrapperMain"]')
            batch = _new_batch(root)
            _add_round(batch, host="box", worktree="/srv/app-wt/fix1")
            fake = _FakeRemote(
                [
                    ("ps -eo", "__PL_RC=0"),
                    ("write-tree", SHA40 + "\n__PL_RC=0"),
                ]
            )
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start", return_value="j-1"
            ) as started:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 0, err)
            self.assertEqual(started.call_count, 1)
        with temp_dir(prefix="pl-test-bl90-t4b-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root)
            batch = _new_batch(root)
            _add_round(batch, host="box", worktree="/srv/app-wt/fix1")
            fake = _FakeRemote([("write-tree", SHA40 + "\n__PL_RC=0")])
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start", return_value="j-1"
            ) as started:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 0, err)
            self.assertEqual(started.call_count, 1)
            self.assertFalse(any("ps -eo" in text for text in fake.texts))


class T5CheckFailureRefusesTest(unittest.TestCase):
    def test_bl90_t5_check_failure_refuses(self):
        with temp_dir(prefix="pl-test-bl90-t5-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, host_extra='busy = ["GradleWrapperMain"]')
            batch = _new_batch(root)
            _add_round(batch, host="box", worktree="/srv/app-wt/fix1")
            fake = _FakeRemote(
                [
                    ("ps -eo", JobError("ssh box: timeout")),
                    ("write-tree", SHA40 + "\n__PL_RC=0"),
                ]
            )
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start"
            ) as started:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 2)
            self.assertIn("busy check failed", err)
            self.assertEqual(started.call_count, 0)


class T6BusyProcessScriptsTest(unittest.TestCase):
    def test_bl90_t6_busy_process_scripts(self):
        fake = _FakeRemote(
            [("Win32_Process", "BUSY 7 java.exe -cp gradle\n__PL_RC=0")]
        )
        with mock.patch("packleader.remote_git._remote", fake):
            hit, err = remote_git.busy_process(
                _windows_host(), ["Gradle'X"]
            )
        self.assertEqual((hit, err), ("7 java.exe -cp gradle", ""))
        self.assertTrue(any("Win32_Process" in text for text in fake.texts))
        self.assertTrue(any("'Gradle''X'" in text for text in fake.texts))
        posix_fake = _FakeRemote([("ps -eo", "__PL_RC=0")])
        with mock.patch("packleader.remote_git._remote", posix_fake):
            hit, err = remote_git.busy_process(
                _posix_host(), ["GradleWrapperMain"]
            )
        self.assertEqual((hit, err), (None, ""))
        self.assertTrue(any("grep -F -i" in text for text in posix_fake.texts))
        bad_fake = _FakeRemote([("ps -eo", "__PL_RC=1")])
        with mock.patch("packleader.remote_git._remote", bad_fake):
            hit, err = remote_git.busy_process(
                _posix_host(), ["GradleWrapperMain"]
            )
        self.assertIsNone(hit)
        self.assertTrue(err)
        long_cmd = "x" * 200
        long_fake = _FakeRemote(
            [("ps -eo", "BUSY " + long_cmd + "\n__PL_RC=0")]
        )
        with mock.patch("packleader.remote_git._remote", long_fake):
            hit, err = remote_git.busy_process(
                _posix_host(), ["x"]
            )
        self.assertEqual(err, "")
        self.assertEqual(hit, long_cmd[:80])


if __name__ == "__main__":
    unittest.main()
