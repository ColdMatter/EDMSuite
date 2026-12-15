"""The GUI's Pressure tab: Leybold ITR90 gauges on the USB-6008.

`controls` (a box the main window puts in its left column): the mean
interval, Start / Stop of the pressure monitor
(bfield.operations.pressure_monitor), the latest reading of each gauge
and the recording's file. The widget itself: this recording's pressures
on a log axis (the right-hand Pressure tab). The monitor follows the GUI's
lab: simulated gauges in the simulated lab, the real card at the bench.
While it runs it owns the USB-6008; a degauss cycle's EMF monitor shares
its task, so the log keeps going through the cycle.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from bfield.errors import BFieldError
from bfield.operations.pressure_monitor import GAUGE_INPUTS, GAUGE_TYPES

COLOURS = ["#1e88e5", "#e53935", "#43a047", "#8e24aa"]


def fmt_mbar(p):
    return "--" if p is None or not math.isfinite(p) else f"{p:.2e} mbar"


def fmt_ma(i):
    return "--" if i is None or not math.isfinite(i) else f"{i:.3g} mA"


class _Signals(QObject):
    row = Signal(object)
    message = Signal(str)


class PressurePanel(QWidget):
    def __init__(self, config, lab_mode, say=None, parent=None):
        """lab_mode() -> (sim: bool, data_root: str, world or None)."""
        import pyqtgraph as pg
        super().__init__(parent)
        self.config = config
        self.lab_mode = lab_mode
        self.say = say or (lambda msg, level="info": None)
        self.svc = None
        self.log = None
        self.mode = None
        self.sig = _Signals()
        self.sig.row.connect(self._on_row)
        self.sig.message.connect(lambda m: self.say(f"[pressure] {m}", "info"))

        # settings, Start / Stop and the latest readings: a box the main
        # window puts in its left column; this widget itself is the plot
        self.controls = QGroupBox("Pressure monitor (ITR90 gauges)")
        cl = QVBoxLayout(self.controls)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Mean every"))
        self.interval = QDoubleSpinBox()
        self.interval.setRange(0.5, 3600)
        self.interval.setDecimals(1)
        self.interval.setSuffix(" s")
        try:
            from bfield.operations.pressure_monitor import pressure_config
            self.interval.setValue(pressure_config(config)["interval_s"])
        except BFieldError:
            self.interval.setValue(10.0)
        self.interval.setToolTip("One row per interval in the recording's "
                                 "CSV ([pressure] interval_s by default)")
        bar.addWidget(self.interval)
        self.start_btn = QPushButton("Start")
        self.start_btn.setToolTip(
            "Read the ITR90 gauges on the USB-6008 ([pressure] in "
            "config/lab.toml) and log them to one file for this whole "
            "recording, pressure_<start date_time>.csv, until Stop")
        self.start_btn.clicked.connect(self.start)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop)
        bar.addWidget(self.start_btn)
        bar.addWidget(self.stop_btn)
        bar.addStretch(1)
        cl.addLayout(bar)
        # how many gauges; for each, its type and the USB-6008 input it
        # is wired to (one grid row per gauge)
        try:
            from bfield.operations.pressure_monitor import pressure_config
            cfg_gauges = pressure_config(config)["gauges"]
        except BFieldError:
            cfg_gauges = [{"name": "Gauge1", "input": "ai1",
                           "type": "itr90"}]
        gbar = QHBoxLayout()
        gbar.addWidget(QLabel("Gauges"))
        self.n_gauges = QSpinBox()
        self.n_gauges.setRange(1, len(GAUGE_INPUTS))
        self.n_gauges.setToolTip("How many gauges to read ([pressure] "
                                 "gauges by default)")
        gbar.addWidget(self.n_gauges)
        gbar.addStretch(1)
        cl.addLayout(gbar)
        grid = QGridLayout()
        self.gauge_inputs = []          # (name, label, input box, type box)
        used = {x["input"] for x in cfg_gauges}
        for k in range(len(GAUGE_INPUTS)):
            g = (cfg_gauges[k] if k < len(cfg_gauges)
                 else {"name": f"Gauge{k + 1}", "input": None,
                       "type": "itr90"})
            box = QComboBox()
            box.addItems(GAUGE_INPUTS)
            box.setCurrentText(g["input"] or next(
                (i for i in GAUGE_INPUTS if i not in used), "ai0"))
            box.setToolTip(f"{g['name']}: USB-6008 differential input "
                           f"(aiN+ / aiN+4 -)")
            tbox = QComboBox()
            for key, spec in GAUGE_TYPES.items():
                tbox.addItem(spec[0], key)
            tbox.setCurrentIndex(max(0, tbox.findData(g["type"])))
            tbox.setToolTip("ITR90: pressure (mbar). Ion pump (MiniVac): "
                            "pump current only, 1 V = 1 mA")
            lbl = QLabel(f"{g['name']}:")
            grid.addWidget(lbl, k, 0)
            grid.addWidget(tbox, k, 1)
            grid.addWidget(box, k, 2)
            self.gauge_inputs.append((g["name"], lbl, box, tbox))
        grid.setColumnStretch(3, 1)
        cl.addLayout(grid)
        self.n_gauges.valueChanged.connect(self._show_gauge_rows)
        self.n_gauges.setValue(min(len(cfg_gauges), len(GAUGE_INPUTS)))
        self._show_gauge_rows()
        self.values = QHBoxLayout()
        cl.addLayout(self.values)
        self.state = QLabel("stopped")
        self.state.setWordWrap(True)
        self.state.setTextInteractionFlags(Qt.TextSelectableByMouse)
        cl.addWidget(self.state)

        lay = QVBoxLayout(self)
        self.value_labels = {}
        self.plot = pg.PlotWidget(background="w",
                                  axisItems={"bottom": pg.DateAxisItem()})
        self.plot.setLogMode(y=True)
        self.plot.showGrid(x=True, y=True, alpha=0.3)
        self.plot.setLabel("left", "pressure (mbar)")
        from bfield.gui.plot_export import legend_outside
        legend_outside(self.plot, where="bottom")
        lay.addWidget(self.plot, 1)
        # ion pump current: linear (it can read negative); shown only
        # when a gauge is an ion pump
        self.iplot = pg.PlotWidget(background="w",
                                   axisItems={"bottom": pg.DateAxisItem()})
        self.iplot.showGrid(x=True, y=True, alpha=0.3)
        self.iplot.setLabel("left", "ion pump current (mA)")
        legend_outside(self.iplot, where="bottom")
        self.iplot.setXLink(self.plot)
        self.iplot.hide()
        lay.addWidget(self.iplot, 1)
        self.types = {}
        self.curves = {}
        self.data = {}
        # the card can vanish between readings: say so without waiting
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._check_error)
        self.timer.start(2000)

    def _check_error(self):
        if self.svc is not None and self.svc.error:
            self.state.setText(f"ERROR: {self.svc.error} (retrying)")

    def _show_gauge_rows(self, *_):
        n = self.n_gauges.value()
        for k, (_name, lbl, box, tbox) in enumerate(self.gauge_inputs):
            for w in (lbl, box, tbox):
                w.setVisible(k < n)

    def chosen_gauges(self):
        """[{name, input, type}] from the Gauges controls."""
        return [{"name": name, "input": box.currentText(),
                 "type": tbox.currentData()}
                for name, _lbl, box, tbox in
                self.gauge_inputs[:self.n_gauges.value()]]

    def _set_editable(self, on):
        ws = [self.interval, self.n_gauges]
        for _n, _l, box, tbox in self.gauge_inputs:
            ws += [box, tbox]
        for w in ws:
            w.setEnabled(on)

    # -- start / stop ----------------------------------------------------

    @property
    def running(self):
        return self.svc is not None

    def _setup_gauges(self, cfg):
        import pyqtgraph as pg
        for lbl in self.value_labels.values():
            lbl.deleteLater()
        self.value_labels = {}
        self.plot.clear()
        self.iplot.clear()
        self.curves = {}
        self.data = {}
        self.types = {}
        big = QFont()
        big.setPointSize(13)
        big.setBold(True)
        for k, g in enumerate(cfg["gauges"]):
            n = g["name"]
            lbl = QLabel(f"{n} ({g['input']}): --")
            lbl.setFont(big)
            self.values.addWidget(lbl)
            self.value_labels[n] = lbl
            target = self.iplot if g["type"] == "ion_pump" else self.plot
            self.curves[n] = target.plot(
                pen=pg.mkPen(COLOURS[k % len(COLOURS)], width=1.5), name=n)
            self.data[n] = ([], [])
            self.types[n] = g["type"]
        self.iplot.setVisible("ion_pump" in self.types.values())
        self.plot.setVisible(any(t != "ion_pump"
                                 for t in self.types.values()))

    def start(self):
        if self.running:
            return True
        from bfield.operations.pressure_monitor import (check_gauges,
                                                        pressure_config,
                                                        start_pressure_monitor)
        sim, root, world = self.lab_mode()
        try:
            cfg = pressure_config(self.config)
            cfg["interval_s"] = self.interval.value()
            cfg["gauges"] = check_gauges(self.chosen_gauges())
            self._setup_gauges(cfg)
            # a new recording, a new file: the plot starts empty
            self._redraw()
            self.svc, self.log = start_pressure_monitor(
                self.config, sim=sim, data_root=root, world=world,
                on_row=self.sig.row.emit, say=self.sig.message.emit,
                interval_s=cfg["interval_s"], gauges=cfg["gauges"])
        except (BFieldError, RuntimeError, OSError) as e:
            self.svc = None
            self.state.setText(f"not started: {e}")
            self.say(f"[pressure] not started: {e}", "warn")
            return False
        self.mode = sim
        self.cfg = cfg
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._set_editable(False)
        where = "simulated" if sim else f"USB-6008 {cfg['device']}"
        self.state.setText(f"running ({where}), every "
                           f"{cfg['interval_s']:g} s -- waiting for the "
                           f"first reading\nfile: {self.log.path}")
        self.say(f"[pressure] monitor started ({where}); the EMF monitor "
                 f"shares this card while it runs", "info")
        return True

    def stop(self):
        if not self.running:
            return
        svc, self.svc = self.svc, None
        svc.stop()
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self._set_editable(True)
        path = self.log.path if self.log else None
        self.state.setText("stopped" + (f"\nlast file: {path}" if path
                                        else ""))
        self.say("[pressure] monitor stopped", "info")

    def restart_if_running(self):
        """The GUI's lab changed: follow it."""
        if self.running:
            self.stop()
            self.start()

    # -- readings --------------------------------------------------------

    def _on_row(self, row):
        for g in row["gauges"]:
            n = g["name"]
            if n not in self.data:
                continue
            ts, ps = self.data[n]
            ts.append(row["unix_s"])
            ps.append(g["value"])
            words = (fmt_mbar(g["value"]) if g["unit"] == "mbar"
                     else fmt_ma(g["value"]))
            if g["state"] != "ok":
                words += f" ({g['state']}, {g['V']:.3f} V)"
            self.value_labels[n].setText(f"{n}: {words}")
        err = self.svc.error if self.svc is not None else None
        self.state.setText(
            (f"ERROR: {err}" if err else "running")
            + f" -- last {row['time_iso'][11:]}"
            + (f"\nfile: {self.log.path}" if self.log and self.log.path
               else ""))
        self._redraw()

    def _redraw(self):
        import numpy as np
        for n, (ts, ps) in self.data.items():
            t = np.asarray(ts, dtype=float)
            p = np.asarray(ps, dtype=float)
            # log axis for pressures; the ion pump's linear axis keeps
            # its negative readings
            ok = np.isfinite(p) & ((p > 0) | (self.types.get(n)
                                              == "ion_pump"))
            self.curves[n].setData(t[ok], p[ok])
