"""The degausser session in the simulated lab: pass, refuse, fault, stop."""

import json
import os
import threading

from bfield.operations.degauss_cycle import (DegaussSession, DegaussSettings,
                                             qc_metrics, verified_readback)
from bfield.errors import ReadbackError

import pytest


def settings(tmp_path, **kw):
    base = dict(mode="run", port="COM5", amp=8.0, coil="parallel4",
                taper=60.0, confirm_checklist=True,
                outdir=str(tmp_path / "dg"))
    base.update(kw)
    return DegaussSettings(**base)


def doc_of(sess):
    return json.load(open(os.path.join(sess.outdir, "degauss_session.json")))


def test_full_cycle_passes_qc_and_gives_t0(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path))
    assert sess.run() == 0
    d = doc_of(sess)
    assert d["outcome"] == "completed" and d["t0"]
    cyc = d["cycles"][0]
    assert cyc["qc"]["verdict"] == "pass"
    assert cyc["qc"]["taper_measured_s"] == pytest.approx(60, abs=3)
    assert os.path.exists(os.path.join(sess.outdir, cyc["stream_csv"]))


def test_firmware_clamp_is_refused_before_driving(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    # 9 A is inside max_amp 10 but the unit clamps it to 8.0 silently
    sess = DegaussSession(ctx, lab, settings(tmp_path, amp=9.0, max_amp=10.0))
    assert sess.run() == 32
    d = doc_of(sess)
    assert d["cycles"][0]["outcome"] == "refused-readback"
    assert d["cycles"][0]["trigger"] is None      # nothing driven


def test_unit_fault_is_flagged(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    lab.world.inject(dg_fault_at_s=20.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path))
    assert sess.run() == 30
    qc = doc_of(sess)["cycles"][0]["qc"]
    assert qc["verdict"] == "fail" and qc["fault"]
    assert doc_of(sess)["t0"] is None


def test_stop_mid_cycle_aborts_and_confirms_idle(sim_lab, tmp_path):
    ctx, lab = sim_lab(20.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path))
    threading.Timer(1.5, ctx.request_stop).start()
    assert sess.run() == 130
    d = doc_of(sess)
    assert d["outcome"] == "interrupted"
    assert d["abort"] == {"attempted": True, "acked": True,
                          "confirmed": "idle"}


