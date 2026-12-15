"""Slowing (4-shot) > Group fit: Normalised / raw gated TOF toggle"""
import numpy as np, pytest
from test_analysis_gui import app, make_tab, run_and_draw
from analysis_fakes import four_shot_scan
import LatticeEDM_analysis_library as EDM
import tools


def _scans():
    sp = np.linspace(-1.7, -0.7, 30)
    scans = {}
    for k in range(3):
        off = 2*np.exp(-4*np.log(2)*(sp + 1.0)**2/0.2**2)
        on = 1.8*np.exp(-4*np.log(2)*(sp + 1.05)**2/0.2**2)
        scans["011_%d" % k] = four_shot_scan(on, off, sp, noise=0.01, seed=k)
    return scans


def test_raw_fits_returned():
    x = np.linspace(-1.7, -0.7, 41)
    off = tools.Gaussian_FWHM(x, 300., -1.0, 0.05, 40.)
    on = tools.Gaussian_FWHM(x, 250., -1.05, 0.06, 45.)
    r = EDM.FitSlowingOnOff(x, on, off, InVolts=True)
    np.testing.assert_allclose(r["raw fit OFF"]["best fit"], [300., -1.0, 0.05, 40.], rtol=1e-5)
    np.testing.assert_allclose(r["raw fit ON"]["best fit"], [250., -1.05, 0.06, 45.], rtol=1e-5)
    # normalising is linear: same centres and widths
    assert r["raw fit ON"]["best fit"][1] == pytest.approx(r["fit ON"]["best fit"][1])
    assert abs(r["raw fit OFF"]["best fit"][2]) == pytest.approx(abs(r["fit OFF"]["best fit"][2]))


def test_group_fit_toggle(make_tab):
    from analysis_gui.modes.slowing import SlowingTab
    tab = make_tab(SlowingTab)
    run_and_draw(tab, _scans(), {"SigStart": 20, "SigEnd": 30, "CalRestSP": "-1.7"})
    page = [p for p in tab.pages if p.title == "Group fit"][0]
    assert page.value("norm") is True
    page.refresh()
    ax = page.figure.axes[0]
    assert ax.get_ylabel() == "Normalised gated TOF"
    norm_title, norm_legend = ax.get_title(), [t.get_text() for t in ax.get_legend().get_texts()]
    assert max(ax.lines[0].get_ydata()) == pytest.approx(1, abs=0.05)          # Off normalised to 1
    page.selectors["norm"].setChecked(False)
    assert page.last_error is None, page.last_error
    ax = page.figure.axes[0]
    assert ax.get_ylabel() == "Gated TOF (ms.V)"
    g = next(iter(tab.results["groups"].values()))
    np.testing.assert_allclose(ax.lines[0].get_ydata(), g["avg"]["Off"])        # raw data
    np.testing.assert_allclose(ax.lines[2].get_ydata(), g["avg"]["On"])
    # the raw fit curves go through the raw data
    for data, fit in ((ax.lines[0], ax.lines[1]), (ax.lines[2], ax.lines[3])):
        model = np.interp(data.get_xdata(), fit.get_xdata(), fit.get_ydata())
        assert np.max(np.abs(model - data.get_ydata())) < 0.1*np.max(data.get_ydata())
    # same peak shift; legend centres agree with the normalised fits
    assert ax.get_title().split("\n")[1] == norm_title.split("\n")[1]
    raw_legend = [t.get_text() for t in ax.get_legend().get_texts()]
    for a, b in zip(norm_legend, raw_legend):
        assert a.split(":")[0] == b.split(":")[0]
        if ":" in a:
            assert float(a.split(": ")[1].split(" ")[0]) == pytest.approx(float(b.split(": ")[1].split(" ")[0]),
                                                                           rel=1e-3)
    # with the relative frequency toggle too
    page.selectors["freq"].setChecked(True)
    assert page.last_error is None and page.figure.axes[0].get_ylabel() == "Gated TOF (ms.V)"


