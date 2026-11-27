"""Config, head identity, clock, files, the calibrate parser."""

import os

import pytest

from bfield import clock, heads
from bfield.config import load_config, with_overrides
from bfield.devices.qzfm import HealthTracker, parse_calib_message
from bfield.errors import ConfigError
from bfield.io.files import outdir_occupied, unique_outdir, write_json_atomic
from bfield.lab import open_lab


def test_config_loads_and_installs_aliases():
    cfg = load_config()
    assert cfg["sensors"][0]["usb_serial"] == "A10QHMQMA"
    assert heads.same_head("A10QHMQMA", "Z3D0-AB3Q")
    assert not heads.same_head("A10QHMQMA", "A10QHJ1ZA")
    assert not heads.same_head("", "")


def test_local_override_is_merged(tmp_path):
    base = tmp_path / "lab.toml"
    base.write_text('[paths]\ndata_root = "X"\nbucket_record = "newdata"\n'
                    '[daq]\nfs_hz = 1200.0\nvrange_V = 2.0\n')
    (tmp_path / "lab.local.toml").write_text('[daq]\nvrange_V = 5.0\n')
    cfg = load_config(str(base), install_aliases=False)
    assert cfg["daq"]["vrange_V"] == 5.0 and cfg["daq"]["fs_hz"] == 1200.0
    assert len(cfg.sources) == 2
    cfg2 = with_overrides(cfg, {"daq": {"fs_hz": 800.0}})
    assert cfg2["daq"]["fs_hz"] == 800.0 and cfg["daq"]["fs_hz"] == 1200.0


def test_head_is_unknown():
    assert heads.head_is_unknown("A10QZZZZA")
    assert not heads.head_is_unknown("A10QHMQMA")
    assert not heads.head_is_unknown("Z3D0-AB3Q")


def test_speed_refused_on_the_bench():
    with pytest.raises(ConfigError):
        open_lab(load_config(), sim=False, speed=10.0)


def test_clock_speed(tmp_path):
    open_lab(load_config(), sim=True, speed=100.0, sim_dir=str(tmp_path))
    t0 = clock.monotonic()
    clock.sleep(5.0)                      # 0.05 s real
    assert 4.5 < clock.monotonic() - t0 < 30.0
    clock.set_speed(1.0)


def test_unique_outdir(tmp_path):
    p = tmp_path / "newdata"
    assert unique_outdir(str(p)) == os.path.normpath(str(p))
    p.mkdir()
    assert not outdir_occupied(str(p))           # empty is free
    (p / "x").write_text("x")
    assert unique_outdir(str(p)).endswith("newdata1")


def test_write_json_atomic(tmp_path):
    path = str(tmp_path / "a.json")
    write_json_atomic(path, {"a": 1})
    assert open(path).read().strip().startswith("{")
    with pytest.raises(TypeError):
        write_json_atomic(path, {"a": object()})
    assert not os.path.exists(path + ".tmp")
    assert '"a": 1' in open(path).read()          # old file survives


def test_parse_calib_message_both_shapes():
    assert parse_calib_message("Calib. Fact. : 0.64 (z)") == {"z": 0.64}
    assert parse_calib_message("x:1.02,y:0.98") == {"x": 1.02, "y": 0.98}
    # outside 0.1..3.0 is dropped (15.90 event, 2026-08-19)
    assert parse_calib_message("Calib. Fact. : 15.90 (z) 0.8 (y)") == \
        {"y": 0.8}


def test_health_tracker_ignores_one_blank_frame():
    t = HealthTracker()
    blank = {k: float("nan") for k in ("B0_pT", "By_pT", "Bz_pT",
                                       "cellT_err")}
    blank.update(laser_on=False, cellT_lock=False, laser_lock=False,
                 zeroed=False)
    assert t.check(blank) is None
    ok = {"B0_pT": 1.0, "By_pT": 1.0, "Bz_pT": 1.0, "cellT_err": 0.0,
          "laser_on": True, "cellT_lock": True, "laser_lock": True,
          "zeroed": True}
    assert t.check(ok) is None
    assert "laser lock lost" in t.check(dict(ok, laser_lock=False))


