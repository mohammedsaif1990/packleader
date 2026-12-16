"""Print the CHANGELOG.md section of one version."""

import argparse
import sys


def section(text, version):
    if version.startswith("v"):
        version = version[1:]
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line == "## " + version or line.startswith("## " + version + " "):
            start = i + 1
            break
    if start is None:
        return None
    end = len(lines)
    for j in range(start, len(lines)):
        if lines[j].startswith("## "):
            end = j
            break
    body_lines = lines[start:end]
    while body_lines and not body_lines[0].strip():
        body_lines = body_lines[1:]
    while body_lines and not body_lines[-1].strip():
        body_lines = body_lines[:-1]
    if not body_lines:
        return None
    body = "\n".join(body_lines)
    if body == "":
        return None
    return body


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Print the CHANGELOG.md section of one version."
    )
    parser.add_argument("version")
    parser.add_argument("--file", default="CHANGELOG.md")
    args = parser.parse_args(argv)
    try:
        with open(args.file, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        print(
            "changelog_section: %s: cannot read" % args.file, file=sys.stderr
        )
        return 2
    body = section(text, args.version)
    if body is None:
        stripped = args.version[1:] if args.version.startswith("v") else args.version
        print(
            "changelog_section: no section for %s in %s" % (stripped, args.file),
            file=sys.stderr,
        )
        return 1
    sys.stdout.buffer.write((body + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
