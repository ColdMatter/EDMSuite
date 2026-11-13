"""Twinleaf DG degausser over tio-python (tldevice).

Moved from IROP_research/scripts/degauss.py (TioDg and the status
helpers). The DG runs the cycle itself -- sine drive, soak, linear taper
to exactly zero -- from its OWN stored settings; this class writes the
settings, reads them back, triggers, streams the waveform and aborts.
The fail-closed readback gate and the QC live one layer up
(bfield.operations.degauss_cycle).

Bench-verified on DG R4 N78 (2026-08-12 no-coil, 2026-08-13 with
winding). Access that cannot be verified degrades to a recorded warning.

Hardware facts: firmware clamps out-of-range writes silently (9 A ->
8.0, 2 Hz -> 3.0); the drive is current-regulated, so saturation shows
as |Z| collapse; stream columns are named by unit (degauss.A / .V /
.Ohm / status).
"""

from __future__ import annotations

import contextlib
import itertools
import re
import time

from bfield import clock
from bfield.constants import dg_cycle_plan_s
from bfield.errors import DgConnectError, DgError

DG_FREQ_HARD_HZ = (3.0, 60.0)       # the DG firmware refuses < 3 Hz
DG_SOAK_HARD_S = (0.0, 120.0)
DG_TAPER_HARD_S = (5.0, 600.0)
DG_OUTPUT_MAX_A = 10.0              # output stage (vendor page); fallback,
                                    # connect() adopts the unit's cap (8.0 A)
DG_OUTPUT_MAX_V = 15.0              # output stage; DG refuses trigger
                                    # when amp > this / |Z|
STREAM_POLL_ROWS = 400              # per read_rows drain, ~1 s of stream
                                    # (~348 row/s measured); caps poll stall
                                    # (iterator fallback only)
# tio's own stream queue: 1000 packets (one row each), oldest tossed when
# full. Its data.iter() calls os._exit(0) -- no exception, no cleanup, exit
# code 0 -- once more than 95% are waiting (bench 2026-11-04: a --plot run
# lost its whole record that way in cooldown). So read_rows drains the
# queue directly, everything waiting, and never goes through data.iter()
# when the queue is reachable.
TIO_QUEUE_ROWS = 1000
STREAM_QUEUE_WARN_FRAC = 0.9        # warn: tio may be tossing rows

# status codes, Twinleaf's list (their website, typed in 2026-11-10);
# short names for logs and plots. Ramp is state-dependent (1.6 s at 2 A
# to 12.6 s at 8 A). Any negative code is a fault: the unit cuts the
# cycle itself, output decaying ~14 s.
DG_PHASE_NAMES = {0: "idle", 3: "starting", 4: "measuring", 5: "ramping",
                  6: "soaking", 7: "taper", 8: "cooldown",
                  -1: "fault: load resistance", -2: "fault: power SOA",
                  -3: "fault: over temperature", -4: "fault: over voltage"}
DG_STATUS_TEXT = {
    -4: "over voltage error",
    -3: "over temperature error",
    -2: "output power exceeded safe operating area",
    -1: "error determining connected load resistance",
    0: "idle",
    3: "starting",
    4: "measuring ADC offset",
    5: "ramping up amplitude and measuring applied load",
    6: "soak period: constant amplitude",
    7: "run period: linearly decreasing amplitude",
    8: "cooldown period",
}
DG_STATUS_FAULT = -3        # over temperature: the one seen on the bench
DG_PHASE_CODES = {"measuring": 4, "ramping": 5, "soaking": 6,
                  "running": 7, "cooldown": 8, "idle": 0}
# phases the firmware times itself, whatever the waveform settings:
# 1.000 s and 10.005 s in every Nov 2026 run (400 rows/s)
DG_FIXED_PHASE_S = {"cooldown": 10.0, "measuring": 1.0}
WAVEFORM_KEYS = ("current", "frequency", "soaktime", "duration")
# the waveform stream's own settings, read by --status and recorded per run
STREAM_KEYS = ("active", "decimation", "cutoff", "autocutoff")