def test_real_lab_runs_on_the_pc_clock_after_a_fast_sim(tmp_path):
    """A GUI that ran the simulator fast, then opened the bench, stamped
    the bench run ~20 min ahead of the PC (run 009, 2026-11-04)."""
    import time
    open_lab(load_config(), sim=True, speed=6000.0,
             sim_dir=str(tmp_path / "sim"))
    time.sleep(0.2)
    assert clock.time() - time.time() > 600      # the sim ran ahead
    lab = open_lab(load_config())                # the bench: no hardware
    assert not lab.sim and clock.speed() == 1.0  # touched by opening
    assert abs(clock.time() - time.time()) < 1.0


def test_abort_ends_a_hung_auto_start():
    """2026-11-05: a bench auto start that never locked ignored Abort for
    the full 600 s lock timeout; Abort must end it within a second or so
    and close the port."""
    import threading
    import time
    from bfield.devices.qzfm import QZFMSensor
    from bfield.errors import Stopped

    release = threading.Event()
    closed = []

    class Hung:
        def __init__(self):
            self.ser = self

        def close(self):
            closed.append(True)
            release.set()

        def auto_start(self, **kw):
            release.wait(30)

    class Ctx:
        def __init__(self):
            self.stop = threading.Event()
            self.said = []

        def stop_requested(self):
            return self.stop.is_set()

        def say(self, *a):
            self.said.append(a)

        def progress(self, *a):
            pass

        def warn(self, msg):
            self.said.append(("warn", msg))

    ctx = Ctx()
    s = QZFMSensor("X", ctx, lock_timeout=600.0, backend=Hung)
    s.qzfm = Hung()
    s.status = lambda: {"laser_lock": False, "cellT_lock": False,
                        "laser_on": True, "cellT_err": 0.3}
    threading.Timer(0.5, ctx.stop.set).start()
    t0 = time.monotonic()
    with pytest.raises(Stopped):
        s.bringup()
    assert time.monotonic() - t0 < 5
    assert s.dead


class _BringCtx:
    def __init__(self):
        self.said = []

    def stop_requested(self):
        return False

    def say(self, *a):
        self.said.append(a)

    def progress(self, *a):
        pass

    def warn(self, msg):
        self.said.append(("warn", msg))

    def sleep(self, s):
        pass


def _fake_head(order, laser_on, lock_s=0.0, fail=None):
    """A QZFMSensor whose package calls are faked: records reboot /
    auto start in `order`, locks after lock_s."""
    import time
    from bfield.devices.qzfm import QZFMSensor

    class Pkg:
        def __init__(self):
            self.ser = self
            self.locked = False

        def close(self):
            pass

        def reboot(self):
            order.append(("reboot", name))

        def auto_start(self, **kw):
            order.append(("auto start", name))
            time.sleep(lock_s)
            if fail:
                raise fail
            self.locked = True

    name = f"h{len(order)}-{laser_on}"
    s = QZFMSensor("X", _BringCtx(), lock_timeout=60.0, backend=Pkg)
    s.qzfm = Pkg()
    s.status = lambda: {"laser_lock": s.qzfm.locked,
                        "cellT_lock": s.qzfm.locked,
                        "laser_on": laser_on or s.qzfm.locked,
                        "cellT_err": 0.3}
    return s, name


def test_a_dark_head_is_rebooted_before_auto_start():
    """2026-11-13: sensor 2 dropped dark after a good setup and ignored
    auto start for 600 s; after a standby it locked in 155 s."""
    order = []
    s, name = _fake_head(order, laser_on=False)
    info = s.bringup()
    assert order == [("reboot", name), ("auto start", name)]
    assert info["rebooted_first"] is True


