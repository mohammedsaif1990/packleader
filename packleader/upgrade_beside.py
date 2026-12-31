"""Install a new version beside the one that runs, so no session has to stop for an upgrade (BL-264).

Each version gets its own folder next to uv's tool folder. Only the launchers on PATH are swapped, and only
after the new version answered: a running process keeps its own files, the next call takes the new ones.
Standard library only.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

from . import upgrade

NAMES = ("pl", "packleader")
FOLDER = "packleader-versions"
KEEP_S = 2 * 86400  # seconds an old version's folder stays at least


def _file(name) -> str:
    return name + ".exe" if os.name == "nt" else name


def _run(argv) -> tuple[int, str]:
    """Run one command without a window and return its exit code and output; (1, reason) when it does not start."""
    try:
        done = subprocess.run(
            argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def places(uv) -> tuple[Path, Path]:
    """The folder of the launchers on PATH and the folder that holds one folder per version."""
    found = []
    for argv in ([uv, "tool", "dir", "--bin"], [uv, "tool", "dir"]):
        code, text = _run(argv)
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if code != 0 or not lines:
            raise upgrade.UpgradeError("%s: %s" % (" ".join(argv[1:]), lines[-1] if lines else "no answer"))
        found.append(Path(lines[0]))
    if not (found[0] / _file("pl")).is_file():
        raise upgrade.UpgradeError("no pl in %s: this pl was not installed with uv" % found[0])
    return found[0], found[1].parent / FOLDER


class NotInIndex(upgrade.UpgradeError):
    """uv read a copy of the index that does not hold the version yet."""


def answers(launcher, version) -> bool:
    """True when this launcher runs and says it is this version."""
    if not Path(launcher).is_file():
        return False
    code, text = _run([str(launcher), "--version"])
    return code == 0 and text.split() == ["packleader", version]


def build(uv, version, root, python=None) -> tuple[Path, list[str]]:
    """Build the version in its own folder; return the folder of its launchers and the last lines uv printed."""
    home = Path(root) / version
    made = home / "bin"
    if answers(made / _file("pl"), version):
        return made, []
    keep = ["--python", python] if python else []
    done = upgrade._uv_run(
        [uv, "tool", "install", "--refresh", "--force"] + keep + ["packleader==%s" % version],
        {"UV_TOOL_DIR": str(home), "UV_TOOL_BIN_DIR": str(made)},
    )
    text = (done.stdout or "") + "\n" + (done.stderr or "")
    tail = [line for line in text.splitlines() if line.strip() and "not on your PATH" not in line][-20:]
    if done.returncode != 0 and "no version of packleader==%s " % version in " ".join(text.split()) + " ":
        raise NotInIndex("%s not in the PyPI index yet" % version)
    if done.returncode != 0 or not answers(made / _file("pl"), version):
        raise upgrade.UpgradeError(
            "%s was not built in %s, nothing changed: %s" % (version, home, tail[-1] if tail else "no output")
        )
    return made, tail


def swap(made, target) -> None:
    """Put the launchers of `made` in the place of those in `target`; on a failure the old ones are back."""
    stamp = "%d" % time.time()
    moved = []
    try:
        for name in NAMES:
            new = Path(made) / _file(name)
            old = Path(target) / _file(name)
            ready = Path(target) / ("%s.new-%s" % (old.name, stamp))
            if os.name == "nt":
                shutil.copy2(new, ready)
            else:
                os.symlink(os.path.realpath(new), ready)
            aside = Path(target) / ("%s.old-%s" % (old.name, stamp))
            if os.path.lexists(old):
                os.rename(old, aside)  # Windows renames a running program, but does not replace it
                moved.append((aside, old))
            os.rename(ready, old)
    except OSError as exc:
        for aside, old in moved:
            os.replace(aside, old)
        for left in Path(target).glob("*.new-%s" % stamp):
            left.unlink()
        raise upgrade.UpgradeError("the launchers in %s were not swapped, the old ones stay: %s" % (target, exc))


def _commands() -> str | None:
    """All command lines, in lower case and with the slashes of this system; None when they cannot be listed."""
    if os.name == "nt":
        code, text = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", upgrade.LIST_PS])
    else:
        code, text = _run(["ps", "-eo", "pid=,ppid=,args="])
    return text.lower().replace("/", os.sep) if code == 0 and text.strip() else None


def clean(target, root, version) -> list[str]:
    """Remove set-aside launchers and version folders that nothing uses; return the folders removed."""
    for left in Path(target).glob("*.old-*"):
        if left.name.split(".old-")[0] in [_file(name) for name in NAMES]:
            try:
                left.unlink()
            except OSError:  # it still runs
                continue
    old = [
        folder for folder in sorted(Path(root).glob("*"))
        if folder.is_dir() and folder.name != version and time.time() - folder.stat().st_mtime > KEEP_S
    ]
    running = _commands() if old else None
    if running is None:
        return []
    gone = []
    for folder in old:
        if str(folder).lower() + os.sep not in running:
            shutil.rmtree(folder, ignore_errors=True)
            gone.append(folder.name)
    return gone


def install(uv, version, python=None) -> list[str]:
    """Build, check and swap in one version; return what to print. UpgradeError: the old version stays."""
    target, root = places(uv)
    made, lines = build(uv, version, root, python)
    swap(made, target)
    lines.append("installed: packleader==%s in %s; what runs now ends on its own version" % (version, made.parent))
    launcher = str(target / _file("pl"))
    code, text = _run([launcher, "nag", "schedule", "show"])
    if code == 0 and text.strip() and text.strip().splitlines()[-1] != "not installed":
        code, text = _run([launcher, "nag", "schedule", "install"])  # it holds the path of the old version
        if code != 0:
            lines.append("the scheduled check still runs the old version: run `pl nag schedule install`")
    for name in clean(target, root, version):
        lines.append("removed: the unused version %s" % name)
    return lines