def status_is_idle(st):
    """True when a status reading means the output is idle.

    None is not idle (no reading is no proof); a fault (negative) is not
    idle (output still falling during the ~14 s fault decay)."""
    if st is None:
        return False
    return str(st).strip().lower() in ("0", "idle", "done", "none")


def fmt_status(st):
    """"7 (taper)" for known codes, str(st) otherwise."""
    try:
        name = DG_PHASE_NAMES.get(int(st))
    except (TypeError, ValueError):
        name = None
    return f"{st} ({name})" if name else str(st)


def build_from_desc(desc):
    """Bracketed build stamp from dev.desc(), e.g. "2023-07-14/4d4c6f".

    dev.firmware is a namespace on this unit, not a callable, so parse
    desc instead of probing (bench D-9)."""
    m = re.search(r"\[([^\]]+)\]", str(desc or ""))
    return m.group(1) if m else None


def rpc_name(entry):
    """The RPC name whether tio hands back a string or a dict.

    tio 3.8 lists rpcs as dicts; stringifying them blanked the status
    degauss.* line (bench D-6). Dicts stay whole in the session json."""
    if isinstance(entry, dict):
        return str(entry.get("name", ""))
    return str(entry)


def real_tio_backend(port):
    """The vendor device on the bench: tio-python's tldevice.Device."""
    try:
        import tldevice
    except Exception as e:
        raise DgConnectError(
            f"tio-python unavailable ({e}); run `pip install tio` (lab PC)")
    return tldevice.Device(port)


TIO_READER_EXIT_S = 3.0     # tio reads with a 1 s serial timeout


def release_tio_session(sess):
    """Tell a tio session's threads to stop, quietly.

    The reader leaves its read loop once `alive` is False and hands None
    to the decoder; raising SystemExit there (and in the heartbeat
    sender) ends each thread without a traceback and without reaching
    tio's os._exit paths.
    """
    def stop(*_a, **_k):
        raise SystemExit

    sess.alive = False
    proto = getattr(sess, "protocol", None)
    if proto is not None:
        decode = proto.decode_packet

        def decode_or_stop(packet):
            if packet is None or not sess.alive:
                raise SystemExit
            return decode(packet)

        proto.decode_packet = decode_or_stop
    sess.send = stop


TIO_SLIP_LIMIT_BYTES = 2000    # tio's reader exits the process above this


def guard_tio_session(sess, report):
    """Stop tio from ending the whole process; report instead.

    tio's reader thread calls os._exit(0) -- no exception, no cleanup,
    exit code 0 -- when (a) its SLIP buffer passes 2000 bytes, i.e. it fell
    ~0.17 s behind the 115200-baud stream (warn_overload), or (b) a serial
    read fails (recv_thread). The GUI died that way after the stream csv
    was saved (2026-11-11 008, 2026-11-12 001, 002: no traceback, no
    Windows crash event). (a) is only a lag: the buffer drains once the
    reader catches up, so it is reported and the reader carries on.
    (b) ends the reader thread alone (SystemExit); the session then sees
    the stream and status go quiet and fails with a record.
    `report(kind, detail)` is called from tio's reader thread.
    """
    def overload():
        report("overload", len(getattr(sess, "buffer", b"") or b""))

    def pub_overload():
        q = getattr(sess, "pub_queue", None)
        if q is not None and q.qsize() > 0.95 * (q.maxsize or TIO_QUEUE_ROWS):
            report("queue", q.qsize())

    sess.warn_overload = overload
    sess.pub_warn_overload = pub_overload
    recv = getattr(sess, "recv", None)
    if recv is None:
        return

    def recv_or_stop():
        try:
            return recv()
        except IOError as e:
            if getattr(sess, "alive", True):
                report("serial", str(e))
            raise SystemExit

    sess.recv = recv_or_stop


def _as_row(row):
    return tuple(row) if isinstance(row, (list, tuple)) else (row,)


