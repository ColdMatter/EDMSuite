"""Pressure monitor: Leybold ITR90 gauges on the USB-6008, logged.

The gauges' analog outputs are read continuously through the shared
USB-6008 task (bfield.devices.usb6008_service), averaged over
interval_s and appended to ONE CSV per recording (Start to Stop, however
many days it runs), in the start day's folder of the dated layout:

    <data_root>/<Mon YYYY>/<DD>/pressure_<YYYY-MM-DD_HHMMSS>.csv
    time_iso,unix_s,<name>_V,<name>_mbar,...,n_samples

A row that can't be written (Box holding the file, say) is kept and
written with the next one, so a long recording loses nothing.

A degauss cycle's EMF monitor joins the same task, so the log runs on
through it. Config: [pressure] in config/lab.toml.
"""

from __future__ import annotations

import math
import os
import threading

from bfield import clock
from bfield.devices import itr90, minivac
from bfield.errors import ConfigError
from bfield.io.files import day_dir

PRESSURE_DEFAULTS = {"device": "Dev2", "vrange_V": 10.0, "fs_hz": 100.0,
                     "interval_s": 10.0, "autostart": False,
                     "gauges": [{"name": "Gauge1", "input": "ai1"},
                                {"name": "Gauge2", "input": "ai2"}]}
USB6008_VRANGES = (1.0, 2.0, 5.0, 10.0, 20.0)


def pressure_config(config):
    sec = (config.section("pressure") if hasattr(config, "section")
           else (config or {}).get("pressure")) or {}
    c = dict(PRESSURE_DEFAULTS)
    c.update({k: v for k, v in sec.items() if v is not None})
    c["vrange_V"] = float(c["vrange_V"])
    c["fs_hz"] = float(c["fs_hz"])
    c["interval_s"] = float(c["interval_s"])
    if c["vrange_V"] not in USB6008_VRANGES:
        raise ConfigError(f"[pressure] vrange_V {c['vrange_V']:g} is not a "
                          f"USB-6008 range {USB6008_VRANGES}")
    if not 1.0 <= c["fs_hz"] <= 1000.0:
        raise ConfigError("[pressure] fs_hz must be 1-1000 S/s")
    if c["interval_s"] < 0.5:
        raise ConfigError("[pressure] interval_s must be >= 0.5 s")
    c["gauges"] = check_gauges(c["gauges"])
    return c


GAUGE_INPUTS = ("ai0", "ai1", "ai2", "ai3")     # USB-6008 differential

# type -> (shown as, logged unit, volts -> value, volts -> state,
#          CSV header note)
GAUGE_TYPES = {
    "itr90": ("ITR90", "mbar", itr90.mbar_from_volts, itr90.state,
              "Leybold ITR90, p = 10^((U-7.75)/0.75) mbar"),
    "ion_pump": ("Ion pump (MiniVac)", "mA", minivac.ma_from_volts,
                 minivac.state,
                 "Varian MiniVac ion pump current, 1 V = 1 mA (no pressure)"),
}


def gauge_reading(gtype, u):
    """(value in the type's unit, state) for a mean voltage u."""
    _label, _unit, conv, st, _note = GAUGE_TYPES[gtype]
    return conv(u), st(u)


def check_gauges(gauges_in):
    """[{name, input, type}] checked: names set, inputs ai0..ai3, none
    twice, type one of GAUGE_TYPES (default itr90)."""
    gauges, seen = [], set()
    for g in gauges_in:
        name, inp = str(g.get("name", "")).strip(), str(g.get("input", ""))
        gtype = str(g.get("type") or "itr90")
        if not name or inp not in GAUGE_INPUTS:
            raise ConfigError(f"[pressure] gauge {g!r}: needs a name and an "
                              f"input ai0..ai3 (USB-6008 differential)")
        if gtype not in GAUGE_TYPES:
            raise ConfigError(f"[pressure] gauge {name}: type {gtype!r} is "
                              f"not one of {', '.join(GAUGE_TYPES)}")
        if inp in seen:
            raise ConfigError(f"[pressure] input {inp} used twice")
        if name in {x["name"] for x in gauges}:
            raise ConfigError(f"[pressure] gauge name {name} used twice")
        seen.add(inp)
        gauges.append({"name": name, "input": inp, "type": gtype})
    if not gauges:
        raise ConfigError("[pressure] no gauges")
    return gauges


def pressure_file(data_root):
    """A new recording's file: named by its start, in today's folder."""
    return os.path.join(day_dir(data_root), "pressure_"
                        + clock.strftime("%Y-%m-%d_%H%M%S") + ".csv")