def test_checklist_declined_drives_nothing(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    ctx.ui.confirm = lambda q: False
    sess = DegaussSession(ctx, lab, settings(tmp_path,
                                             confirm_checklist=False))
    assert sess.run() == 13
    assert sess.outdir is None                    # not even a folder


def test_readback_gate_unit():
    req = {"current": 2.0, "frequency": 15.0, "soaktime": 15.0,
           "duration": 300.0}
    assert verified_readback(req, dict(req), 8.0)["current"] == 2.0
    with pytest.raises(ReadbackError):
        verified_readback(req, dict(req, current=None), 8.0)
    with pytest.raises(ReadbackError):
        verified_readback(req, dict(req, frequency=3.0), 8.0)


def test_qc_fails_closed_without_a_current_column():
    rows = [(0.0, 1.0)] * 100
    assert qc_metrics(rows, ["time", "x"])["verdict"] == "fail"


def _dg_rows(taper_s, soak_s=0.0, cooldown_s=10.0, rate=50.0, amp=8.0):
    """Synthetic DG stream: measuring 1 s, ramp 1 s, soak, linear taper,
    cooldown; current is a 10 Hz sine under the envelope."""
    import math
    phases = [(4, 1.0), (5, 1.0), (6, soak_s), (7, taper_s), (8, cooldown_s)]
    rows, k = [], 0
    for code, secs in phases:
        n = int(round(secs * rate))
        for j in range(n):
            if code in (5, 6):
                env = amp
            elif code == 7:
                env = amp * (1 - j / n)
            else:
                env = 0.0
            rows.append((env * math.sin(2 * math.pi * 10 * k / rate),
                         code))
            k += 1
    return rows


def test_qc_checks_taper_length_with_zero_soak():
    # 0 s soak: the fixed 10 s cooldown anchors the rate (13 Nov 005/006)
    cols = ["degauss.A", "status"]
    exp = {"soaktime": 0.0, "duration": 100.0}
    qc = qc_metrics(_dg_rows(100.0), cols, exp)
    assert qc["verdict"] == "pass", qc["reasons"]
    assert qc["stream_rate_hz"] == pytest.approx(50.0)
    assert qc["taper_measured_s"] == pytest.approx(100.0, abs=0.1)
    # a taper cut short is still caught
    qc = qc_metrics(_dg_rows(60.0), cols, exp)
    assert qc["verdict"] == "fail"
    assert any("cut short" in r for r in qc["reasons"])


def test_qc_zero_soak_without_cooldown_uses_measuring_phase():
    cols = ["degauss.A", "status"]
    qc = qc_metrics(_dg_rows(40.0, cooldown_s=0.0), cols,
                    {"soaktime": 0.0, "duration": 100.0})
    assert qc["stream_rate_hz"] == pytest.approx(50.0)
    assert any("cut short" in r for r in qc["reasons"])


# -- the waveform figure and the live window ---------------------------

class FakeLive:
    """Records what the session tells the live window."""

    def __init__(self, explode_on=None):
        self.calls = []
        self.explode_on = explode_on
        self.max_rows = 0

    def _rec(self, name, *a):
        self.calls.append(name)
        if name == self.explode_on:
            raise RuntimeError("display broke")

    def start_cycle(self, idx, title, label=None):
        self._rec("start_cycle", idx, title)

    def update(self, rows, columns):
        self.max_rows = max(self.max_rows, len(rows))
        self._rec("update")

    def end_cycle(self, rec):
        self._rec("end_cycle", rec)

    def wait(self, seconds):
        self._rec("wait")
        from bfield import clock
        clock.sleep(seconds)


def test_cycle_saves_its_waveform_figure(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path))
    assert sess.run() == 0
    cyc = doc_of(sess)["cycles"][0]
    assert cyc["figure"] == "stream_c01.png"
    png = os.path.join(sess.outdir, cyc["figure"])
    assert os.path.getsize(png) > 10_000


def test_live_window_sees_the_whole_cycle(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    live = FakeLive()
    sess = DegaussSession(ctx, lab, settings(tmp_path), live=live)
    assert sess.run() == 0
    assert live.calls[0] == "start_cycle" and live.calls[-1] == "end_cycle"
    assert live.calls.count("update") > 3 and "wait" in live.calls
    assert live.max_rows == doc_of(sess)["cycles"][0]["n_rows"]


def test_check_starts_one_live_cycle_per_amplitude(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    live = FakeLive()
    sess = DegaussSession(ctx, lab, settings(tmp_path, mode="check",
                                             amps=[1.0, 2.0], amp=None),
                          live=live)
    assert sess.run() == 0
    assert live.calls.count("start_cycle") == 2
    assert live.calls.count("end_cycle") == 2


def test_a_broken_live_window_never_breaks_the_cycle(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path),
                          live=FakeLive(explode_on="update"))
    assert sess.run() == 0
    d = doc_of(sess)
    assert d["outcome"] == "completed"
    assert any("live plot stopped" in w for w in d["warnings"])
    assert sess.live is None


def test_aborted_cycle_still_gets_its_figure(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    lab.world.inject(dg_fault_at_s=20.0)
    live = FakeLive()
    sess = DegaussSession(ctx, lab, settings(tmp_path), live=live)
    assert sess.run() == 30
    cyc = doc_of(sess)["cycles"][0]
    assert cyc["figure"] == "stream_c01.png"
    assert live.calls[-1] == "end_cycle"


def test_figure_from_a_saved_stream(sim_lab, tmp_path):
    from bfield.analysis.dg_waveform import (figure_for_stream, load_stream,
                                             rows_to_arrays, session_info)
    ctx, lab = sim_lab(60.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path))
    assert sess.run() == 0
    csv_path = os.path.join(sess.outdir, "stream_c01.csv")
    cols, rows = load_stream(csv_path)
    I, V, st = rows_to_arrays(rows, cols)
    assert abs(max(abs(I)) - 8.0) < 0.1
    info = session_info(csv_path)
    assert info["rate_hz"] and "8 A" in info["title"]
    out = figure_for_stream(csv_path, str(tmp_path / "replay.png"))
    assert os.path.getsize(out) > 10_000


class SlowLive(FakeLive):
    """A live window whose redraw takes `cost` real seconds."""

    def __init__(self, cost):
        super().__init__()
        self.cost = cost

    def update(self, rows, columns):
        import time
        time.sleep(self.cost)
        super().update(rows, columns)


def test_a_slow_live_window_never_overflows_the_stream(sim_lab, tmp_path):
    # bench 2026-11-04: --plot redraws slowed the polls, the 400-row
    # drain fell behind ~398 rows/s, and tio's data.iter() called
    # os._exit(0) in cooldown -- nothing saved. At x5 a 0.3 s redraw is
    # ~520 rows per poll: the old drain overflowed, the queue drain keeps up
    ctx, lab = sim_lab(5.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path), live=SlowLive(0.3))
    assert sess.run() == 0
    d = doc_of(sess)
    cyc = d["cycles"][0]
    assert d["outcome"] == "completed" and cyc["outcome"] == "ok"
    assert cyc["stream_queue_peak"] < 950
    assert not any("queue" in w for w in d["warnings"])


