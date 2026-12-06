"""Pressure monitor (ITR90 on the USB-6008) and its sharing of the card
with the degauss EMF monitor -- simulated lab only."""

import csv
import json
import math
import os

import pytest

from bfield import clock
from bfield.config import LabConfig
from bfield.devices.itr90 import mbar_from_volts, state, volts_from_mbar
from bfield.devices.usb6008_service import active
from bfield.operations.degauss_cycle import DegaussSession, DegaussSettings
from bfield.operations.pressure_monitor import (PressureLog, pressure_config,
                                                start_pressure_monitor)


def test_itr90_conversion():
    assert mbar_from_volts(7.75) == pytest.approx(1.0)
    assert mbar_from_volts(0.774) == pytest.approx(5e-10, rel=0.01)
    assert mbar_from_volts(10.0) == pytest.approx(1000, rel=0.01)
    assert math.isnan(mbar_from_volts(0.2))
    assert volts_from_mbar(1e-6) == pytest.approx(3.25)
    assert (state(0.2), state(0.6), state(5.0), state(10.4)) == (
        "error", "under", "ok", "over")


def wait_rows(log, n, real_s=30.0):
    import time
    t_end = time.monotonic() + real_s
    rows = []
    while time.monotonic() < t_end:
        if log.last is not None and (not rows or rows[-1] is not log.last):
            rows.append(log.last)
            if len(rows) >= n:
                return rows
        time.sleep(0.02)
    raise AssertionError(f"only {len(rows)} pressure rows")


def csv_rows(log):
    with open(log.path, encoding="utf-8") as fh:
        return list(csv.DictReader(r for r in fh if not r.startswith("#")))


@pytest.fixture
def pressure(sim_lab):
    started = []

    def make(speed=60.0, **inject):
        ctx, lab = sim_lab(speed)
        if inject:
            lab.world.inject(**inject)
        svc, log = start_pressure_monitor(lab.config, sim=True,
                                          data_root=lab.sim_dir,
                                          world=lab.world)
        started.append(svc)
        return ctx, lab, svc, log
    yield make
    for svc in started:
        svc.stop()
    assert active() is None


def test_gauges_logged_to_the_day_file(pressure):
    _ctx, lab, svc, log = pressure()
    wait_rows(log, 3)
    rows = csv_rows(log)
    assert len(rows) >= 3
    r = rows[-1]
    assert float(r["Gauge1_mbar"]) == pytest.approx(3e-7, rel=0.05)
    assert float(r["Gauge2_mbar"]) == pytest.approx(4e-3, rel=0.05)
    # one row per 10 s interval
    t = [float(x["unix_s"]) for x in rows]
    assert all(b - a == pytest.approx(10.0) for a, b in zip(t, t[1:]))


def test_degauss_emf_shares_the_card_and_the_log_keeps_going(pressure,
                                                             tmp_path):
    ctx, lab, svc, log = pressure()
    wait_rows(log, 1)
    s = DegaussSettings(mode="run", port="COM5", amp=8.0, coil="Layer1",
                        taper=60.0, confirm_checklist=True, emf=True,
                        outdir=str(tmp_path / "dg"))
    sess = DegaussSession(ctx, lab, s)
    t0 = clock.time()
    assert sess.run() == 0
    t1 = clock.time()
    em = json.load(open(os.path.join(sess.outdir, "degauss_session.json"))
                   )["cycles"][0]["emf"]
    assert em["error"] is None and em["peak_V"] > 0.1
    assert em["n_samples"] > 1000
    # the pressure log ran through the cycle without a gap
    t = [float(x["unix_s"]) for x in csv_rows(log)]
    during = [x for x in t if t0 <= x <= t1]
    assert len(during) >= (t1 - t0) / 10.0 - 2
    assert max(b - a for a, b in zip(t, t[1:])) <= 10.0 + 1e-6
    # the task went back to the gauges alone afterwards
    assert svc.clients == []


