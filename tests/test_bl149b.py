"""nag.model gemini key warning for BL-149b."""

import os
import unittest
from unittest import mock

from packleader import health
from tests.support import temp_dir
from tests.test_bl148c import MINIMAL_TOML, _write_pack


class NagModelKeyHealthTest(unittest.TestCase):
    def test_bl149b_t1_nag_model_key(self):
        pack = MINIMAL_TOML + '\n[nag]\nmodel = "gemini"\n'
        with temp_dir(prefix="pl-test-bl149b-t1-") as tmp:
            with temp_dir(prefix="pl-test-bl149b-t1home-") as home:
                _write_pack(tmp, pack)
                missing = os.path.join(tmp, "missing")
                with mock.patch.dict(os.environ, {}, clear=False):
                    os.environ.pop("GEMINI_API_KEY", None)
                    os.environ.pop("PACKLEADER_NAG_MODEL", None)
                    data = health.collect(
                        tmp, home=home, transcripts=missing, days=7
                    )
                found = [
                    item
                    for item in data["findings"]
                    if item["id"] == "nag-model-key"
                ]
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["level"], "warn")
                self.assertIn("GEMINI_API_KEY is not set", found[0]["what"])
                self.assertIn("restart Claude Code", found[0]["fix"])
                self.assertNotIn("nag-model-key", data["ok"])
                text = health.render(data)
                self.assertIn("Config:", text)
                self.assertIn(found[0]["what"], text)
        with temp_dir(prefix="pl-test-bl149b-t1b-") as tmp:
            with temp_dir(prefix="pl-test-bl149b-t1bhome-") as home:
                _write_pack(tmp, pack)
                missing = os.path.join(tmp, "missing")
                with mock.patch.dict(
                    os.environ, {"GEMINI_API_KEY": "zq-secret-value-1"}
                ):
                    os.environ.pop("PACKLEADER_NAG_MODEL", None)
                    data = health.collect(
                        tmp, home=home, transcripts=missing, days=7
                    )
                self.assertIn("nag-model-key", data["ok"])
                self.assertEqual(
                    [
                        item
                        for item in data["findings"]
                        if item["id"] == "nag-model-key"
                    ],
                    [],
                )
                self.assertNotIn("zq-secret-value-1", str(data))
                self.assertNotIn(
                    "zq-secret-value-1", health.render(data)
                )
        with temp_dir(prefix="pl-test-bl149b-t1c-") as tmp:
            with temp_dir(prefix="pl-test-bl149b-t1chome-") as home:
                _write_pack(tmp, pack)
                missing = os.path.join(tmp, "missing")
                with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "   "}):
                    os.environ.pop("PACKLEADER_NAG_MODEL", None)
                    data = health.collect(
                        tmp, home=home, transcripts=missing, days=7
                    )
                found = [
                    item
                    for item in data["findings"]
                    if item["id"] == "nag-model-key"
                ]
                self.assertEqual(len(found), 1)

    def test_bl149b_t2_opt_in_off_and_error(self):
        gemini_pack = MINIMAL_TOML + '\n[nag]\nmodel = "gemini"\n'
        with temp_dir(prefix="pl-test-bl149b-t2a-") as tmp:
            with temp_dir(prefix="pl-test-bl149b-t2ahome-") as home:
                _write_pack(tmp, MINIMAL_TOML)
                missing = os.path.join(tmp, "missing")
                with mock.patch.dict(os.environ, {}, clear=False):
                    os.environ.pop("GEMINI_API_KEY", None)
                    os.environ.pop("PACKLEADER_NAG_MODEL", None)
                    data = health.collect(
                        tmp, home=home, transcripts=missing, days=7
                    )
                self.assertEqual(
                    [
                        item
                        for item in data["findings"]
                        if str(item["id"]).startswith("nag-model")
                    ],
                    [],
                )
                self.assertEqual(
                    [
                        item
                        for item in data["ok"]
                        if str(item).startswith("nag-model")
                    ],
                    [],
                )
        with temp_dir(prefix="pl-test-bl149b-t2b-") as tmp:
            with temp_dir(prefix="pl-test-bl149b-t2bhome-") as home:
                _write_pack(tmp, MINIMAL_TOML)
                missing = os.path.join(tmp, "missing")
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_NAG_MODEL": "gemini"}
                ):
                    os.environ.pop("GEMINI_API_KEY", None)
                    data = health.collect(
                        tmp, home=home, transcripts=missing, days=7
                    )
                found = [
                    item
                    for item in data["findings"]
                    if item["id"] == "nag-model-key"
                ]
                self.assertEqual(len(found), 1)
        with temp_dir(prefix="pl-test-bl149b-t2c-") as tmp:
            with temp_dir(prefix="pl-test-bl149b-t2chome-") as home:
                _write_pack(tmp, gemini_pack)
                missing = os.path.join(tmp, "missing")
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_NAG_MODEL": "off"}
                ):
                    os.environ.pop("GEMINI_API_KEY", None)
                    data = health.collect(
                        tmp, home=home, transcripts=missing, days=7
                    )
                self.assertEqual(
                    [
                        item
                        for item in data["findings"]
                        if str(item["id"]).startswith("nag-model")
                    ],
                    [],
                )
                self.assertEqual(
                    [
                        item
                        for item in data["ok"]
                        if str(item).startswith("nag-model")
                    ],
                    [],
                )
        with temp_dir(prefix="pl-test-bl149b-t2d-") as tmp:
            with temp_dir(prefix="pl-test-bl149b-t2dhome-") as home:
                _write_pack(tmp, gemini_pack)
                missing = os.path.join(tmp, "missing")
                with mock.patch.dict(os.environ, {}, clear=False):
                    os.environ.pop("GEMINI_API_KEY", None)
                    os.environ.pop("PACKLEADER_NAG_MODEL", None)
                    with mock.patch(
                        "packleader.nag_model.enabled",
                        side_effect=RuntimeError,
                    ):
                        data = health.collect(
                            tmp, home=home, transcripts=missing, days=7
                        )
                found = [
                    item
                    for item in data["findings"]
                    if item["id"] == "nag-model-key-error"
                ]
                self.assertEqual(len(found), 1)


if __name__ == "__main__":
    unittest.main()