def test_sim_tio_iterator_exits_on_a_full_queue():
    # the simulator keeps tio's trap, so a regression to data.iter() shows
    from bfield import clock
    from bfield.devices.simulated import SimTioExit, dg_backend

    class World:
        def read(self):
            return {}

        def update(self, f):
            pass

    dev = dg_backend(World())("COM5")
    it = dev.data.iter()
    next(it)
    clock.sleep(4.0)               # ~1400 rows arrive unread
    with pytest.raises(SimTioExit):
        next(it)
    assert dev._tio.pub_queue.qsize() == 1000 and dev.tossed > 0


def test_figure_is_drawn_out_of_process(sim_lab, tmp_path, monkeypatch):
    # bench 2026-11-04: an in-process matplotlib draw starved tio's serial
    # thread (~0.3 s) and tio ended the process before the json was saved
    from bfield.analysis import dg_waveform

    def in_process(*a, **k):
        raise AssertionError("figure drawn in the session's process")
    monkeypatch.setattr(dg_waveform, "save_figure", in_process)
    ctx, lab = sim_lab(60.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path))
    assert sess.run() == 0
    cyc = doc_of(sess)["cycles"][0]
    assert cyc["figure"] == "stream_c01.png"
    assert os.path.exists(os.path.join(sess.outdir, "stream_c01.png"))


def test_cycle_logs_the_pc_clock(sim_lab, tmp_path):
    ctx, lab = sim_lab(20.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path))
    assert sess.run() == 0
    cyc = doc_of(sess)["cycles"][0]
    timing = cyc["pc_timing"]
    # the simulated unit streams 348 rows/s of its own (= sim) time
    assert abs(timing["arrival_rate_hz"] - 348.0) < 20
    assert timing["rpc_probes"] >= 1 and timing["rpc_ms_max"] is not None
    soak = next(s for s in cyc["status_timeline"] if s["phase"] == "soaking")
    assert abs(soak["pc_seconds"] - soak["seconds"]) < 1.5


def test_pc_seconds_show_a_slow_unit():
    # 400 rows per unit second arriving at 348/s: the 15 s soak (6000
    # rows) takes ~17.2 s on the PC clock
    from bfield.operations.degauss_cycle import phase_timeline, pc_timing
    rows = [(0.0, 0.0, 0.0, 6.0)] * 6000 + [(0.0, 0.0, 0.0, 7.0)] * 400
    arrivals = [[k * 0.5, min(int(k * 0.5 * 348), len(rows))]
                for k in range(0, 37)]
    tl = phase_timeline(rows, ["degauss.A", "degauss.V", "degauss.Ohm",
                               "status"], rate_hz=400.0, arrivals=arrivals)
    assert tl[0]["seconds"] == 15.0
    assert abs(tl[0]["pc_seconds"] - 6000 / 348) < 0.6
    assert abs(pc_timing(arrivals, [])["arrival_rate_hz"] - 348) < 5


