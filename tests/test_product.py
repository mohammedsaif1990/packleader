"""Product model built from validated config (Do 4)."""

import contextlib
import io
import os
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from packleader.product import Host, Member, Product, Role


MINIMAL_TOML = """\
version = "0.0.1"
schema = 1
product = "acme"

[members.api]
role = "api"
base = "main"
"""

BUILD_HOST_TOML = MINIMAL_TOML + """\

[hosts.build]
ssh = "build-box"
os = "linux"
work_root = "/srv/acme"
"""


class ProductDefaultsTest(unittest.TestCase):
    def test_t9_product_defaults_and_host_shell(self):
        product = Product.from_config(tomllib.loads(MINIMAL_TOML))
        self.assertEqual(product.name, "acme")
        self.assertTrue(product.is_single_repo)
        self.assertIsNone(product.hosts["local"].ssh)
        self.assertEqual(product.members["api"].forge, "none")
        self.assertEqual(product.roles["judge"].model, "claude-sonnet-5-5")
        self.assertEqual(product.reviewer, "none")
        linux = Product.from_config(tomllib.loads(BUILD_HOST_TOML))
        self.assertEqual(linux.hosts["build"].shell, "posix")
        windows_toml = BUILD_HOST_TOML.replace('os = "linux"', 'os = "windows"')
        windows = Product.from_config(tomllib.loads(windows_toml))
        self.assertEqual(windows.hosts["build"].shell, "powershell")
        with mock.patch.object(sys, "platform", "win32"):
            local = Product.from_config(tomllib.loads(MINIMAL_TOML))
        self.assertEqual(local.hosts["local"].os, "windows")


class ProductErrorsTest(unittest.TestCase):
    def test_t10_from_config_rejects_empty(self):
        with self.assertRaises(ValueError) as raised:
            Product.from_config({})
        self.assertIn("version: required", str(raised.exception))


class ReviewerTest(unittest.TestCase):
    def test_t14_reviewer_lifted_out_of_roles(self):
        text = MINIMAL_TOML + '\n[roles]\nreviewer = "radarhound"\n'
        product = Product.from_config(tomllib.loads(text))
        self.assertEqual(product.reviewer, "radarhound")
        self.assertEqual(sorted(product.roles), ["implementer", "inventory", "judge"])


class OverridesTest(unittest.TestCase):
    def test_t16_given_fields_replace_defaults(self):
        text = (
            MINIMAL_TOML
            + '\n[hosts.local]\nshell = "powershell"\n'
            + '\n[roles.implementer]\nagent = "muse"\n'
        )
        with mock.patch.object(sys, "platform", "linux"):
            product = Product.from_config(tomllib.loads(text))
        self.assertEqual(product.hosts["local"].os, "linux")
        self.assertEqual(product.hosts["local"].shell, "powershell")
        self.assertEqual(
            product.roles["implementer"], Role("muse", None, None, ())
        )
        self.assertEqual(product.roles["judge"].model, "claude-sonnet-5-5")
        self.assertIsNone(product.members["api"].path)
        self.assertEqual(product.members["api"].host, "local")


class LocalSshProductTest(unittest.TestCase):
    def test_b1b_t16_local_ssh_is_none(self):
        product = Product.from_config(tomllib.loads(MINIMAL_TOML))
        self.assertIsNone(product.hosts["local"].ssh)


if __name__ == "__main__":
    unittest.main()
