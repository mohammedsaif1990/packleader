"""Whole-call timeout for one web read (BL-164).

`urllib.request.urlopen(..., timeout=...)` applies the timeout to each
socket step on its own, so a slow host can hold the caller far past the
timeout. `read_url` caps the whole call instead: it runs the open and the
read on a daemon thread and gives up after `timeout` seconds.
"""

from __future__ import annotations

import threading
import urllib.request


def read_url(request, timeout) -> bytes:
    """Read the whole body of `request` in at most `timeout` seconds.

    `request` is a URL string or a `urllib.request.Request`, passed to
    `urlopen` unchanged; `timeout` is passed to `urlopen` as the keyword
    `timeout` and also bounds the whole call. Returns the body bytes
    (an empty body `b""` is returned, not treated as missing). Raises
    the stored exception when the call fails, or `TimeoutError` when
    nothing is stored in time. A thread left behind keeps going until
    its own sockets time out; nobody reads its result, and as a daemon
    thread it never keeps the process alive.
    """
    result: dict = {}

    def _fetch():
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                result["body"] = response.read()
        except Exception as exc:
            result["error"] = exc

    thread = threading.Thread(target=_fetch, daemon=True)
    thread.start()
    thread.join(timeout)
    if "body" in result:
        return result["body"]
    if "error" in result:
        raise result["error"]
    raise TimeoutError("no answer in %s s" % timeout)