def test_a_head_already_lasing_is_not_rebooted():
    order = []
    s, name = _fake_head(order, laser_on=True)
    info = s.bringup()
    assert order == [("auto start", name)]
    assert info["rebooted_first"] is False


def test_heads_auto_start_in_parallel():
    import time
    from bfield.operations.sensor_setup import bringup_all
    order = []
    heads = {}
    for k in range(4):
        heads[f"s{k + 1}"], _ = _fake_head(order, laser_on=True, lock_s=0.5)
    t0 = time.monotonic()
    infos = bringup_all(heads, force=False)
    assert time.monotonic() - t0 < 1.5           # not 4 x 0.5 s
    assert set(infos) == set(heads)


def test_parallel_auto_start_reports_the_failed_head_after_all_finish():
    from bfield.errors import SensorError
    from bfield.operations.sensor_setup import bringup_all
    order = []
    ok, _ = _fake_head(order, laser_on=True, lock_s=0.3)
    bad, _ = _fake_head(order, laser_on=True, fail=SensorError("no lock"))
    with pytest.raises(SensorError, match="no lock"):
        bringup_all({"s1": ok, "s2": bad}, force=False)
    assert ok.qzfm.locked                        # s1 was not cut off


def test_led4_keeps_the_last_reported_state():
    """2026-11-05: the physical LED4 stays lit after a zero but the GUI
    dot went green only for the zero's final check. The vendor sets an
    LED missing from one read to False; keep LED4's last reported code."""
    QZFM = pytest.importorskip("QZFM").QZFM
    from bfield.devices.qzfm import QZFMSensor, make_reads_decodable

    reads = []

    class Ser:
        def reset_input_buffer(self):
            pass

        def read(self, n):
            return reads.pop(0)

    def frame(*codes):
        return b"x\r\n" + b"\r\n".join(codes) + b"\r\nx"

    q = QZFM()
    q.ser = Ser()
    make_reads_decodable(q)

    class Ctx:
        def warn(self, msg):
            pass

    s = QZFMSensor("X", Ctx(), backend=lambda: q)
    s.qzfm = q
    reads += [frame(b"|11", b"|21", b"|31", b"|40"),
              frame(b"|11", b"|21", b"|31", b"|41"),
              frame(b"|11", b"|21", b"|31"),           # no LED4 line
              frame(b"|11", b"|21", b"|31", b"|40")]
    assert [s._snapshot()["zeroed"] for _ in range(4)] == \
        [False, True, True, False]


def test_master_led_raw_lines_are_kept_and_printed():
    """Nov 2026: the |5x master flag never matched the commanded roles,
    and a missing line reads as "not master". Setup records and prints
    the raw |5x lines each head sent after the role command."""
    QZFM = pytest.importorskip("QZFM").QZFM
    from bfield.devices.qzfm import QZFMSensor, make_reads_decodable
    from bfield.operations.sensor_setup import apply_sync_roles

    def frame(*codes):
        return b"x\r\n" + b"\r\n".join(codes) + b"\r\nx"

    said = []

    class Ctx:
        def warn(self, msg):
            pass

        def say(self, tag, msg):
            said.append(msg)

    def head(name, reads):
        class Ser:
            def reset_input_buffer(self):
                pass

            def read(self, n):
                return reads.pop(0) if reads else b""

            def write(self, data):
                return len(data)

        q = QZFM()
        q.ser = Ser()
        make_reads_decodable(q)
        s = QZFMSensor(name, Ctx(), backend=lambda: q)
        s.qzfm = q
        s._call = lambda fn, timeout, what: fn()
        return s

    s1 = head("s1", [frame(b"|11", b"|21")])              # no |5 line
    s2 = head("s2", [frame(b"|11", b"|51", b"|21")])
    assert s2.take_master_codes() == []     # nothing read yet
    setup = {}
    apply_sync_roles(Ctx(), {"s1": s1, "s2": s2}, "master-slave", setup)
    assert setup["sync_roles"] == {"s1": "master", "s2": "slave"}
    assert setup["sync_roles_led"] == {"s1": False, "s2": True}
    assert setup["sync_roles_led_raw"] == {"s1": [], "s2": ["|51"]}
    assert "(raw: no |5 line read)" in said[-1]
    assert "(raw: b'|51')" in said[-1]


