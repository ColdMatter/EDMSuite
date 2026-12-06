"""The live degauss window, headless (Qt offscreen), on a simulated cycle."""

import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
pytest.importorskip("pyqtgraph")

from bfield.gui.dg_live import DgLiveWindow  # noqa: E402
from bfield.operations.degauss_cycle import (DegaussSession,  # noqa: E402
                                             DegaussSettings)


def settings(tmp_path, **kw):
    base = dict(mode="run", port="COM5", amp=8.0, coil="parallel4",
                taper=20.0, soak=5.0, confirm_checklist=True,
                outdir=str(tmp_path / "dg"))
    base.update(kw)
    return DegaussSettings(**base)


def doc_rows(sess):
    with open(os.path.join(sess.outdir, "degauss_session.json")) as fh:
        return json.load(fh)["cycles"][0]["n_rows"]


def test_window_draws_the_cycle(sim_lab, tmp_path):
    ctx, lab = sim_lab(5.0)
    live = DgLiveWindow("test")
    assert live.win is None                 # opens at the first cycle
    sess = DegaussSession(ctx, lab, settings(tmp_path), live=live)
    assert sess.run() == 0
    assert sess.live is live                # never dropped
    tr = live.traces
    assert len(tr.I) == tr.n == doc_rows(sess) > 1000
    assert abs(max(abs(tr.I)) - 8.0) < 0.1
    vx, iy = tr.loops[0].getData()
    assert len(vx) > 1000
    # ramping, soaking, taper, cooldown at least, each marked
    assert len(tr.phase_lines) >= 2 * 4
    assert "outcome: ok" in tr.label.text()
    path = str(tmp_path / "live.png")
    live.win.grab().save(path)
    assert os.path.getsize(path) > 5_000
    live.close()


def test_check_overlays_the_loops(sim_lab, tmp_path):
    ctx, lab = sim_lab(5.0)
    live = DgLiveWindow("test")
    sess = DegaussSession(ctx, lab, settings(tmp_path, mode="check", amp=None,
                                             amps=[2.0, 4.0]), live=live)
    assert sess.run() == 0
    assert len(live.loops) == 2
    assert len(live.traces.legend.items) == 2
    live.close()


def test_replay_overlays_saved_streams(sim_lab, tmp_path, monkeypatch):
    from bfield.gui import dg_live
    ctx, lab = sim_lab(60.0)
    sess = DegaussSession(ctx, lab, settings(tmp_path, taper=10.0, soak=2.0))
    assert sess.run() == 0
    csv_path = os.path.join(sess.outdir, "stream_c01.csv")
    shown = {}

    def fake_hold(self, say=None):
        shown["loops"] = len(self.loops)
        shown["n"] = self.traces.n
        self.close()
    monkeypatch.setattr(dg_live.DgLiveWindow, "hold", fake_hold)
    dg_live.replay([csv_path, csv_path], say=lambda *a: None)
    assert shown["loops"] == 2 and shown["n"] > 1000


def test_impedance_readout_holds_the_settled_value():
    """The DG's Ohm column resets while measuring and counts up while
    ramping (bench 2026-11-06); only the held value is shown."""
    import numpy as np

    from bfield.gui.dg_live import Z_NONE, z_text
    S = np.array([0, 4, 4, 5, 5, 6, 6, 7, 7], dtype=float)
    Z = np.array([0.70, 0.29, 1e-40, 0.05, 0.40, 0.786, 0.783, 0.783, 0.783])
    assert z_text(Z[:1], S[:1]).endswith("0.700 Ω")
    assert "from before; the DG is measuring" in z_text(Z[:3], S[:3])
    assert "0.700" in z_text(Z[:5], S[:5])        # ramp count-up ignored
    assert z_text(Z, S).endswith("0.783 Ω")
    assert z_text(Z[1:5], S[1:5]) == Z_NONE        # nothing settled yet


def test_window_shows_the_impedance(sim_lab, tmp_path):
    ctx, lab = sim_lab(5.0)
    live = DgLiveWindow("test")
    sess = DegaussSession(ctx, lab, settings(tmp_path), live=live)
    assert sess.run() == 0
    assert "measured impedance |Z|" in live.traces.z_label.text()


def test_emf_panel_live_and_in_replay(sim_lab, tmp_path):
    ctx, lab = sim_lab(5.0)
    live = DgLiveWindow("test")
    sess = DegaussSession(ctx, lab, settings(tmp_path, emf=True), live=live)
    assert sess.run() == 0
    tr = live.traces
    assert tr.p_e is not None
    import numpy as np
    t = np.concatenate(tr.emf_t)       # the plot itself is downsampled
    em = json.load(open(os.path.join(sess.outdir, "degauss_session.json"))
                   )["cycles"][0]["emf"]
    assert len(t) == em["n_samples"] > 1000      # every sample reached it
    assert t[0] < 0 < t[-1]                       # from the trigger
    live.win.grab().save(str(tmp_path / "live_emf.png"))
    live.close()
    # replay finds emf_c01.csv beside stream_c01.csv
    from bfield.gui.dg_live import DgTraces
    rp = DgTraces()
    assert rp.show_stream(1, os.path.join(sess.outdir, "stream_c01.csv"))
    assert len(np.concatenate(rp.emf_t)) == em["n_samples"]


def test_no_emf_no_panel(sim_lab, tmp_path):
    ctx, lab = sim_lab(5.0)
    live = DgLiveWindow("test")
    sess = DegaussSession(ctx, lab, settings(tmp_path), live=live)
    assert sess.run() == 0
    assert live.traces.p_e is None
    live.close()
