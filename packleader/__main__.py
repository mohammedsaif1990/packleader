"""Run Packleader with ``python -m packleader``."""

import sys

from .cli import entry

if __name__ == "__main__":
    sys.exit(entry())