def test_master_role_is_sent_before_the_slaves():
    """2026-11-26: S1 set as slave before S2 became master ran away in the
    field zero. The master now goes first, slaves after, in sensor order."""
    from bfield.operations.sensor_setup import apply_sync_roles

    order = []

    class Head:
        def __init__(self, name):
            self.name = name

        def set_master(self, is_master):
            order.append((self.name, is_master))

        def status(self):
            return {}

    class Ctx:
        def warn(self, msg):
            pass

        def say(self, tag, msg):
            pass

    heads = {h: Head(h) for h in ("s1", "s2", "s3", "s4")}
    apply_sync_roles(Ctx(), heads, "master-slave", {}, master_head="s2")
    # every head cleared to master first, then the slaves
    assert order == [("s1", True), ("s2", True), ("s3", True), ("s4", True),
                     ("s1", False), ("s3", False), ("s4", False)]


def test_heater_only_sends_slaves_73_without_114():
    """2026-11-27: slaves lost lock as soon as 73 + 114 were sent;
    heater-only is the pre-20-Nov behaviour (73 only to the slaves)."""
    from bfield.operations.sensor_setup import apply_sync_roles

    sent = []

    class Head:
        def __init__(self, name):
            self.name = name

        def set_master(self, is_master, modulation=True):
            sent.append((self.name, is_master, modulation))

        def status(self):
            return {}

    class Ctx:
        def warn(self, msg):
            pass

        def say(self, tag, msg):
            pass

    setup = {}
    apply_sync_roles(Ctx(), {h: Head(h) for h in ("s1", "s2")},
                     "heater-only", setup)
    assert sent == [("s1", True, True), ("s2", True, True),
                    ("s2", False, False)]
    assert setup["sync_roles"] == {"s1": "master", "s2": "slave"}


def test_sync_none_clears_every_head_to_master():
    """2026-11-27: an old slave role stuck in a head made standard setups
    fail; none now clears every head to standalone master."""
    from bfield.operations.sensor_setup import apply_sync_roles

    order = []

    class Head:
        def __init__(self, name):
            self.name = name

        def set_master(self, is_master):
            order.append((self.name, is_master))

        def status(self):
            return {}

    class Ctx:
        def warn(self, msg):
            pass

        def say(self, tag, msg):
            pass

    setup = {}
    apply_sync_roles(Ctx(), {"s1": Head("s1")}, "none", setup)
    assert order == [("s1", True)]
    assert setup["sync_cleared"] and setup["sync_roles"] == {"s1": "master"}


def test_roles_send_heater_sync_then_modulation_bytes():
    """QuSpin 2026-11: 78/73 (N/I) are the heater sync; the modulation
    master/slave is 113/114 (q/r). Both go out, heater sync first."""
    from bfield.devices.qzfm import QZFMSensor

    sent = []

    class Ser:
        def write(self, data):
            sent.append(bytes(data))
            return len(data)

    class Q:
        ser = Ser()

    class Ctx:
        def warn(self, msg):
            pass

    s = QZFMSensor("X", Ctx(), backend=lambda: Q())
    s.qzfm = Q()
    s._call = lambda fn, timeout, what: fn()
    s.set_master(True)
    s.set_master(False)
    from bfield.devices.qzfm import modulation_cmd
    assert sent == [b"N", modulation_cmd(True)[0], b"I", modulation_cmd(False)[0]]
