"""EMF monitor: a free pickup coil on the shield, read by the USB-6008
while the degausser runs. A second measurement of the wall flux:
Phi(t) = -(1/N) * integral(EMF dt), next to the drive coil's (V - R I).

Optional by design. Turned on by [emf_monitor] enabled in
config/lab.toml, or per run (--emf / --no-emf, the GUI box). If the
card is missing, the NI driver is absent or the read dies mid-cycle,
the cycle carries on: the session says why and keeps what was read.

One file per cycle beside stream_cNN.csv:

    emf_cNN.csv    # comment header (device, fs, turns, start times),
                   # then t_s,emf_V; t_s counts from the DG trigger on the
                   # PC monotonic clock (negative = before the trigger)

The reading runs on a thread, not a child process: a DAQmx read waits
in C with the GIL released, so it does not starve tio's serial thread
(which a matplotlib draw does, see degauss_cycle._save_figure).
"""

from __future__ import annotations

import contextlib
import os
import threading

from bfield import clock
from bfield.errors import ConfigError

EMF_DEFAULTS = {"enabled": False, "device": "Dev2", "channel": "ai0",
                "vrange_V": 10.0, "fs_hz": 2000.0, "pickup_turns": 1,
                "tail_s": 2.0}
USB6008_VRANGES = (1.0, 2.0, 5.0, 10.0, 20.0)      # differential, +/- V
USB6008_MAX_HZ = 10_000.0
BLOCK_S = 0.1                                      # one read = 0.1 s


def emf_config(config):
    """[emf_monitor] merged over the defaults, checked."""
    sec = {}
    if config is not None:
        sec = (config.section("emf_monitor") if hasattr(config, "section")
               else (config or {}).get("emf_monitor")) or {}
    c = dict(EMF_DEFAULTS)
    c.update({k: v for k, v in sec.items() if v is not None})
    c["vrange_V"] = float(c["vrange_V"])
    c["fs_hz"] = float(c["fs_hz"])
    c["pickup_turns"] = int(c["pickup_turns"])
    c["tail_s"] = float(c["tail_s"])
    if c["vrange_V"] not in USB6008_VRANGES:
        raise ConfigError(f"[emf_monitor] vrange_V {c['vrange_V']:g} is not "
                          f"one of the USB-6008's differential ranges "
                          f"{USB6008_VRANGES}")
    if not 10.0 <= c["fs_hz"] <= USB6008_MAX_HZ:
        raise ConfigError(f"[emf_monitor] fs_hz {c['fs_hz']:g} outside "
                          f"10-{USB6008_MAX_HZ:g} S/s (USB-6008)")
    if c["pickup_turns"] < 1:
        raise ConfigError("[emf_monitor] pickup_turns must be >= 1")
    return c


class NIEmfDaq:
    """The USB-6008, one differential input, continuous."""

    def __init__(self, device, channel, vrange, fs):
        self.device, self.channel = device, channel
        self.vrange, self.fs = vrange, fs
        self.task = None

    def open(self):
        from bfield.devices.daq import import_nidaqmx
        nidaqmx = import_nidaqmx()
        from nidaqmx.constants import AcquisitionType, TerminalConfiguration
        names = list(nidaqmx.system.System.local().devices.device_names)
        if self.device not in names:
            raise OSError(f"{self.device} not found (NI devices: {names}) -- "
                          f"is the USB-6008 plugged in?")
        task = nidaqmx.Task()
        try:
            task.ai_channels.add_ai_voltage_chan(
                f"{self.device}/{self.channel}",
                terminal_config=TerminalConfiguration.DIFF,
                min_val=-self.vrange, max_val=self.vrange)
            task.timing.cfg_samp_clk_timing(
                rate=self.fs, sample_mode=AcquisitionType.CONTINUOUS,
                samps_per_chan=int(self.fs * 10))
            task.start()
        except BaseException:
            with contextlib.suppress(Exception):
                task.close()
            raise
        self.task = task

    def read(self, n):
        import numpy as np
        return np.asarray(self.task.read(number_of_samples_per_channel=n,
                                         timeout=5.0), dtype=float)

    def close(self):
        if self.task is not None:
            for release in (self.task.stop, self.task.close):
                with contextlib.suppress(BaseException):
                    release()
        self.task = None