class PressureLog:
    """Averages the gauge blocks into one row per interval; appends the
    row to this recording's CSV (fixed at start) and hands it to `on_row`
    (the GUI panel)."""

    def __init__(self, cfg, data_root, on_row=None, say=None):
        self.cfg = cfg
        self.data_root = data_root
        self.on_row = on_row or (lambda row: None)
        self.say = say or (lambda msg: None)
        self.inputs = [g["input"] for g in cfg["gauges"]]
        self.names = [g["name"] for g in cfg["gauges"]]
        self._lock = threading.Lock()
        self._reset(None)
        self.path = pressure_file(data_root)
        self._pending = []          # rows not yet on disk
        self._told = False
        self.last = None

    def _reset(self, t):
        self.sums = {i: 0.0 for i in self.inputs}
        self.n = {i: 0 for i in self.inputs}
        iv = self.cfg["interval_s"]
        self.t_close = (None if t is None
                        else (math.floor(t / iv) + 1) * iv)

    def on_block(self, t_end, blocks):
        """Called by the service's thread with {input: samples}."""
        row = None
        with self._lock:
            if self.t_close is None:
                self._reset(t_end)
            for i in self.inputs:
                b = blocks.get(i)
                if b is not None and len(b):
                    self.sums[i] += float(b.sum())
                    self.n[i] += len(b)
            if t_end >= self.t_close:
                row = self._row(self.t_close)
                self._reset(t_end)
        if row is not None:
            self._write(row)
            self.last = row
            self.on_row(row)

    def _row(self, t):
        import datetime
        row = {"unix_s": t, "time_iso": datetime.datetime.fromtimestamp(
                   t).strftime("%Y-%m-%dT%H:%M:%S"),
               "n_samples": min(self.n.values()) if self.n else 0,
               "gauges": []}
        for g in self.cfg["gauges"]:
            i = g["input"]
            u = self.sums[i] / self.n[i] if self.n[i] else float("nan")
            value, st = gauge_reading(g["type"], u)
            unit = GAUGE_TYPES[g["type"]][1]
            entry = {"name": g["name"], "input": i, "type": g["type"],
                     "V": u, "value": value, "unit": unit, "state": st}
            if unit == "mbar":
                entry["mbar"] = value
            row["gauges"].append(entry)
        return row

    def _write(self, row):
        path = self.path
        self._pending.append(row)
        new = not os.path.exists(path)
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "a", newline="\n", encoding="utf-8") as fh:
                if new:
                    gs = self.cfg["gauges"]
                    fh.write(f"# gauges on the USB-6008 "
                             f"({self.cfg['device']}), mean over "
                             f"{self.cfg['interval_s']:g} s; "
                             + "; ".join(
                                 f"{g['name']} ({g['input']}): "
                                 f"{GAUGE_TYPES[g['type']][4]}"
                                 for g in gs) + "\n")
                    fh.write("time_iso,unix_s,"
                             + ",".join(
                                 f"{g['name']}_V,{g['name']}_"
                                 f"{GAUGE_TYPES[g['type']][1]}"
                                 for g in gs)
                             + ",n_samples\n")
                for r in self._pending:
                    cells = [r["time_iso"], f"{r['unix_s']:.1f}"]
                    for g in r["gauges"]:
                        cells += [f"{g['V']:.4f}", f"{g['value']:.4g}"]
                    cells.append(str(r["n_samples"]))
                    fh.write(",".join(cells) + "\n")
            self._pending = []
            if not self._told:
                self.say(f"pressure log: {path}")
                self._told = True
        except OSError as e:
            self.say(f"pressure log not written ({len(self._pending)} "
                     f"row(s) kept, retried with the next): {e}")


def read_pressure_file(path, names):
    """(unix_s list, {name: value list}) from a pressure CSV: mbar for
    an ITR90, mA for an ion pump."""
    import csv
    t, p = [], {n: [] for n in names}
    if not os.path.exists(path):
        return t, p
    with open(path, encoding="utf-8") as fh:
        rows = csv.DictReader(line for line in fh if not line.startswith("#"))
        for r in rows:
            try:
                t.append(float(r["unix_s"]))
                for n in names:
                    p[n].append(float(r.get(f"{n}_mbar")
                                      or r.get(f"{n}_mA") or "nan"))
            except (TypeError, ValueError, KeyError):
                continue
    return t, p


def start_pressure_monitor(config, *, sim, data_root, world=None,
                           on_row=None, say=None, interval_s=None,
                           gauges=None):
    """Start the shared USB-6008 service with the gauges as its base
    channels; returns (service, log). interval_s and gauges
    ([{name, input}]) override the config's.
    Raises ConfigError on a bad [pressure] section, RuntimeError if a
    service already runs."""
    from bfield.devices.usb6008_service import NIMultiDaq, Usb6008Service
    cfg = pressure_config(config)
    if interval_s is not None:
        if float(interval_s) < 0.5:
            raise ConfigError("pressure interval must be >= 0.5 s")
        cfg["interval_s"] = float(interval_s)
    if gauges is not None:
        cfg["gauges"] = check_gauges(gauges)
    if sim:
        from bfield.devices.simulated import SimUsb6008Multi
        daq = SimUsb6008Multi(world, cfg["device"])
    else:
        daq = NIMultiDaq(cfg["device"])
    log = PressureLog(cfg, data_root, on_row=on_row, say=say)
    svc = Usb6008Service(daq, device=cfg["device"], sim=sim, say=say)
    svc.set_base({g["input"]: cfg["vrange_V"] for g in cfg["gauges"]},
                 cfg["fs_hz"], log.on_block)
    svc.start()
    return svc, log
