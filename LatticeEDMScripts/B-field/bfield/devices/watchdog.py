"""Deadlines for vendor calls that can block forever.

The QZFM package has no read timeout and tio's RPCs can hang on a
wedged port, so every call runs in a worker thread with a deadline; on
timeout the caller's on_timeout (close the port) unblocks the worker.
"""

from __future__ import annotations

import threading

from bfield import clock
from bfield.errors import LinkTimeout, Stopped

STOP_POLL_S = 1.0


def run_with_watchdog(fn, timeout, desc, on_timeout=None, heartbeat=None,
                      heartbeat_s=None, warn=None, stop=None):
    """Run fn in a worker thread with a deadline (clock seconds).

    stop() is polled every STOP_POLL_S; when it turns true the call is
    abandoned like a timeout (on_timeout closes the port) and Stopped
    is raised.

    heartbeat(elapsed, remaining) fires every heartbeat_s. Wall clock
    only: the worker holds the serial lock, so a status read here would
    just queue behind it.
    """
    result, error = [], []

    def work():
        try:
            result.append(fn())
        except BaseException as e:  # re-raised in the caller
            error.append(e)

    worker = threading.Thread(target=work, daemon=True)
    started = clock.monotonic()
    worker.start()
    stopped = False
    if stop is not None or (heartbeat and heartbeat_s):
        # poll in short steps so an Abort is seen within STOP_POLL_S
        # (2026-11-05: a hung auto start ignored Abort for the full 600 s)
        next_beat = heartbeat_s if heartbeat and heartbeat_s else None
        while True:
            elapsed = clock.monotonic() - started
            step = timeout - elapsed
            if next_beat is not None:
                step = min(step, next_beat - elapsed)
            if stop is not None:
                step = min(step, STOP_POLL_S)
            clock.join(worker, max(step, 0.0))
            if not worker.is_alive():
                break
            elapsed = clock.monotonic() - started
            if stop is not None and stop():
                stopped = True
                break
            if elapsed >= timeout:
                break
            if next_beat is not None and elapsed >= next_beat:
                heartbeat(elapsed, timeout - elapsed)
                next_beat += heartbeat_s
    else:
        clock.join(worker, timeout)
    if worker.is_alive():
        extra = ""
        if on_timeout is not None:
            try:
                on_timeout()
            except Exception as e:
                # whether the port closed decides whether a retry can
                # work at all, so it goes in the message
                extra = (f"; the emergency close ALSO failed "
                         f"({type(e).__name__}: {e}) -- the port is stuck, "
                         "unplug the sensor USB before retrying")
                if warn is not None:
                    warn(f"emergency close after '{desc}' failed: "
                         f"{type(e).__name__}: {e}")
        if stopped:
            raise Stopped(f"stopped by the operator during {desc}; the "
                          f"serial port was closed{extra}")
        raise LinkTimeout(f"{desc} did not finish within {timeout:g} s{extra}")
    if error:
        raise error[0]
    return result[0] if result else None
