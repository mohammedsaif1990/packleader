"""Local runner: private-copy scripts and detached jobs (B2)."""

from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path

from . import base
from .. import jobs


class LocalRunner(base.Runner):
    def __init__(self, root) -> None:
        self.root = str(root)
        self._counter = 0

    def _scripts_dir(self) -> Path:
        path = Path(os.path.abspath(self.root)) / ".packleader" / "scripts"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def run_script(self, text, cwd=None, timeout_s=None) -> tuple[int, str]:
        scripts_dir = self._scripts_dir()
        if os.name == "nt":
            if "%" in str(scripts_dir) or '"' in str(scripts_dir):
                raise ValueError("unsupported character in script path")
        if os.name == "nt":
            ext = ".cmd"
            data = text.encode("utf-8")
        else:
            ext = ".sh"
            data = text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
        pid = os.getpid()
        path = None
        fd = None
        while True:
            self._counter += 1
            candidate = scripts_dir / ("s%d-%d%s" % (pid, self._counter, ext))
            try:
                fd = os.open(
                    str(candidate),
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                    0o600,
                )
            except FileExistsError:
                continue
            path = candidate
            break
        assert fd is not None and path is not None
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
        if os.name == "nt":
            cmd = 'cmd /d /s /c ""%s""' % str(path)
            popen_kwargs: dict = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT,
                "stdin": subprocess.DEVNULL,
                "cwd": cwd,
            }
        else:
            cmd = ["sh", str(path)]
            popen_kwargs = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT,
                "stdin": subprocess.DEVNULL,
                "cwd": cwd,
                "start_new_session": True,
            }
        try:
            proc = subprocess.Popen(cmd, **popen_kwargs)
            try:
                out, _ = proc.communicate(timeout=timeout_s)
                rc = proc.returncode
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    try:
                        subprocess.run(
                            [
                                "taskkill",
                                "/PID",
                                str(proc.pid),
                                "/T",
                                "/F",
                            ],
                            capture_output=True,
                        )
                    except OSError:
                        pass
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    except OSError:
                        pass
                try:
                    out, _ = proc.communicate(timeout=5)
                except subprocess.TimeoutExpired as second:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    if os.name == "nt":
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            pass
                        except OSError:
                            pass
                    else:
                        try:
                            if proc.stdout is not None:
                                proc.stdout.close()
                        except OSError:
                            pass
                    partial = getattr(second, "output", None)
                    if isinstance(partial, (bytes, bytearray)):
                        out = bytes(partial)
                    else:
                        out = b""
                rc = 124
        finally:
            if path is not None:
                try:
                    os.unlink(str(path))
                except OSError:
                    pass
        return (rc, (out or b"").decode("utf-8", errors="replace"))

    def start_job(self, argv, cwd=None, tag="job") -> str:
        return jobs.start(self.root, argv, cwd=cwd, tag=tag)

    def job_state(self, job_id: str):
        return jobs.state(self.root, job_id)

    def stop_job(self, job_id: str) -> bool:
        return jobs.stop(self.root, job_id)
