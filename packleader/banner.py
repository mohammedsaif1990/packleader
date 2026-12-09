"""The welcome banner and terminal colour helpers for ``pl``.

Colour is used on an interactive terminal unless asked to stay plain (``NO_COLOR``,
``TERM=dumb``); ``FORCE_COLOR`` turns it on anywhere, but ``NO_COLOR`` wins.
Block glyphs fall back to ``#`` when
the output encoding cannot carry them (a pipe on an old Windows code page).
"""

from __future__ import annotations

import os
import sys

from . import __version__

# 5 x 5 letters; "#" is a filled cell.
_LETTERS = {
    "P": ["#### ", "#   #", "#### ", "#    ", "#    "],
    "A": [" ### ", "#   #", "#####", "#   #", "#   #"],
    "C": [" ####", "#    ", "#    ", "#    ", " ####"],
    "K": ["#   #", "#  # ", "###  ", "#  # ", "#   #"],
    "L": ["#    ", "#    ", "#    ", "#    ", "#####"],
    "E": ["#####", "#    ", "#### ", "#    ", "#####"],
    "D": ["#### ", "#   #", "#   #", "#   #", "#### "],
    "R": ["#### ", "#   #", "#### ", "#  # ", "#   #"],
}

WORD = "PACKLEADER"

# One 256-colour code per letter: amber to purple.
_GRADIENT = [214, 208, 202, 196, 197, 198, 199, 163, 127, 91]

TAGLINE = "plan. judge. build. prove."


def _enable_windows_vt(stream):
    """Turn on ANSI escape handling for a Windows console. True when on."""
    if os.name != "nt":
        return True
    try:
        import ctypes
        import msvcrt

        kernel32 = ctypes.windll.kernel32
        handle = msvcrt.get_osfhandle(stream.fileno())
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        enable_vt = 0x0004
        if mode.value & enable_vt:
            return True
        return bool(kernel32.SetConsoleMode(handle, mode.value | enable_vt))
    except Exception:
        return False


def use_colour(stream=None):
    """True when ``stream`` is a terminal that should get colour."""
    stream = stream or sys.stdout
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR", "").strip().lower() not in ("", "0", "false", "no", "off"):
        _enable_windows_vt(stream)
        return True
    if os.environ.get("TERM") == "dumb":
        return False
    try:
        if not stream.isatty():
            return False
    except Exception:
        return False
    return _enable_windows_vt(stream)


def can_encode(text, stream=None):
    stream = stream or sys.stdout
    encoding = getattr(stream, "encoding", None) or "ascii"
    try:
        text.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return False
    return True


def paint(text, code, colour):
    """Wrap ``text`` in a 256-colour escape when ``colour`` is on."""
    if not colour:
        return text
    return "\033[1;38;5;%dm%s\033[0m" % (code, text)


def dim(text, colour):
    return "\033[2m%s\033[0m" % text if colour else text


#: Columns the double-width banner needs (10 letters of 10, gaps, margin).
WIDE_COLUMNS = 2 + len(WORD) * 10 + (len(WORD) - 1) + 2


def render(colour=False, block=True, wide=False):
    """Return the banner text; ``wide`` draws every cell two columns wide."""
    fill = "█" if block else "#"
    scale = 2 if wide else 1
    rows = []
    for row in range(5):
        cells = []
        for index, letter in enumerate(WORD):
            pattern = "".join(
                (fill if cell == "#" else " ") * scale
                for cell in _LETTERS[letter][row])
            cells.append(paint(pattern, _GRADIENT[index], colour))
        rows.append("  " + " ".join(cells).rstrip())
    rows.append("")
    rows.append("  " + dim("v%s  %s" % (__version__, TAGLINE), colour))
    return "\n".join(rows) + "\n"


def show(stream=None):
    """Print the banner to ``stream`` (default stdout)."""
    stream = stream or sys.stdout
    colour = use_colour(stream)
    block = can_encode("█", stream)
    wide = colour and _columns(stream) >= WIDE_COLUMNS
    stream.write("\n" + render(colour=colour, block=block, wide=wide) + "\n")
    stream.flush()


def _columns(stream):
    try:
        columns = int(os.environ.get("COLUMNS", ""))
        if columns > 0:
            return columns
    except Exception:
        pass
    try:
        return os.get_terminal_size(stream.fileno()).columns
    except Exception:
        return 80