class EmfMonitor:
    """One cycle's pickup-coil record. start() before the trigger,
    mark_trigger() at it, stop() after the cycle. Never raises out of
    those three: a failure becomes self.error and the cycle goes on."""

    def __init__(self, daq, path, cfg, say=None):
        self.daq = daq
        self.path = path
        self.cfg = cfg
        self.say = say or (lambda tag, msg: None)
        self.error = None
        self.n = 0
        self.t_open = None          # monotonic s at the first sample
        self.t_trigger = None
        self.started_iso = None
        self._stop = threading.Event()
        self._thread = None
        self._fh = None
        self._samples = []          # numpy blocks, appended by the thread
        self._n_read = 0
        self._shown = 0             # blocks already handed to new_samples
        self._shown_n = 0
        self._peak = 0.0
        self._sumsq = 0.0

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        try:
            self.daq.open()
            # the task is already sampling: the first sample is now
            self.t_open = clock.monotonic()
            self.started_iso = clock.iso_now()
            self._fh = open(self.path + ".part", "w", newline="\n",
                            encoding="utf-8")
        except Exception as e:
            self._fail(f"could not start ({type(e).__name__}: {e})")
            with contextlib.suppress(Exception):
                self.daq.close()
            return False
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="emf-monitor")
        self._thread.start()
        return True

    def mark_trigger(self):
        self.t_trigger = clock.monotonic()

    def _t0(self):
        return (0.0 if self.t_trigger is None or self.t_open is None
                else self.t_trigger - self.t_open)

    def new_samples(self):
        """(t_s, emf_V) read since the last call, t from the trigger
        mark; for a live plot. Safe while the thread runs (it only
        appends whole blocks)."""
        import numpy as np
        n = len(self._samples)
        if n <= self._shown:
            return np.zeros(0), np.zeros(0)
        v = np.concatenate(self._samples[self._shown:n])
        self._shown = n
        t = (self._shown_n + np.arange(len(v))) / self.cfg["fs_hz"] - self._t0()
        self._shown_n += len(v)
        return t, v

    def _fail(self, msg):
        if self.error is None:
            self.error = msg

    def _loop(self):
        n_block = max(int(self.cfg["fs_hz"] * BLOCK_S), 1)
        import numpy as np
        try:
            while not self._stop.is_set():
                block = np.asarray(self.daq.read(n_block),
                                   dtype=float).ravel()
                if not block.size:
                    continue
                self._peak = max(self._peak, float(np.max(np.abs(block))))
                self._sumsq += float(np.dot(block, block))
                self._n_read += block.size
                self._samples.append(block)
        except Exception as e:
            self._fail(f"read stopped after {self._n_read} samples "
                       f"({type(e).__name__}: {e})")

    def stop(self):
        """Stop, write emf_cNN.csv; returns the record dict."""
        if self._thread is not None:
            with contextlib.suppress(Exception):
                clock.sleep(float(self.cfg.get("tail_s", 0.0)))
            self._stop.set()
            self._thread.join(timeout=10.0)
            if self._thread.is_alive():
                self._fail("the read thread did not stop within 10 s")
        with contextlib.suppress(Exception):
            self.daq.close()
        import numpy as np
        samples = (np.concatenate(self._samples) if self._samples
                   else np.zeros(0))
        self.n = len(samples)
        name = None
        if self._fh is not None:
            try:
                self._write(samples)
                self._fh.close()
                os.replace(self.path + ".part", self.path)
                name = os.path.basename(self.path)
            except OSError as e:
                self._fail(f"file not written ({e})")
                with contextlib.suppress(Exception):
                    self._fh.close()
        fs = self.cfg["fs_hz"]
        rec = {"file": name, "n_samples": self.n,
               "seconds": round(self.n / fs, 2), "fs_hz": fs,
               "device": self.cfg["device"], "channel": self.cfg["channel"],
               "vrange_V": self.cfg["vrange_V"],
               "pickup_turns": self.cfg["pickup_turns"],
               "started": self.started_iso,
               "trigger_offset_s": (None if self.t_trigger is None
                                    or self.t_open is None
                                    else round(self.t_trigger - self.t_open,
                                               4)),
               "peak_V": round(self._peak, 5),
               "rms_V": (round((self._sumsq / self.n) ** 0.5, 5)
                         if self.n else None),
               "rail_fraction": (round(self._peak / self.cfg["vrange_V"], 3)
                                 if self.n else None),
               "error": self.error}
        return rec

    def _write(self, samples):
        fs = self.cfg["fs_hz"]
        t0 = self._t0()
        c = self.cfg
        fh = self._fh
        fh.write(f"# EMF monitor (pickup coil), {c['device']}/{c['channel']} "
                 f"differential, +/-{c['vrange_V']:g} V\n")
        fh.write(f"# fs_hz={fs:g} pickup_turns={c['pickup_turns']} "
                 f"started={self.started_iso} "
                 f"trigger_offset_s={t0:.4f}\n")
        fh.write("# t_s counts from the DG trigger (PC monotonic clock)\n")
        fh.write("t_s,emf_V\n")
        import numpy as np
        t = np.arange(len(samples)) / fs - t0
        np.savetxt(fh, np.column_stack([t, samples]), fmt=("%.5f", "%.6g"),
                   delimiter=",")


def open_emf_monitor(lab, cfg, path, say=None):
    """An EmfMonitor on the lab's card (simulated or real)."""
    daq = lab.emf_daq(cfg)
    return EmfMonitor(daq, path, cfg, say=say)