def test_decimation_is_set_for_the_run_and_put_back(sim_lab, tmp_path):
    ctx, lab = sim_lab(20.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path, decimation=2))
    assert sess.run() == 0
    d = doc_of(sess)
    assert d["stream_before"]["decimation"] == 1
    assert d["stream_decimation"] == {"before": 1, "set": 2, "readback": 2,
                                      "restored": 1}
    cyc = d["cycles"][0]
    assert cyc["outcome"] == "ok"
    # half the rows: the soak anchor sees ~174 rows/s, the PC clock agrees
    assert abs(cyc["qc"]["stream_rate_hz"] - 174) < 10
    assert abs(cyc["pc_timing"]["arrival_rate_hz"] - 174) < 10


def test_decimation_only_for_drive_modes():
    from bfield.errors import ConfigError
    from bfield.operations.degauss_cycle import validate_settings
    with pytest.raises(ConfigError):
        validate_settings(DegaussSettings(mode="status", port="COM5",
                                          decimation=2))
    with pytest.raises(ConfigError):
        validate_settings(DegaussSettings(mode="run", port="COM5", amp=8.0,
                                          coil="parallel", decimation=0))


def test_20hz_is_not_flagged():
    from bfield.operations.degauss_cycle import validate_settings
    notes = validate_settings(DegaussSettings(mode="run", port="COM5",
                                              amp=8.0, freq=20.0,
                                              coil="parallel"))
    assert not any("freq" in n for n in notes)


# tio's threads end with SystemExit, which Python's thread hook ignores
# but pytest's reports
@pytest.mark.filterwarnings(
    "ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_close_releases_the_tio_port(monkeypatch):
    """2026-11-06: tio's close() is a stub, so the GUI's second degauss
    could not open COM5 (error 10). close() must stop tio's threads and
    close the port, without tripping tio's os._exit paths."""
    pytest.importorskip("tio")
    import threading
    import serial
    import tio.tio_session as ts
    from bfield.devices.degausser import TwinleafDG

    opened = []
    real = serial.serial_for_url

    def loop(url, **kw):
        port = real("loop://", **kw)
        opened.append(port)
        return port

    monkeypatch.setattr(ts.serial, "serial_for_url", loop)
    sess = ts.TIOSession("COM99", specialize=False)

    class Dev:
        _tio = sess

    class Ctx:
        def warn(self, msg, warnings=None):
            raise AssertionError(msg)

    dg = TwinleafDG("COM99", Ctx(), [])
    dg.dev = Dev()
    before = threading.active_count()
    dg.close()
    assert not sess.socket_recv_thread.is_alive()
    assert not opened[0].is_open
    sess.socket_send_thread.join(2)
    assert not sess.socket_send_thread.is_alive()
    assert threading.active_count() <= before - 2
    dg.close()                      # a second close is harmless


def running_unit(lab, monkeypatch, taper=10.0):
    """A simulated DG already mid-cycle, shared by every connect (the
    unit keeps running when the program that started it dies)."""
    from bfield.devices import simulated
    dev = simulated.FakeTioDevice("COM5", lab.world)
    dev.degauss.waveform.duration(taper)
    dev.degauss.waveform.soaktime(2.0)
    dev.degauss.trigger()
    monkeypatch.setattr(simulated, "dg_backend", lambda world: (lambda p: dev))
    return dev


def test_run_refuses_to_trigger_into_a_running_cycle(sim_lab, tmp_path,
                                                     monkeypatch):
    # 2026-11-10: the GUI died mid-cycle; the next run triggered into it
    ctx, lab = sim_lab(60.0)
    running_unit(lab, monkeypatch)
    sess = DegaussSession(ctx, lab, settings(tmp_path))
    code = sess.run()
    d = doc_of(sess)
    assert code != 0 and d["outcome"] == "failed"
    assert "already running a cycle" in d["end_reason"]
    assert d["running"] and d["cycles"] == []          # nothing triggered


def test_watch_follows_a_running_cycle_to_idle(sim_lab, tmp_path,
                                               monkeypatch):
    ctx, lab = sim_lab(60.0)
    running_unit(lab, monkeypatch)
    sess = DegaussSession(ctx, lab, settings(tmp_path, mode="watch",
                                             name="DegaussWatch"))
    assert sess.run() == 0
    d = doc_of(sess)
    cyc = d["cycles"][0]
    assert cyc["watched"] and cyc["outcome"] == "watched-to-idle"
    assert cyc["n_rows"] > 100 and cyc["stream_csv"]
    assert d["outcome"] == "completed"


def test_watch_with_nothing_running(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path, mode="watch"))
    assert sess.run() == 0
    assert doc_of(sess)["end_reason"] == "nothing running"


