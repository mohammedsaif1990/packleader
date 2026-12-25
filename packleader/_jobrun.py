"""Runner entry point for a detached job (B2)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]
        if os.name == "nt":
            from packleader import winjob
            winjob.enter(os.getpid())
    jobs_dir = Path(argv[0])
    job_id = argv[1]
    with open(jobs_dir / (job_id + ".json"), encoding="utf-8") as handle:
        data = json.load(handle)
    command = data["argv"]
    cwd = data.get("cwd")
    from packleader import jobs
    try:
        jobs._write_pid_file(jobs_dir, job_id, os.getpid())
    except OSError:
        pass
    out_path = jobs_dir / (job_id + ".out")
    rc = 0
    with open(out_path, "ab") as out:
        run_kwargs: dict = {
            "cwd": cwd,
            "stdin": subprocess.DEVNULL,
            "stdout": out,
            "stderr": subprocess.STDOUT,
            "env": dict(os.environ, **{jobs.JOB_ENV: job_id}),
        }
        if os.name == "nt":
            run_kwargs["creationflags"] = getattr(
                subprocess, "CREATE_NO_WINDOW", 0
            )
        try:
            proc = subprocess.run(command, **run_kwargs)
        except OSError as exc:
            out.write(("cannot run: %s\n" % type(exc).__name__).encode("utf-8"))
            rc = 127
        except BaseException as exc:
            # Without this the job ends with no exit code and no word of why.
            out.write(("\njob runner stopped by %s\n" % type(exc).__name__).encode("utf-8"))
            rc = 130 if isinstance(exc, KeyboardInterrupt) else 1
        else:
            rc = proc.returncode
    if (jobs_dir / (job_id + ".stopped")).exists():
        return 0
    with open(jobs_dir / (job_id + ".rc"), "w", encoding="utf-8") as handle:
        handle.write("%d\n" % rc)
    with open(jobs_dir / (job_id + ".done"), "w", encoding="utf-8") as handle:
        handle.write("done\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