def test_compare_toggles(make_tab):
    from analysis_gui.modes.slowing import SlowingTab
    sp = np.linspace(-1.7, -0.7, 30)
    scans = _scans()
    for k in range(3):     # a second group, slowed more
        off = 2*np.exp(-4*np.log(2)*(sp + 1.0)**2/0.2**2)
        on = 1.6*np.exp(-4*np.log(2)*(sp + 1.12)**2/0.2**2)
        scans["012_%d" % k] = four_shot_scan(on, off, sp, noise=0.01, seed=10 + k)
    tab = make_tab(SlowingTab)
    run_and_draw(tab, scans, {"SigStart": 20, "SigEnd": 30, "CalRestSP": "-1.7"})
    page = [p for p in tab.pages if p.title == "Compare"][0]
    page.refresh()
    ax = page.figure.axes[0]
    assert ax.get_ylabel() == "Normalised gated TOF" and ax.get_xlabel() == "Velocity (m/s)"
    groups = list(tab.results["groups"].values())
    assert len(groups) == 2
    v_on = [l.get_xdata() for l in ax.lines if l.get_marker() == "o"][0]
    # raw
    page.selectors["norm"].setChecked(False)
    assert page.last_error is None, page.last_error
    ax = page.figure.axes[0]
    assert ax.get_ylabel() == "Gated TOF (ms.V)"
    pts = [l for l in ax.lines if l.get_marker() == "o"]
    np.testing.assert_allclose(pts[0].get_ydata(), groups[0]["avg"]["On"])
    np.testing.assert_allclose(pts[1].get_ydata(), groups[0]["avg"]["Off"])
    fit = [l for l in ax.lines if l.get_marker() in ("None", "", None)][0]       # On fit, group 1
    model = np.interp(pts[0].get_xdata(), fit.get_xdata(), fit.get_ydata())
    assert np.max(np.abs(model - pts[0].get_ydata())) < 0.1*np.max(pts[0].get_ydata())
    # relative frequency (with raw still on)
    page.selectors["freq"].setChecked(True)
    assert page.last_error is None, page.last_error
    ax = page.figure.axes[0]
    assert ax.get_xlabel().startswith("Relative frequency (MHz) to rest frame")
    f_on = [l.get_xdata() for l in ax.lines if l.get_marker() == "o"][0]
    k = tab.mhz_per_ms(groups[0]["axis"], tab.last_settings)
    np.testing.assert_allclose(f_on, k*np.asarray(v_on))
    # Gaussian fits drawn in frequency still sit on the points
    pts = [l for l in ax.lines if l.get_marker() == "o"]
    fit = [l for l in ax.lines if l.get_marker() in ("None", "", None)][0]
    order = np.argsort(fit.get_xdata())
    model = np.interp(pts[0].get_xdata(), fit.get_xdata()[order], fit.get_ydata()[order])
    assert np.max(np.abs(model - pts[0].get_ydata())) < 0.1*np.max(pts[0].get_ydata())


def _three_groups():
    sp = np.linspace(-1.7, -0.7, 30)
    scans = _scans()
    for gid, shift, amp in (("012", 1.12, 1.6), ("013", 1.08, 1.7)):
        for k in range(2):
            off = 2*np.exp(-4*np.log(2)*(sp + 1.0)**2/0.2**2)
            on = amp*np.exp(-4*np.log(2)*(sp + shift)**2/0.2**2)
            scans["%s_%d" % (gid, k)] = four_shot_scan(on, off, sp, noise=0.01, seed=20 + k)
    return scans


def test_legend_order_parsing():
    from analysis_gui.modes.slowing import SlowingTab
    labels = ["011 011, 12 ms", "012 012, 12 ms", "013 013, 12 ms"]
    assert SlowingTab.legend_order(labels, "") == ([0, 1, 2], [])
    assert SlowingTab.legend_order(labels, "3, 1, 2") == ([2, 0, 1], [])
    assert SlowingTab.legend_order(labels, "3") == ([2, 0, 1], [])                # rest follow
    assert SlowingTab.legend_order(labels, "013, 011") == ([2, 0, 1], [])         # by group name
    assert SlowingTab.legend_order(labels, "2;2, x9, 5") == ([1, 0, 2], ["x9", "5"])


def test_compare_off_and_legend_order(make_tab):
    from analysis_gui.modes.slowing import SlowingTab
    tab = make_tab(SlowingTab)
    run_and_draw(tab, _three_groups(), {"SigStart": 20, "SigEnd": 30, "CalRestSP": "-1.7"})
    page = [p for p in tab.pages if p.title == "Compare"][0]
    page.refresh()
    ax = page.figure.axes[0]
    n_groups = len(tab.results["groups"])
    assert n_groups == 3
    assert len([l for l in ax.lines if l.get_linestyle() == "-."]) == n_groups
    default = [t.get_text() for t in ax.get_legend().get_texts()]
    # Off shots hidden
    page.selectors["off"].setChecked(False)
    assert page.last_error is None, page.last_error
    ax = page.figure.axes[0]
    assert not [l for l in ax.lines if l.get_linestyle() == "-."]
    assert len([l for l in ax.lines if l.get_marker() == "o"]) == n_groups       # On points only
    assert "Off shots hidden" in ax.get_title()
    # legend order
    page.selectors["order"].setText("3, 1")
    page.selectors["order"].editingFinished.emit()
    assert page.last_error is None, page.last_error
    got = [t.get_text() for t in page.figure.axes[0].get_legend().get_texts()]
    assert got == [default[2], default[0], default[1]]
    # each legend entry keeps its own colour
    h = page.figure.axes[0].get_legend().legend_handles
    on_lines = {l.get_label(): l.get_color() for l in page.figure.axes[0].lines if not l.get_label().startswith("_")}
    assert [hh.get_color() for hh in h] == [on_lines[t] for t in got]
    page.selectors["order"].setText("nope")
    page.selectors["order"].editingFinished.emit()
    assert "no group matches nope" in page.figure.axes[0].get_title()
