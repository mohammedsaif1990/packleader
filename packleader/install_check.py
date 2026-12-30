"""Detect whether Packleader runs from an installed release."""

from __future__ import annotations

import importlib.metadata
import json
import os
import shutil
import sys
import tomllib
from pathlib import Path

from . import __version__


def status(package_file=None, dist_lookup=None):
    """Return one of ``release``, ``editable`` or ``source``."""
    if package_file is None:
        import packleader

        package_file = packleader.__file__
    package_dir = Path(package_file).resolve().parent
    for ancestor in package_dir.parents:
        if not (ancestor / ".git").exists():
            continue
        if package_dir != ancestor / "packleader":
            continue
        try:
            with open(ancestor / "pyproject.toml", "rb") as handle:
                data = tomllib.load(handle)
        except (OSError, ValueError):
            continue
        project = data.get("project") if isinstance(data, dict) else None
        name = project.get("name") if isinstance(project, dict) else None
        if name == "packleader":
            return "source"
    if dist_lookup is None:
        def dist_lookup(name):
            # Only the folder we run from: a look through sys.path opens the running launcher (a zip) and keeps it
            # open, and Windows then lets no upgrade rename it (BL-264).
            for dist in importlib.metadata.distributions(name=name, path=[str(package_dir.parent)]):
                return dist
            return importlib.metadata.distribution(name)  # an editable install stands elsewhere
    try:
        dist = dist_lookup("packleader")
    except importlib.metadata.PackageNotFoundError:
        return "source"
    try:
        text = dist.read_text("direct_url.json")
    except Exception:
        return "release"
    if text is None:
        return "release"
    try:
        payload = json.loads(text)
    except ValueError:
        return "release"
    if isinstance(payload, dict):
        dir_info = payload.get("dir_info")
        if isinstance(dir_info, dict) and dir_info.get("editable") is True:
            return "editable"
    return "release"


def launcher():
    """The `pl` to start a step with: that of our own uv tool env, so a round keeps its version, else the one on PATH."""
    if os.path.isfile(os.path.join(sys.prefix, "uv-receipt.toml")):
        own = Path(sys.executable).with_name("pl.exe" if os.name == "nt" else "pl")
        if own.is_file():
            return str(own)
    return shutil.which("pl")


def warnings(pin, running=None, state=None):
    """Return install warning lines for a product ``pin``."""
    if running is None:
        running = __version__
    if state is None:
        state = status()
    out = []
    if state != "release" and os.environ.get("PL_DEV") != "1":
        if state == "source":
            out.append(
                "running from a source checkout, not an installed release"
                " (install: uv tool install packleader==%s)" % pin
            )
        elif state == "editable":
            out.append(
                "running from an editable install, not an installed release"
                " (install: uv tool install packleader==%s)" % pin
            )
    if isinstance(pin, str) and pin != running:
        out.append(
            "this product pins packleader %s but %s is running"
            " (install: uv tool install packleader==%s)" % (pin, running, pin)
        )
    return out
