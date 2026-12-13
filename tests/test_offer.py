"""Stop-hook update offer tests (BL-88a)."""

import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from packleader import nag, offer, rules, upgrade
from tests.support import temp_dir


class _EnvPatch(mock.patch.dict):
    def __enter__(self):
        result = super().__enter__()
        os.environ.pop("PACKLEADER_NO_UPDATE_CHECK", None)
        os.environ.pop("PACKLEADER_NO_NAG", None)
        os.environ.pop("PACKLEADER_BACKLOG", None)
        return result


def _env():
    return _EnvPatch(os.environ)


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


class TestOffer(unittest.TestCase):
    def test_bl88a_t1_env_switch_off(self):
        with temp_dir() as tmp, temp_dir() as tmp2:
            with mock.patch(
                "packleader.upgrade.latest"
            ) as m_latest, mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ):
                with _env():
                    os.environ["PACKLEADER_NO_UPDATE_CHECK"] = "1"
                    self.assertEqual(offer.message(tmp, home=tmp2), "")
                    m_latest.assert_not_called()
                self.assertFalse(
                    (Path(tmp2) / ".packleader" / "offer.json").exists()
                )

    def test_bl88a_t2_new_version_once_a_day(self):
        with temp_dir() as tmp, temp_dir() as tmp2:
            with mock.patch(
                "packleader.upgrade.latest", return_value="0.0.19"
            ) as m_latest, mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ):
                with _env():
                    first = offer.message(tmp, home=tmp2, now=1000.0)
                    self.assertIn("0.0.19", first)
                    self.assertIn("0.0.18", first)
                    self.assertIn("pl upgrade install", first)
                    self.assertNotEqual(first, "")
                    self.assertNotIn("\n", first)
                    with open(
                        Path(tmp2) / ".packleader" / "offer.json",
                        "r",
                        encoding="utf-8",
                        newline="",
                    ) as handle:
                        saved = json.loads(handle.read())
                    self.assertEqual(saved.get("latest"), "0.0.19")
                    second = offer.message(tmp, home=tmp2, now=1000.0 + 3600)
                    self.assertEqual(second, "")
                    self.assertEqual(m_latest.call_count, 1)
                    third = offer.message(tmp, home=tmp2, now=1000.0 + 90000)
                    self.assertIn("pl upgrade install", third)
                    self.assertNotEqual(third, "")
                    self.assertEqual(m_latest.call_count, 2)

    def test_bl88a_t3_not_newer_no_line(self):
        with temp_dir() as tmp:
            with _env():
                with mock.patch(
                    "packleader.upgrade.latest", return_value="0.0.18"
                ), mock.patch(
                    "packleader.offer._installed", return_value="0.0.18"
                ):
                    with temp_dir() as home_a:
                        self.assertEqual(
                            offer.message(tmp, home=home_a, now=1000.0), ""
                        )
                with mock.patch(
                    "packleader.upgrade.latest", return_value="0.0.17"
                ), mock.patch(
                    "packleader.offer._installed", return_value="0.0.18"
                ):
                    with temp_dir() as home_b:
                        self.assertEqual(
                            offer.message(tmp, home=home_b, now=1000.0), ""
                        )

    def test_bl88a_t4_fetch_failure_and_bad_state(self):
        with temp_dir() as tmp, temp_dir() as tmp2:
            with mock.patch(
                "packleader.upgrade.latest",
                side_effect=upgrade.UpgradeError("down"),
            ) as m_latest, mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ):
                with _env():
                    self.assertEqual(
                        offer.message(tmp, home=tmp2, now=2000.0), ""
                    )
                    with open(
                        Path(tmp2) / ".packleader" / "offer.json",
                        "r",
                        encoding="utf-8",
                        newline="",
                    ) as handle:
                        saved = json.loads(handle.read())
                    self.assertEqual(saved.get("checked"), 2000.0)
                    self.assertEqual(
                        offer.message(tmp, home=tmp2, now=2010.0), ""
                    )
                    self.assertEqual(m_latest.call_count, 1)
        with temp_dir() as tmp, temp_dir() as tmp2:
            with mock.patch(
                "packleader.upgrade.latest", return_value="0.0.18"
            ), mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ):
                with _env():
                    bad = Path(tmp2) / ".packleader" / "offer.json"
                    bad.parent.mkdir(parents=True, exist_ok=True)
                    _write(str(bad), "not json")
                    self.assertEqual(
                        offer.message(tmp, home=tmp2, now=3000.0), ""
                    )
                    with open(
                        bad, "r", encoding="utf-8", newline=""
                    ) as handle:
                        saved = json.loads(handle.read())
                    self.assertIsInstance(saved, dict)

    def test_bl88a_t5_rules_line(self):
        with temp_dir() as tmp, temp_dir() as tmp2:
            with mock.patch(
                "packleader.upgrade.latest", return_value="0.0.18"
            ), mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ):
                with _env():
                    _write(
                        str(Path(tmp) / "CLAUDE.md"),
                        "before\n<!-- packleader:rules begin v7 -->\nold\n<!-- packleader:rules end -->\nafter\n",
                    )
                    first = offer.message(tmp, home=tmp2, now=3000.0)
                    self.assertIn("v7", first)
                    self.assertIn("v%d" % rules.RULES_VERSION, first)
                    self.assertIn("pl rules install", first)
                    self.assertNotEqual(first, "")
                    self.assertNotIn("\n", first)
                    self.assertEqual(
                        offer.message(tmp, home=tmp2, now=3060.0), ""
                    )
        with temp_dir() as tmp, temp_dir() as tmp2:
            with mock.patch(
                "packleader.upgrade.latest", return_value="0.0.18"
            ), mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ):
                with _env():
                    _write(str(Path(tmp) / "CLAUDE.md"), rules.render())
                    self.assertEqual(
                        offer.message(tmp, home=tmp2, now=3000.0), ""
                    )
        with temp_dir() as tmp, temp_dir() as tmp2:
            with mock.patch(
                "packleader.upgrade.latest", return_value="0.0.18"
            ), mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ):
                with _env():
                    _write(str(Path(tmp) / "CLAUDE.md"), "no marker\n")
                    self.assertEqual(
                        offer.message(tmp, home=tmp2, now=3000.0), ""
                    )
        with temp_dir() as tmp, temp_dir() as tmp2:
            with mock.patch(
                "packleader.upgrade.latest", return_value="0.0.18"
            ), mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ):
                with _env():
                    self.assertEqual(
                        offer.message(tmp, home=tmp2, now=3000.0), ""
                    )

    def test_bl88a_t6_nag_run_carries_the_offer(self):
        with mock.patch(
            "packleader.upgrade.latest", return_value="0.0.19"
        ) as m_latest, mock.patch(
            "packleader.offer._installed", return_value="0.0.18"
        ):
            with _env():
                with temp_dir() as tmp, temp_dir() as tmp2:
                    _write(str(Path(tmp) / "BACKLOG.md"), "- [ ] alpha\n")
                    out = io.StringIO()
                    rc = nag.run(
                        io.StringIO(
                            json.dumps({"session_id": "s1", "cwd": tmp})
                        ),
                        home=tmp2,
                        out=out,
                    )
                    self.assertEqual(rc, 0)
                    text = out.getvalue()
                    self.assertEqual(len(text.strip().splitlines()), 1)
                    payload = json.loads(text.strip())
                    self.assertEqual(payload.get("decision"), "block")
                    self.assertIn("Tell the owner in your reply: ", payload["reason"])
                    note = payload["reason"].split(
                        "Tell the owner in your reply: ", 1
                    )[1]
                    self.assertIn("pl upgrade install", note)
                    self.assertTrue(payload["reason"].endswith(
                        "Tell the owner in your reply: " + note
                    ))
                with temp_dir() as tmp, temp_dir() as tmp2:
                    out = io.StringIO()
                    rc = nag.run(
                        io.StringIO(
                            json.dumps({"session_id": "s1", "cwd": tmp})
                        ),
                        home=tmp2,
                        out=out,
                    )
                    self.assertEqual(rc, 0)
                    text = out.getvalue()
                    self.assertEqual(len(text.strip().splitlines()), 1)
                    payload = json.loads(text.strip())
                    self.assertNotIn("decision", payload)
                    self.assertIn("pl upgrade install", payload["systemMessage"])
                    self.assertEqual(
                        payload, {"systemMessage": payload["systemMessage"]}
                    )
                with temp_dir() as tmp, temp_dir() as tmp2:
                    _write(str(Path(tmp) / "BACKLOG.md"), "- [ ] alpha\n")
                    before = m_latest.call_count
                    out = io.StringIO()
                    rc = nag.run(
                        io.StringIO(
                            json.dumps(
                                {
                                    "session_id": "s1",
                                    "cwd": tmp,
                                    "stop_hook_active": True,
                                }
                            )
                        ),
                        home=tmp2,
                        out=out,
                    )
                    self.assertEqual(rc, 0)
                    self.assertEqual(out.getvalue(), "")
                    self.assertEqual(m_latest.call_count, before)
                with temp_dir() as tmp2:
                    out = io.StringIO()
                    rc = nag.run(io.StringIO("not json"), home=tmp2, out=out)
                    self.assertEqual(rc, 0)
                    self.assertEqual(out.getvalue(), "")

    def test_bl88a_t7_tests_package_switches_offer_off(self):
        import tests

        self.assertEqual(os.environ.get("PACKLEADER_NO_UPDATE_CHECK"), "1")

    def test_bl88a_t8_latest_passes_timeout(self):
        with mock.patch(
            "packleader.upgrade.urllib.request.urlopen"
        ) as m_urlopen:
            m_resp = mock.MagicMock()
            m_resp.read.return_value = b'{"info": {"version": "0.0.9"}}'
            m_urlopen.return_value.__enter__.return_value = m_resp
            self.assertEqual(
                upgrade.latest("packleader", timeout=3), "0.0.9"
            )
            self.assertEqual(m_urlopen.call_args[1].get("timeout"), 3)
            m_urlopen.reset_mock()
            m_urlopen.return_value.__enter__.return_value = m_resp
            self.assertEqual(upgrade.latest("packleader"), "0.0.9")
            self.assertEqual(m_urlopen.call_args[1].get("timeout"), 20)


if __name__ == "__main__":
    unittest.main()
