"""BL-130a `pl gate` waits for a busy host when `busy_wait` is set."""

import os
import unittest
from unittest import mock

from packleader import config, gate
from packleader.product import Product
from tests.support import temp_dir
from tests.test_gate_busy import _pack
from tests.test_remote_gate import (
    SHA40,
    _FakeRemote,
    _cap_call,
    _new_batch,
    _add_round,
)


class T1BusyWaitConfigTest(unittest.TestCase):
    def test_bl130_t1_busy_wait_config(self):
        with temp_dir(prefix="pl-test-bl130-t1a-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, host_extra='busy = ["X"]\nbusy_wait = 5')
            loaded = config.load(root)
            self.assertEqual(loaded.errors, [], loaded.errors)
        for extra in ('busy_wait = "5"', "busy_wait = -1", "busy_wait = true"):
            with temp_dir(prefix="pl-test-bl130-t1b-") as tmp:
                root = os.path.join(tmp, "root")
                os.makedirs(root, exist_ok=True)
                _pack(root, host_extra='busy = ["X"]\n' + extra)
                loaded = config.load(root)
                self.assertTrue(
                    any("hosts.box.busy_wait" in msg for msg in loaded.errors),
                    (extra, loaded.errors),
                )
        with temp_dir(prefix="pl-test-bl130-t1c-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, local_extra="busy_wait = 5")
            loaded = config.load(root)
            self.assertTrue(
                any("not supported" in msg for msg in loaded.errors),
                loaded.errors,
            )


class T2ProductBusyWaitTest(unittest.TestCase):
    def test_bl130_t2_product_busy_wait(self):
        with temp_dir(prefix="pl-test-bl130-t2a-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, host_extra='busy = ["X"]\nbusy_wait = 5')
            product = Product.from_config(config.load(root).data)
            self.assertEqual(product.hosts["box"].busy_wait, 5)
        with temp_dir(prefix="pl-test-bl130-t2b-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, host_extra='busy = ["X"]')
            product = Product.from_config(config.load(root).data)
            self.assertEqual(product.hosts["box"].busy_wait, 0)


class T3GateWaitsThenRunsTest(unittest.TestCase):
    def test_bl130_t3_gate_waits_then_runs(self):
        with temp_dir(prefix="pl-test-bl130-t3-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(
                root,
                host_extra='busy = ["GradleWrapperMain"]\nbusy_wait = 5',
            )
            batch = _new_batch(root)
            _add_round(batch, host="box", worktree="/srv/app-wt/fix1")
            fake = _FakeRemote(
                [
                    ("ps -eo", "BUSY 4242 java GradleWrapperMain\n__PL_RC=0"),
                    ("write-tree", SHA40 + "\n__PL_RC=0"),
                ]
            )

            def _sleep(seconds):
                fake.pairs = [("write-tree", SHA40 + "\n__PL_RC=0")]

            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start", return_value="j-1"
            ) as started, mock.patch.object(
                gate.time, "sleep", side_effect=_sleep
            ) as slept:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 0, err)
            self.assertEqual(started.call_count, 1)
            self.assertIn(mock.call(15.0), slept.call_args_list)
            self.assertIn("waiting for host box", err)


class T4GateTimesOutTest(unittest.TestCase):
    def test_bl130_t4_gate_times_out(self):
        with temp_dir(prefix="pl-test-bl130-t4-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(
                root,
                host_extra='busy = ["GradleWrapperMain"]\nbusy_wait = 1',
            )
            batch = _new_batch(root)
            _add_round(batch, host="box", worktree="/srv/app-wt/fix1")
            fake = _FakeRemote(
                [
                    ("ps -eo", "BUSY 4242 java GradleWrapperMain\n__PL_RC=0"),
                    ("write-tree", SHA40 + "\n__PL_RC=0"),
                ]
            )
            ticks = [0.0]

            def _mono():
                ticks[0] += 40.0
                return ticks[0]

            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start"
            ) as started, mock.patch.object(
                gate.time, "monotonic", side_effect=_mono
            ), mock.patch.object(
                gate.time, "sleep"
            ):
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 2)
            self.assertEqual(started.call_count, 0)
            self.assertIn("4242", err)
            self.assertIn("is busy", err)
            self.assertIn("(waited 1 min)", err)


class T5GateRefusesAtOnceWhenUnsetTest(unittest.TestCase):
    def test_bl130_t5_gate_refuses_at_once_when_unset(self):
        with temp_dir(prefix="pl-test-bl130-t5-") as tmp:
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
            ) as started, mock.patch.object(
                gate.time, "sleep"
            ) as slept:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 2)
            self.assertEqual(started.call_count, 0)
            self.assertEqual(slept.call_count, 0)
            self.assertNotIn("waited", err)


if __name__ == "__main__":
    unittest.main()