class TwinleafDG:
    """Thin adapter over tio-python.

    Warnings go into `warnings` (a list the session record owns) and to
    ctx.warn. `backend(port)` returns the vendor device.
    """

    name = "tio"

    def __init__(self, port, ctx, warnings, backend=None):
        self.port = port
        self.ctx = ctx
        self.warnings = warnings
        self.backend = backend or real_tio_backend
        self.dev = None
        self.columns = []
        self._t_trig = None
        self._plan_s = 0.0
        self._stream_warned = False
        self._status_dead = False
        self._stream_iter = None
        self._stream_direct = None      # tio session, when drained directly
        self._stream_started = False
        self._queue_warned = False
        self._held = []                 # rows status() drained, for read_rows
        self.queue_peak = 0             # most rows seen waiting at a poll
        self._saw_active = False
        self.output_max_a = DG_OUTPUT_MAX_A
        # tio reader trouble that used to end the process (guard_tio_session)
        self.tio_trouble = {"overload": 0, "overload_peak_bytes": 0,
                            "queue": 0, "serial": None}

    def _warn(self, msg):
        self.ctx.warn(msg, self.warnings)

    def _tio_report(self, kind, detail):
        """From tio's reader thread: warn on the first of each kind, count
        the rest (summed up at close)."""
        t = self.tio_trouble
        stamp = time.strftime("%H:%M:%S")
        if kind == "overload":
            first = t["overload"] == 0
            t["overload"] += 1
            t["overload_peak_bytes"] = max(t["overload_peak_bytes"], detail)
            if first:
                self._warn(f"{stamp} tio's reader fell behind the DG stream "
                           f"({detail} bytes waiting; tio would have ended "
                           f"the program here). Carrying on; rows may have "
                           f"gaps")
        elif kind == "queue":
            if t["queue"] == 0:
                self._warn(f"{stamp} tio's stream queue >95% full ({detail}"
                           f" rows; tio would have ended the program here)")
            t["queue"] += 1
        elif kind == "serial":
            t["serial"] = f"{stamp} {detail}"
            self._warn(f"{stamp} DG serial read failed ({detail}); tio's "
                       f"reader stopped (tio would have ended the program "
                       f"here). Stream and status will go quiet")

    def connect(self):
        try:
            self.dev = self.backend(self.port)
        except DgConnectError:
            raise
        except Exception as e:
            raise DgConnectError(
                f"could not open DG on {self.port!r}: {e} -- close DG "
                f"Control / other serial clients (the port is exclusive)")
        sess = getattr(self.dev, "_tio", None)
        if sess is not None:
            guard_tio_session(sess, self._tio_report)
        info = {"backend": "tio", "port": self.port}
        for attr in ("desc", "name", "serial"):
            with contextlib.suppress(Exception):
                v = getattr(self.dev.dev, attr)()
                info[attr] = str(v)
        build = build_from_desc(info.get("desc"))
        if build:
            info["build"] = build
        # adopt the unit's own cap: it silently clamped a 9 A write to
        # 8.0 on the bench (D-8); refuse up front, not at readback
        with contextlib.suppress(Exception):
            self.output_max_a = float(
                self._rpc("degauss.waveform.current.max"))
            info["current_max_a"] = self.output_max_a
        info["rpcs"] = self._rpc_dump()
        return info

    def _rpc_dump(self):
        for probe in ("_tio", "_routes", "rpcs"):
            with contextlib.suppress(Exception):
                node = getattr(self.dev, probe)
                names = getattr(node, "rpc_names", None) or getattr(
                    node, "rpcs", None)
                if names:
                    # entries may be dicts (tio 3.8): keep whole,
                    # sort by extracted name
                    return sorted(list(names), key=rpc_name)
        self._warn("RPC list not readable through this tio version; run the "
                   "L0 dump once (itio console)")
        return None

    def _rpc(self, dotted, *args):
        node = self.dev
        for part in dotted.split("."):
            node = getattr(node, part)
        return node(*args)

    def get_waveform(self):
        out = {}
        for key in WAVEFORM_KEYS:
            try:
                out[key] = float(self._rpc(f"degauss.waveform.{key}"))
            except Exception as e:
                self._warn(f"read-back of degauss.waveform.{key} failed ({e})")
                out[key] = None
        return out

    def set_waveform(self, wave):
        for key, value in wave.items():
            self._rpc(f"degauss.waveform.{key}", float(value))

    def trigger(self):
        wave = self.get_waveform()
        # no full readback -> no trigger: unknown durations collapse the
        # time plan to ~15 s = declared done mid-taper
        missing = [k for k in WAVEFORM_KEYS if wave.get(k) is None]
        if missing:
            raise DgError(
                "refusing to trigger without a full waveform readback "
                f"(missing: {', '.join(missing)}) -- completion timing and "
                "the unplug cue depend on it")
        self._plan_s = dg_cycle_plan_s(wave["soaktime"], wave["duration"])
        self._saw_active = False
        self._rpc("degauss.trigger")
        self._t_trig = clock.monotonic()

    def abort(self):
        # unacknowledged abort = output state unknown; never report it as sent
        try:
            self._rpc("degauss.abort")
            return True
        except Exception as e:
            self._warn(f"ABORT RPC FAILED ({e}); DG output state is UNKNOWN")
            return False

    def status(self):
        if self._status_dead:
            return None
        try:
            if self._direct_ready():
                v = self._status_from_queue()
            else:
                # stream source, not RPC. flush=False is load-bearing: the
                # default drains the shared queue, ~25% waveform loss
                v = self.dev.status(samples=1, flush=False)
            if isinstance(v, (list, tuple)):
                v = v[-1] if v else None
            if v is None:
                return None
            code = int(v)
            if not status_is_idle(code):
                self._saw_active = True
            return code
        except Exception as e:
            self._status_dead = True
            self._warn(f"status polling unavailable through this tio version "
                       f"({e}); falling back to the time plan")
            return None

    def _direct_ready(self):
        """True when the stream is drained straight from tio's queue
        (starting it if need be)."""
        if self._stream_warned:
            return False
        if not self._stream_started:
            try:
                self._start_stream()
            except Exception:
                return False
        return self._stream_direct is not None

    def _status_from_queue(self):
        """The status column of the NEWEST row. tio's own dev.status()
        reads the OLDEST queued row and consumes it: with nobody else
        draining (after an abort) it lags by the whole backlog, up to
        ~2.5 s, and each call cost the record a row. The rows drained
        here are held for the next read_rows."""
        self._drain_queue(self._held)
        if not self._held:      # nothing waiting: wait for the next row
            self._held.append(_as_row(self._stream_direct.stream_read_raw(
                samples=1, flush=False, timeaxis=False,
                simplify_single=True)))
        row = self._held[-1]
        return row[self._status_index(len(row))]

    def _status_index(self, width):
        for i, c in enumerate(self.columns or []):
            if "status" in str(c).lower():
                return i
        return width - 1        # degauss.A, .V, .Ohm, status

    def read_rows(self, sink):
        """Append new stream rows into the caller-owned sink list.

        Caller-owned so rows drained before an interrupt survive (bench
        E-3). With tio's queue reachable, every row waiting is drained
        and nothing blocks; otherwise the iterator, bounded to
        STREAM_POLL_ROWS per call (D-5). The keep-alive write must
        raise; suppressed, the next read blocked forever."""
        if self._stream_warned:
            return
        try:
            if not self._stream_started:
                self._start_stream()
            if self._stream_direct is not None:
                if self._held:
                    sink.extend(self._held)
                    self._held = []
                self._drain_queue(sink)
            else:
                for row in itertools.islice(self._stream_iter,
                                            STREAM_POLL_ROWS):
                    sink.append(_as_row(row))
            if sink and not self.columns:
                self.columns = [f"c{i}" for i in range(len(sink[0]))]
        except Exception as e:
            self._stream_warned = True
            self._warn(f"waveform stream capture unavailable through this "
                       f"tio version ({e}); the cycle still runs, QC will be "
                       f"absent")

    def _start_stream(self):
        self._rpc("degauss.data.active", 1)
        tio = getattr(self.dev, "_tio", None)
        if (getattr(tio, "pub_queue", None) is not None
                and callable(getattr(tio, "stream_read_raw", None))):
            self._stream_direct = tio
        else:
            for probe in ("data.iter", "data.stream_iter", "stream_iter"):
                with contextlib.suppress(Exception):
                    node = self.dev
                    for part in probe.split("."):
                        node = getattr(node, part)
                    self._stream_iter = node()
                    break
            if self._stream_iter is None:
                raise RuntimeError("no known stream entry point")
            # one long-lived iterator: recreating with flush=True
            # discarded rows accumulated between calls (D-5)
        with contextlib.suppress(Exception):
            self.columns = [str(c) for c in self.dev.data.columnnames(False)]
        self._stream_started = True

    def _drain_queue(self, sink):
        """Read exactly the rows waiting in tio's queue: never blocks,
        never trips tio's os._exit overload check."""
        tio = self._stream_direct
        q = tio.pub_queue
        n = q.qsize()
        self.queue_peak = max(self.queue_peak, n)
        size = getattr(q, "maxsize", 0) or TIO_QUEUE_ROWS
        if n >= STREAM_QUEUE_WARN_FRAC * size and not self._queue_warned:
            self._queue_warned = True
            self._warn(f"DG stream queue {n}/{size} full at a poll: tio "
                       f"drops the oldest rows when it fills, so the "
                       f"stream may have gaps (QC rate check will show it)")
        for _ in range(n):
            sink.append(_as_row(tio.stream_read_raw(
                samples=1, flush=False, timeaxis=False,
                simplify_single=True)))

    def done(self):
        st = self.status()
        elapsed_done = (self._t_trig is None
                        or clock.monotonic() - self._t_trig >= self._plan_s)
        if st is None:
            return elapsed_done
        if not status_is_idle(st):
            return False
        # idle counts only after the cycle was seen active: status can
        # still read 0 for a poll or two right after trigger
        return self._saw_active or elapsed_done

    def stream_settings(self):
        """{key: value or None} for degauss.data.* (read-only)."""
        out = {}
        for key in STREAM_KEYS:
            try:
                v = self._rpc(f"degauss.data.{key}")
                out[key] = v if isinstance(v, (int, float, str)) else str(v)
            except Exception:
                out[key] = None
        return out

    def set_decimation(self, n):
        """Write degauss.data.decimation and return the read-back value
        (None if it cannot be read)."""
        self._rpc("degauss.data.decimation", int(n))
        try:
            return self._rpc("degauss.data.decimation")
        except Exception:
            return None

    def rpc_round_trip_s(self):
        """Real seconds for one read-only RPC (the waveform current), or
        None if it failed. Replies share the serial link with the stream:
        a backlog building up inside the unit would show as a growing
        round trip."""
        t0 = time.perf_counter()
        try:
            self._rpc("degauss.waveform.current")
        except Exception:
            return None
        return time.perf_counter() - t0

    def poll_sleep_s(self):
        return 0.5

    def close(self):
        """Release the serial port.

        tio's TIOSession.close() is a stub (`pass`): the port and its two
        threads stayed open, so in the GUI (one process, many runs) the
        next run's connect got 'access denied' on the COM port -- error
        10 (2026-11-06). The CLI never saw it: its process exits.
        Order matters: tio's reader calls os._exit(0) on a serial error,
        so the reader must be out of its read before the port closes.
        """
        dev, self.dev = self.dev, None
        if dev is None:
            return
        t = self.tio_trouble
        if t["overload"] > 1:
            self._warn(f"tio's reader fell behind {t['overload']} times this "
                       f"session (peak {t['overload_peak_bytes']} bytes "
                       f"waiting, limit {TIO_SLIP_LIMIT_BYTES})")
        sess = getattr(dev, "_tio", None)
        ser = getattr(sess, "serial", None)
        if sess is None or ser is None:
            with contextlib.suppress(Exception):
                dev.close()
            return
        release_tio_session(sess)
        reader = getattr(sess, "socket_recv_thread", None)
        if reader is not None:
            reader.join(TIO_READER_EXIT_S)
        if reader is not None and reader.is_alive():
            self._warn(f"the DG port {self.port} was not released (tio's "
                       "reader did not stop) -- restart the program "
                       "before the next degauss")
            return
        with contextlib.suppress(Exception):
            ser.close()
