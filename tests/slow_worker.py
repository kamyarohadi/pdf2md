"""A stand-in converter process that sleeps, for timeout/heartbeat tests.

It runs in a spawned child, so it is configured through environment
variables rather than monkeypatching.
"""

from __future__ import annotations

import os
import time


def slow_worker_main(conn) -> None:
    delay = float(os.environ.get("PDF2MD_TEST_DELAY", "0"))
    conn.send(("ready", None))
    while True:
        try:
            request = conn.recv()
        except EOFError:
            return
        if request is None:
            return
        path, _max_chars = request
        # Only files whose name contains "slow" are delayed.
        if "slow" in os.path.basename(path):
            time.sleep(delay)
        conn.send(("ok", f"converted {os.path.basename(path)}\n"))