def test_missing_card_is_reported_and_the_degauss_still_runs(pressure,
                                                             tmp_path):
    import time
    ctx, lab, svc, log = pressure(usb6008_missing=True)
    t_end = time.monotonic() + 10
    while svc.error is None and time.monotonic() < t_end:
        time.sleep(0.02)
    assert "not found" in svc.error
    s = DegaussSettings(mode="run", port="COM5", amp=8.0, coil="Layer1",
                        taper=60.0, confirm_checklist=True, emf=True,
                        outdir=str(tmp_path / "dg"))
    sess = DegaussSession(ctx, lab, s)
    assert sess.run() == 0
    d = json.load(open(os.path.join(sess.outdir, "degauss_session.json")))
    assert d["emf_monitor"]["available"] is False
    assert "not found" in d["emf_monitor"]["reason"]


def test_too_fast_for_the_card_is_refused(pressure):
    _ctx, _lab, svc, _log = pressure()
    c = svc.client("ai0", 10.0, 5000.0)       # 3 inputs x 5 kS/s
    with pytest.raises(OSError, match="over the USB-6008"):
        c.open()
    assert svc.clients == []


def test_bad_gauge_config_is_refused(sim_lab):
    from bfield.errors import ConfigError
    _ctx, lab = sim_lab()
    cfg = LabConfig(dict(lab.config))
    cfg["pressure"] = {"gauges": [{"name": "A", "input": "ai1"},
                                  {"name": "B", "input": "ai1"}]}
    with pytest.raises(ConfigError, match="used twice"):
        start_pressure_monitor(cfg, sim=True, data_root=lab.sim_dir,
                               world=lab.world)
    assert active() is None


def test_gui_panel(sim_lab, qapp_offscreen):
    import time
    from bfield.gui.pressure_panel import PressurePanel
    _ctx, lab = sim_lab(60.0)
    msgs = []
    panel = PressurePanel(lab.config,
                          lambda: (True, lab.sim_dir, lab.world),
                          say=lambda m, level="info": msgs.append(m))
    assert panel.start()
    t_end = time.monotonic() + 20
    while ("mbar" not in panel.value_labels["Gauge1"].text()
           and time.monotonic() < t_end):
        qapp_offscreen.processEvents()
        time.sleep(0.02)
    assert "3.00e-07 mbar" in panel.value_labels["Gauge1"].text()
    assert len(panel.data["Gauge2"][0]) >= 1
    panel.stop()
    assert active() is None


@pytest.fixture
def qapp_offscreen():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    pytest.importorskip("pyqtgraph")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_one_file_per_recording_and_unwritten_rows_kept(tmp_path):
    import numpy as np
    cfg = pressure_config({})
    msgs = []
    log = PressureLog(cfg, str(tmp_path), say=msgs.append)
    path = log.path
    assert os.path.basename(path).startswith("pressure_")
    blocks = {"ai1": np.full(10, 3.0), "ai2": np.full(10, 5.0)}
    # the file can't be opened (Box holding it, say): rows are kept
    log.path = str(tmp_path)            # a directory: open() fails
    for t in (1000.0, 1010.0, 1020.0):
        log.on_block(t, blocks)
    assert any("kept" in m for m in msgs)
    log.path = path
    # two days later, same recording: still the same file, nothing lost
    for t in (1030.0, 1030.0 + 2 * 86400):
        log.on_block(t, blocks)
    with open(path, encoding="utf-8") as fh:
        rows = list(csv.DictReader(r for r in fh if not r.startswith("#")))
    assert [float(r["unix_s"]) for r in rows] == [1010.0, 1020.0, 1030.0,
                                                  1040.0]
    assert log.path == path


