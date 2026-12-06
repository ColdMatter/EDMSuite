"""One owner for the USB-6008 inside a process.

The USB-6008 runs one analog-input task at a time, whoever opens it. In
the GUI two things want it: the pressure monitor (ITR90 gauges, always)
and the EMF monitor (the pickup coil, during degauss cycles). This
service holds the single task and hands each user its channels:

    svc = Usb6008Service(daq, device="Dev2")
    svc.set_base({"ai1": 10.0, "ai2": 10.0}, fs=100.0, on_block=...)
    svc.start()
    client = svc.client("ai0", vrange=10.0, fs=2000.0)  # EMF joins
    client.open(); client.read(200); client.close()     # task rebuilt

When a channel joins or leaves, the task is rebuilt with every channel
at the highest rate asked for (a ~0.1 s gap), so the base channels keep
streaming through a degauss cycle. The task is stopped and restarted;
nothing else is reset. While the card is missing the service retries
every RETRY_S and says why (`error`).

Only one service is active per process (active()); bfield.lab.emf_daq
uses it when it is running on the same card and in the same lab mode
(simulated or bench), and opens the card directly otherwise.
"""

from __future__ import annotations

import contextlib
import queue
import threading

from bfield import clock

USB6008_AGGREGATE_HZ = 10_000.0
BLOCK_S = 0.1
RETRY_S = 5.0
JOIN_TIMEOUT_S = 10.0

_active = None
_active_lock = threading.Lock()


def active():
    return _active


class NIMultiDaq:
    """The real card through nidaqmx: one task, differential inputs,
    each with its own range."""

    def __init__(self, device):
        self.device = device
        self.task = None

    def open(self, channels, fs):
        """channels: [(input e.g. "ai1", vrange V), ...]."""
        from bfield.devices.daq import import_nidaqmx
        nidaqmx = import_nidaqmx()
        from nidaqmx.constants import AcquisitionType, TerminalConfiguration
        names = list(nidaqmx.system.System.local().devices.device_names)
        if self.device not in names:
            raise OSError(f"{self.device} not found (NI devices: {names}) -- "
                          f"is the USB-6008 plugged in?")
        task = nidaqmx.Task()
        try:
            for ch, vr in channels:
                task.ai_channels.add_ai_voltage_chan(
                    f"{self.device}/{ch}",
                    terminal_config=TerminalConfiguration.DIFF,
                    min_val=-vr, max_val=vr)
            task.timing.cfg_samp_clk_timing(
                rate=fs, sample_mode=AcquisitionType.CONTINUOUS,
                samps_per_chan=max(int(fs * 10), 100))
            task.start()
        except BaseException:
            with contextlib.suppress(Exception):
                task.close()
            raise
        self.task = task

    def read(self, n):
        import numpy as np
        data = self.task.read(number_of_samples_per_channel=n, timeout=5.0)
        return np.atleast_2d(np.asarray(data, dtype=float))

    def close(self):
        if self.task is not None:
            for release in (self.task.stop, self.task.close):
                with contextlib.suppress(BaseException):
                    release()
        self.task = None


class ServiceClient:
    """A channel of the shared task, with the methods EmfMonitor wants
    from a DAQ (open / read / close)."""

    def __init__(self, svc, channel, vrange, fs):
        self.svc = svc
        self.channel = channel
        self.vrange = vrange
        self.fs = fs
        self.q = queue.Queue()
        self.buf = None
        self.joined = False

    def open(self):
        self.svc._join(self)
        self.joined = True

    def read(self, n):
        import numpy as np
        parts = [] if self.buf is None else [self.buf]
        have = 0 if self.buf is None else len(self.buf)
        deadline = clock.monotonic() + 5.0
        while have < n:
            if self.svc.stopped:
                raise OSError("the USB-6008 service stopped")
            try:
                block = self.q.get(timeout=0.2)
            except queue.Empty:
                if clock.monotonic() > deadline:
                    raise OSError(f"no samples from the USB-6008 for 5 s "
                                  f"({self.svc.error or 'no error given'})")
                continue
            if isinstance(block, BaseException):
                raise block
            parts.append(block)
            have += len(block)
            deadline = clock.monotonic() + 5.0
        data = np.concatenate(parts)
        self.buf = data[n:] if len(data) > n else None
        return data[:n]

    def close(self):
        if self.joined:
            self.joined = False
            self.svc._leave(self)


