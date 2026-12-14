"""Fake ssh/scp for remote_win tests (B6a-1a).

Both programs by the first argument: pointed at by ``PACKLEADER_SSH`` and
``PACKLEADER_SCP`` as ``["<python>", "<path>/fake_ssh.py", "ssh"]`` and the
same with ``"scp"``. The process cwd plays the login dir.
"""

import os
import shutil
import subprocess
import sys


def _drop_options(args):
    kept = []
    skip_next = False
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if arg == "-o":
            skip_next = True
            continue
        if arg == "-p":
            continue
        kept.append(arg)
    return kept


def _strip_host(path):
    if path.startswith("fakehost:"):
        return path[len("fakehost:"):]
    return path


def _main_scp(args):
    keep_time = "-p" in args
    rest = _drop_options(args)
    if len(rest) != 2:
        sys.stderr.write("scp: expected SRC DST\n")
        return 1
    src = _strip_host(rest[0])
    dst = _strip_host(rest[1])
    try:
        if keep_time:
            shutil.copy2(src, dst)
        else:
            shutil.copyfile(src, dst)
    except OSError:
        sys.stderr.write("scp: %s: No such file\n" % src)
        return 1
    return 0


def _main_ssh(args):
    if os.environ.get("FAKE_SSH_FAIL"):
        sys.stderr.write("connect failed\n")
        sys.stderr.write("** WARNING fake banner\n")
        return 255
    sys.stdout.write("** WARNING fake banner\n")
    sys.stdout.flush()
    sys.stderr.write("** WARNING fake banner\n")
    sys.stderr.flush()
    rest = _drop_options(args)
    if not rest:
        sys.stderr.write("ssh: missing host\n")
        return 255
    cmd = " ".join(rest[1:])
    proc = subprocess.run(cmd, shell=True)
    return proc.returncode


def main(argv):
    if len(argv) < 1:
        sys.stderr.write("fake_ssh: missing mode\n")
        return 2
    mode = argv[0]
    if mode == "scp":
        return _main_scp(argv[1:])
    if mode == "ssh":
        return _main_ssh(argv[1:])
    sys.stderr.write("fake_ssh: unknown mode %s\n" % mode)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