def test_gui_gauge_count_and_inputs(sim_lab, qapp_offscreen):
    import time
    from bfield.gui.pressure_panel import PressurePanel
    _ctx, lab = sim_lab(60.0)
    msgs = []
    panel = PressurePanel(lab.config,
                          lambda: (True, lab.sim_dir, lab.world),
                          say=lambda m, level="info": msgs.append(m))
    # two inputs the same: refused, nothing started
    panel.n_gauges.setValue(2)
    panel.gauge_inputs[1][2].setCurrentText(
        panel.gauge_inputs[0][2].currentText())
    assert not panel.start()
    assert "used twice" in panel.state.text()
    # one gauge, on ai3
    panel.n_gauges.setValue(1)
    panel.gauge_inputs[0][2].setCurrentText("ai3")
    assert panel.chosen_gauges() == [{"name": "Gauge1", "input": "ai3",
                                      "type": "itr90"}]
    assert panel.start()
    assert not panel.n_gauges.isEnabled()
    t_end = time.monotonic() + 20
    while ("mbar" not in panel.value_labels["Gauge1"].text()
           and time.monotonic() < t_end):
        qapp_offscreen.processEvents()
        time.sleep(0.02)
    assert "2.00e-05 mbar" in panel.value_labels["Gauge1"].text()
    assert list(panel.value_labels) == ["Gauge1"]
    panel.stop()
    assert panel.n_gauges.isEnabled()
    with open(panel.log.path, encoding="utf-8") as fh:
        head = [r for r in fh if not r.startswith("#")][0]
    assert head.strip() == "time_iso,unix_s,Gauge1_V,Gauge1_mbar,n_samples"
    assert active() is None


def test_ion_pump_logged_as_current_negative_kept(tmp_path):
    import numpy as np
    from bfield.operations.pressure_monitor import check_gauges
    cfg = pressure_config({})
    cfg["gauges"] = check_gauges([
        {"name": "ITR", "input": "ai1"},
        {"name": "Pump", "input": "ai3", "type": "ion_pump"}])
    assert cfg["gauges"][0]["type"] == "itr90"
    log = PressureLog(cfg, str(tmp_path))
    blocks = {"ai1": np.full(10, 3.25), "ai3": np.full(10, -0.002)}
    log.on_block(1000.0, blocks)
    log.on_block(1010.0, blocks)
    g = {x["name"]: x for x in log.last["gauges"]}
    assert g["Pump"]["value"] == pytest.approx(-0.002)
    assert (g["Pump"]["unit"], g["Pump"]["state"]) == ("mA", "negative")
    assert g["ITR"]["mbar"] == pytest.approx(1e-6)
    with open(log.path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    assert "1 V = 1 mA" in lines[0]
    assert lines[1] == ("time_iso,unix_s,ITR_V,ITR_mbar,Pump_V,Pump_mA,"
                        "n_samples")
    assert lines[2].split(",")[5] == "-0.002"


def test_unknown_gauge_type_refused():
    from bfield.errors import ConfigError
    from bfield.operations.pressure_monitor import check_gauges
    with pytest.raises(ConfigError, match="type"):
        check_gauges([{"name": "A", "input": "ai1", "type": "pirani"}])


def test_gui_ion_pump_type(sim_lab, qapp_offscreen):
    import time
    from bfield.gui.pressure_panel import PressurePanel
    _ctx, lab = sim_lab(60.0)
    panel = PressurePanel(lab.config,
                          lambda: (True, lab.sim_dir, lab.world))
    panel.n_gauges.setValue(2)
    tbox = panel.gauge_inputs[1][3]
    tbox.setCurrentIndex(tbox.findData("ion_pump"))
    assert panel.chosen_gauges()[1]["type"] == "ion_pump"
    assert panel.start()
    assert not tbox.isEnabled()
    assert panel.iplot.isVisibleTo(panel) and panel.plot.isVisibleTo(panel)
    t_end = time.monotonic() + 20
    while ("mA" not in panel.value_labels["Gauge2"].text()
           and time.monotonic() < t_end):
        qapp_offscreen.processEvents()
        time.sleep(0.02)
    assert " mA" in panel.value_labels["Gauge2"].text()
    panel.stop()
    assert active() is None