class Usb6008Service:
    def __init__(self, daq, device="Dev2", sim=False, say=None):
        self.daq = daq
        self.device = device
        self.sim = bool(sim)
        self.say = say or (lambda msg: None)
        self.base = {}              # input -> vrange
        self.base_fs = 100.0
        self.on_block = None        # f(t_end, {input: samples}) for base
        self.clients = []
        self.error = None
        self.stopped = True
        self.fs = None              # the running task's rate
        self.channels = []          # the running task's inputs
        self._lock = threading.Lock()
        self._reconfig = threading.Event()
        self._configured = threading.Event()
        self._thread = None

    # -- set-up ----------------------------------------------------------

    def set_base(self, channels, fs, on_block):
        self.base = dict(channels)
        self.base_fs = float(fs)
        self.on_block = on_block

    def start(self):
        global _active
        with _active_lock:
            if _active is not None and _active is not self:
                raise RuntimeError("another USB-6008 service is running")
            _active = self
        self.stopped = False
        self._reconfig.set()
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="usb6008-service")
        self._thread.start()

    def stop(self):
        global _active
        self.stopped = True
        self._reconfig.set()
        if self._thread is not None:
            self._thread.join(timeout=10.0)
        with _active_lock:
            if _active is self:
                _active = None
        for c in list(self.clients):
            c.q.put(OSError("the USB-6008 service stopped"))

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def serves(self, device, sim):
        return (not self.stopped and self.device == device
                and self.sim == bool(sim))

    # -- clients ---------------------------------------------------------

    def client(self, channel, vrange, fs):
        return ServiceClient(self, channel, float(vrange), float(fs))

    def _plan(self, clients):
        chans = dict(self.base)
        fs = self.base_fs
        for c in clients:
            if c.channel in chans and c.channel not in self.base:
                raise OSError(f"{c.channel} is already in use")
            if c.channel in self.base:
                raise OSError(f"{c.channel} is a pressure gauge input")
            chans[c.channel] = c.vrange
            fs = max(fs, c.fs)
        if fs * len(chans) > USB6008_AGGREGATE_HZ:
            raise OSError(f"{len(chans)} inputs at {fs:g} S/s is "
                          f"{fs * len(chans):g} S/s, over the USB-6008's "
                          f"{USB6008_AGGREGATE_HZ:g} -- lower "
                          f"[emf_monitor] fs_hz to "
                          f"{USB6008_AGGREGATE_HZ / len(chans):g} or less")
        return sorted(chans.items()), fs

    def _join(self, client):
        if self.stopped:
            raise OSError("the USB-6008 service is not running")
        with self._lock:
            self._plan(self.clients + [client])     # refuse before touching
            self.clients.append(client)
            self._configured.clear()
            self._reconfig.set()
        if not self._configured.wait(JOIN_TIMEOUT_S):
            self._leave(client)
            raise OSError("the USB-6008 task was not rebuilt within "
                          f"{JOIN_TIMEOUT_S:g} s")
        if self.error:
            self._leave(client)
            raise OSError(self.error)

    def _leave(self, client):
        with self._lock:
            if client in self.clients:
                self.clients.remove(client)
                self._reconfig.set()

    # -- the reading thread ---------------------------------------------

    def _open(self):
        with self._lock:
            chans, fs = self._plan(self.clients)
            self._reconfig.clear()
        with contextlib.suppress(Exception):
            self.daq.close()
        self.daq.open(chans, fs)
        self.channels = [c for c, _ in chans]
        self.fs = fs
        if self.error:
            self.say(f"USB-6008 {self.device}: reading again")
        self.error = None

    def _loop(self):
        import numpy as np
        is_open = False
        while not self.stopped:
            if self._reconfig.is_set() or not is_open:
                try:
                    self._open()
                    is_open = True
                except Exception as e:
                    is_open = False
                    msg = f"{type(e).__name__}: {e}"
                    if msg != self.error:
                        self.say(f"USB-6008 {self.device}: {msg} -- "
                                 f"retrying every {RETRY_S:g} s")
                    self.error = msg
                    self._configured.set()      # a joiner sees the error
                    end = clock.monotonic() + RETRY_S
                    while not self.stopped and clock.monotonic() < end:
                        if self._reconfig.is_set() and self.clients:
                            break
                        clock.sleep(0.1)
                    continue
                self._configured.set()
            try:
                n = max(int(self.fs * BLOCK_S), 1)
                data = self.daq.read(n)
            except Exception as e:
                is_open = False
                self.error = f"read failed: {type(e).__name__}: {e}"
                self.say(f"USB-6008 {self.device}: {self.error}")
                for c in list(self.clients):
                    c.q.put(OSError(self.error))
                continue
            t_end = clock.time()
            blocks = {ch: np.asarray(data[k]) for k, ch in
                      enumerate(self.channels)}
            for c in list(self.clients):
                if c.channel in blocks:
                    c.q.put(blocks[c.channel])
            if self.on_block is not None and self.base:
                try:
                    self.on_block(t_end, {ch: blocks[ch] for ch in self.base
                                          if ch in blocks})
                except Exception as e:      # a logger must not stop reading
                    self.say(f"pressure log: {type(e).__name__}: {e}")
        with contextlib.suppress(Exception):
            self.daq.close()