def test_status_reports_a_running_cycle(sim_lab, tmp_path, monkeypatch):
    ctx, lab = sim_lab(60.0)
    running_unit(lab, monkeypatch)
    sess = DegaussSession(ctx, lab, settings(tmp_path, mode="status"))
    assert sess.run() == 0
    assert doc_of(sess)["running"]


def test_an_unexpected_error_keeps_its_traceback(sim_lab, tmp_path,
                                                 monkeypatch):
    from bfield.devices.degausser import TwinleafDG

    def boom(self):
        raise IndexError("list index out of range")
    monkeypatch.setattr(TwinleafDG, "trigger", boom)
    ctx, lab = sim_lab(60.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path))
    assert sess.run() == 1
    d = doc_of(sess)
    assert "IndexError" in d["traceback"] and "boom" in d["traceback"]


# -- tio's os._exit paths (2026-11-12: the GUI died just after the stream
# csv was saved, twice; no traceback, no Windows crash event) --

def _loop_session(monkeypatch):
    """A real tio session on pyserial's loopback port; os._exit records
    instead of ending pytest."""
    pytest.importorskip("tio")
    import serial
    import tio.tio_session as ts
    exits = []

    def fake_exit(code):
        exits.append(code)
        raise SystemExit
    monkeypatch.setattr(os, "_exit", fake_exit)
    real = serial.serial_for_url
    monkeypatch.setattr(ts.serial, "serial_for_url",
                        lambda url, **kw: real("loop://", **kw))
    sess = ts.TIOSession("COM99", specialize=False)
    return sess, exits


def _wait(cond, timeout=5.0):
    import time
    t_end = time.monotonic() + timeout
    while time.monotonic() < t_end:
        if cond():
            return True
        time.sleep(0.02)
    return False


LAG_BYTES = b"\x01" * 3000      # ~0.26 s of the 115200-baud stream, unread


@pytest.mark.filterwarnings(
    "ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_unguarded_tio_reader_ends_the_process_on_a_lag(monkeypatch):
    sess, exits = _loop_session(monkeypatch)
    sess.serial.write(LAG_BYTES)
    assert _wait(lambda: exits), "tio's overload exit not reproduced"
    sess.alive = False


@pytest.mark.filterwarnings(
    "ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_guarded_tio_reader_survives_a_lag(monkeypatch):
    from bfield.devices.degausser import guard_tio_session
    sess, exits = _loop_session(monkeypatch)
    seen = []
    guard_tio_session(sess, lambda kind, detail: seen.append((kind, detail)))
    sess.serial.write(LAG_BYTES)
    assert _wait(lambda: seen)
    assert seen[0][0] == "overload" and seen[0][1] > 2000
    assert sess.socket_recv_thread.is_alive()
    assert exits == []
    sess.alive = False


@pytest.mark.filterwarnings(
    "ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_guarded_tio_serial_error_stops_only_the_reader(monkeypatch):
    import serial
    from bfield.devices.degausser import guard_tio_session
    sess, exits = _loop_session(monkeypatch)
    seen = []
    guard_tio_session(sess, lambda kind, detail: seen.append((kind, detail)))

    def broken(*_a, **_k):
        raise serial.SerialException("device disconnected")
    monkeypatch.setattr(sess.serial, "read", broken)
    sess.socket_recv_thread.join(5.0)
    assert not sess.socket_recv_thread.is_alive()
    assert seen and seen[0][0] == "serial"
    assert exits == []


@pytest.mark.filterwarnings(
    "ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_dg_reports_a_lag_and_still_releases_the_port(monkeypatch):
    from bfield.devices.degausser import TwinleafDG
    sess, exits = _loop_session(monkeypatch)

    class Dev:
        _tio = sess

    class Ctx:
        def warn(self, msg, sink):
            sink.append(msg)
    warnings = []
    dg = TwinleafDG("loop://", Ctx(), warnings, backend=lambda _p: Dev())
    dg.connect()                    # installs the guard
    sess.serial.write(LAG_BYTES)
    assert _wait(lambda: dg.tio_trouble["overload"] >= 1)
    dg.close()
    assert not sess.socket_recv_thread.is_alive()
    assert not sess.serial.is_open
    assert exits == []
    assert any("fell behind" in w for w in warnings)


# ------------------------------------------------- optional EMF monitor

def test_emf_monitor_records_pickup_beside_the_stream(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path, emf=True))
    assert sess.run() == 0
    d = doc_of(sess)
    assert d["emf_monitor"]["wanted"] and d["emf_monitor"]["available"]
    em = d["cycles"][0]["emf"]
    assert em["error"] is None and em["file"] == "emf_c01.csv"
    assert em["n_samples"] > 1000 and em["peak_V"] > 0.1
    assert os.path.exists(os.path.join(sess.outdir, "emf_c01.csv"))
    # drawn automatically after the cycle, in a child process
    assert d["cycles"][0]["emf_compare"] == "emf_compare_c01.png"
    assert os.path.exists(os.path.join(sess.outdir, "emf_compare_c01.png"))
    # the comparison lines the pickup up with the drive coil
    from bfield.analysis.emf import compare_cycle, write_outputs
    table, info = compare_cycle(sess.outdir, 1)
    import numpy as np
    r = table["lam1_over_Phi1"]
    assert np.isfinite(r).sum() > 10
    for path in write_outputs(sess.outdir, 1, table, info):
        assert os.path.exists(path)


def test_missing_emf_card_does_not_stop_the_degauss(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    lab.world.inject(emf_missing=True)
    sess = DegaussSession(ctx, lab, settings(tmp_path, emf=True))
    assert sess.run() == 0
    d = doc_of(sess)
    assert d["outcome"] == "completed" and d["t0"]
    assert d["emf_monitor"]["available"] is False
    assert "not found" in d["emf_monitor"]["reason"]
    assert any("EMF monitor unavailable" in w for w in d["warnings"])
    assert "emf" not in d["cycles"][0]


def test_emf_read_failure_mid_cycle_keeps_the_degauss(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    lab.world.inject(emf_fail_after_s=10.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path, emf=True))
    assert sess.run() == 0
    em = doc_of(sess)["cycles"][0]["emf"]
    assert "read stopped" in em["error"]
    assert em["file"] == "emf_c01.csv" and em["n_samples"] > 0


def test_emf_monitor_off_by_default(sim_lab, tmp_path):
    ctx, lab = sim_lab(60.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path))
    assert sess.run() == 0
    d = doc_of(sess)
    assert d["emf_monitor"]["wanted"] is False
    assert not os.path.exists(os.path.join(sess.outdir, "emf_c01.csv"))


def test_emf_cli_flags(monkeypatch):
    import importlib.util
    run_dir = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "run")
    monkeypatch.syspath_prepend(run_dir)
    spec = importlib.util.spec_from_file_location(
        "run_degauss", os.path.join(run_dir, "degauss.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    p = mod.build_parser()
    assert p.parse_args(["--run"]).emf is None
    assert p.parse_args(["--run", "--emf"]).emf is True
    assert p.parse_args(["--run", "--no-emf"]).emf is False
