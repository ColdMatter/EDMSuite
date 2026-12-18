"""Deconvolution analysis tab: reads CSVs exported by the Slowing tab (and a
single-signal CSV), draws every page and option, rejects a CSV without x."""

import os, numpy as np, pytest
from qtpy import QtWidgets
from test_analysis_gui import app, make_tab, run_and_draw
from analysis_fakes import four_shot_scan, onoff_scan

def export(table, path, monkeypatch):
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(path), "")))
    table.export()

def slowing_csv(make_tab, path, monkeypatch, centre_shift=0.05, width=0.2, groups=None):
    from analysis_gui.modes.slowing import SlowingTab
    sp = np.linspace(-1.7, -0.7, 30)
    scans = {}
    for fid in ["011", "012"]:
        for k in range(3):
            off = 2*np.exp(-4*np.log(2)*(sp + 1.0)**2/width**2)
            on = 1.8*np.exp(-4*np.log(2)*(sp + 1.0 + centre_shift)**2/width**2)
            scans["%s_%d" % (fid, k)] = four_shot_scan(on, off, sp, noise=0.01, seed=k)
    tab = make_tab(SlowingTab)
    run_and_draw(tab, scans, {"SigStart": 20, "SigEnd": 30, "CalRestSP": "-1.7"}, groups)
    export(tab.tables["tofs"], path, monkeypatch)
    return tab

def test_deconvolution_tab(make_tab, tmp_path, monkeypatch):
    from analysis_gui.modes.deconvolution import DeconvolutionTab, parse_spectra
    slowing_csv(make_tab, tmp_path / "005_perpProbeSpectrum.csv", monkeypatch, width=0.1)
    st = slowing_csv(make_tab, tmp_path / "006 angledProbeSpectrum.csv", monkeypatch)
    sp = parse_spectra(str(tmp_path / "006 angledProbeSpectrum.csv"))
    assert [s["group"] for s in sp] == ["011 011", "012 012"]
    rows = [r for r in st.tables["tofs"].rows if r["file IDs"] == "011"]
    np.testing.assert_allclose(sp[0]["x"], sorted(r["relativeFreq (MHz)"] for r in rows))
    assert set(sp[0]["signals"]) == {"gated TOF", "normalised"}
    tab = make_tab(DeconvolutionTab)
    for role in ("perp", "angled"):
        tab.selectors[role].refresh()
    assert [os.path.basename(p) for _, p in tab.selectors["perp"].files] == ["005_perpProbeSpectrum.csv"]
    assert [f for f, _ in tab.selectors["angled"].files] == ["006_angledProbeSpectrum"]
    tab.selectors["perp"]._load(); tab.selectors["angled"]._load()
    assert not tab.messages, tab.messages
    for page in tab.pages:
        page.refresh(); assert page.last_error is None, page.last_error
    over = tab.pages[2]
    ax = over.figure.axes[0]
    assert [l.get_label() for l in ax.lines] == ["Angled, Off shots", "Angled, On shots", "Perpendicular, Off shots"]
    assert all(np.nanmax(np.abs(l.get_ydata())) == pytest.approx(1) for l in ax.lines)
    assert ax.get_xlabel() == "Relative frequency (MHz)"
    assert len(tab.tables["overlay"].rows) == 3*30
    # every page option draws
    for shots in ["On", "Off", "On and Off"]:
        tab.pages[1].selectors["shots"].setCurrentText(shots); assert tab.pages[1].last_error is None
    for sig in ["gated TOF", "normalised"]:
        for p in tab.pages:
            if "signal" in p.selectors:
                p.selectors["signal"].setCurrentText(sig)
            p.refresh(); assert p.last_error is None, p.last_error
    over.selectors["norm"].setChecked(False); assert over.last_error is None
    over.selectors["perp curve"].setCurrentText("On"); assert over.last_error is None
    assert over.figure.axes[0].lines[-1].get_label() == "Perpendicular, On shots"
    assert tab.pages[0].figure.axes[0].get_title().startswith("Perpendicular probe: 005_perpProbeSpectrum")

def test_deconvolution_single_signal_and_bad_csv(make_tab, tmp_path):
    from analysis_gui.modes.deconvolution import DeconvolutionTab
    (tmp_path / "a_perpProbe.csv").write_text("x (MHz),On signal (ms.V),SEM,points\n-5,1,0.1,3\n0,3,0.1,3\n5,1,0.2,3\n")
    (tmp_path / "b_perpProbe.csv").write_text("setpoint (V),ratio\n1,2\n")
    tab = make_tab(DeconvolutionTab)
    tab.selectors["perp"].refresh()
    tab.selectors["perp"]._load()
    assert "no relative frequency column" in tab.selectors["perp"].status.text()
    assert list(tab.spectra["perp"]) == ["a_perpProbe"]
    for page in tab.pages:
        page.refresh(); assert page.last_error is None, page.last_error
    assert [l.get_label() for l in tab.pages[2].figure.axes[0].lines] == ["Perpendicular, On shots"]


def test_richardson_lucy_recovers_known_spectrum():
    from analysis_gui.modes.deconvolution import make_kernel, deconvolve, peak_stats
    g = lambda x, c, w: np.exp(-4*np.log(2)*(x - c)**2/w**2)
    rng = np.random.default_rng(1)
    x = np.arange(-140, 0.01, 2.0)
    xp = np.arange(-160, -20.01, 1.5)
    perp = 3*g(xp, -92, 10) + 0.5 + rng.normal(0, 0.02, len(xp))      # flat baseline
    kern = make_kernel(xp, perp, 2.0)
    assert kern["baseline"] == pytest.approx(0.5 - 0.02*1.4, abs=0.02)   # mean of the lowest 20%
    assert make_kernel(xp, perp, 2.0, baseline_percent=50)["baseline"] > kern["baseline"]
    assert kern["centroid"] == pytest.approx(-92, abs=0.5)
    assert np.sum(kern["k"]) == pytest.approx(1)
    xs = np.arange(-200, 200.01, 0.25)
    truth = g(xs, 22, 20)                                   # shift from the perp line
    meas = 2*np.array([np.sum(truth*g(xi - xs + 92, 0, 10)) for xi in x])*0.25/(10*1.0645) + 0.3
    r = deconvolve(x, meas + rng.normal(0, 0.01, len(x)), kern, 50)
    # shown over the angled x range; determined where the whole kernel is on the data
    # (kernel at the perp line, -92 MHz: the angled range shifted by +92)
    off = kern["centroid"]
    assert r["estimate x"][0] == pytest.approx(x[0] - off, abs=2.01)
    assert r["estimate x"][-1] == pytest.approx(x[-1] - off, abs=2.01)
    assert not r["determined"].all() and r["determined"].any()
    det = r["determined"]
    c, w = peak_stats(r["estimate x"][det], r["estimate"][det] - np.median(r["estimate"][det]))
    assert r["estimate x"][np.argmax(r["estimate"])] == pytest.approx(22, abs=2.1)
    assert w == pytest.approx(20, abs=1.5)
    assert np.std(r["model"] - r["data"]) < 0.015
    rc = deconvolve(x, meas, make_kernel(xp, perp, 2.0, recentre=True), 50)
    assert len(rc["estimate x"]) == len(x)
    assert rc["estimate x"][np.argmax(rc["estimate"])] == pytest.approx(-70, abs=2.1)   # on the data's axis


def test_deconvolution_page(make_tab, tmp_path, monkeypatch):
    from analysis_gui.modes.deconvolution import DeconvolutionTab
    slowing_csv(make_tab, tmp_path / "005_perpProbeSpectrum.csv", monkeypatch, centre_shift=0, width=0.08)
    slowing_csv(make_tab, tmp_path / "006_angledProbeSpectrum.csv", monkeypatch)
    tab = make_tab(DeconvolutionTab)
    for role in ("perp", "angled"):
        tab.selectors[role].refresh()
        tab.selectors[role]._load()
    page = [p for p in tab.pages if p.title == "Deconvolution"][0]
    assert tab.pages.index(page) == 3
    # signal choices: just signal (ms.V) and normalised; no kernel curve selector
    combo = page.selectors["signal"]
    assert [combo.itemText(i) for i in range(combo.count())] == ["signal (ms.V)", "normalised"]
    assert "perp curve" not in page.selectors
    combo.setCurrentText("signal (ms.V)")
    page.refresh()
    assert page.last_error is None, page.last_error
    assert page.figure.axes[1].get_ylabel() == "gated TOF (ms.V)"
    assert page.figure.axes[2].get_ylabel() == "Deconvolved gated TOF (ms.V)"
    assert page.figure.axes[0].lines[0].get_label() == "Perpendicular, Off shots"
    combo.setCurrentText("normalised")
    assert page.last_error is None, page.last_error
    assert page.figure.axes[1].get_ylabel() == "normalised"
    for sig in ["signal (ms.V)", "normalised"]:
        page.selectors["signal"].setCurrentText(sig)
        page.selectors["baseline"].setValue(35)
        for recentre in (False, True):
            page.selectors["recentre"].setChecked(recentre)
            for it in (1, 50):
                page.selectors["iterations"].setValue(it)
                assert page.last_error is None, page.last_error
    # automatic stopping, Tikhonov (auto and fixed), bootstrap band
    page.selectors["iterations"].setValue(0)
    assert page.last_error is None, page.last_error
    assert "(auto)" in page.figure.axes[2].get_title() and "chi2/point" in page.figure.axes[2].get_title()
    page.selectors["method"].setCurrentText("Tikhonov")
    assert page.last_error is None, page.last_error
    assert page.figure.axes[2].get_title().startswith("Tikhonov, log10(lambda)")
    page.selectors["smoothing"].setValue(1)
    assert page.last_error is None, page.last_error
    page.selectors["bootstrap"].setValue(20)
    assert page.last_error is None, page.last_error
    assert "band: 16-84 % of 20 bootstrap runs" in page.figure.axes[2].get_title().replace(chr(10), ' ')
    assert any("On shots deconvolved 84%" in r for r in tab.tables["deconvolution"].rows)
    page.selectors["method"].setCurrentText("Richardson-Lucy")
    page.selectors["iterations"].setValue(50)
    page.selectors["bootstrap"].setValue(0)
    rows = tab.tables["deconvolution"].rows
    assert any("On shots deconvolved" in r for r in rows) and any("Off shots data" in r for r in rows)
    ax = page.figure.axes[2]
    assert ax.get_title().startswith("Richardson-Lucy, 50 iterations")
    assert "centroid" not in ax.get_title() and "resampled" not in ax.get_title()
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["Off shots", "On shots"]

    assert page.figure.axes[2].get_title().split("\n")[0].endswith(
        "  (dashed: using padded zeros for the kernel wings)")
    assert any(r.get("fully determined") is False for r in rows) and any(r.get("fully determined") for r in rows)
    # dual x axis: frequency on top, velocity (f x 0.552 um / cos 45 deg) at the bottom
    assert ax.xaxis.get_label_position() == "top"
    from analysis_gui.modes.deconvolution import mhz_to_ms, ms_to_mhz
    assert mhz_to_ms(10) == pytest.approx(10*0.552/np.cos(np.pi/4))
    assert ms_to_mhz(mhz_to_ms(-37.5)) == pytest.approx(-37.5)
    assert any(c.get_xlabel().startswith("Velocity (m/s)") for c in ax.child_axes)
    # solid lines at y = 0 and at -7 m/s
    from analysis_gui.modes.deconvolution import ms_to_mhz
    flat = [l for l in ax.lines if l.get_linestyle() == "-" and len(set(l.get_ydata())) == 1]
    vert = [l for l in ax.lines if l.get_linestyle() == "-" and len(set(l.get_xdata())) == 1]
    assert any(l.get_ydata()[0] == 0 for l in flat)
    assert any(l.get_xdata()[0] == pytest.approx(ms_to_mhz(-7)) for l in vert)
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["Off shots", "On shots"]


def test_auto_stopping_tikhonov_bootstrap():
    from analysis_gui.modes.deconvolution import make_kernel, deconvolve, bootstrap, peak_stats
    g = lambda x, c, w: np.exp(-4*np.log(2)*(x - c)**2/w**2)
    rng = np.random.default_rng(5)
    x = np.arange(-140, 0.01, 2.0)
    xp = np.arange(-160, -20.01, 1.5)
    xs = np.arange(-300, 300, 0.25)
    pe = np.full(len(xp), 0.03)
    perp = 3*g(xp, -92, 10) + 0.5 + rng.normal(0, 1, len(xp))*pe
    truth = g(xs, -90, 12) + 0.6*g(xs, -60, 8)                       # two peaks, no shape assumed
    clean = 2*np.array([np.sum(truth*g(xi - xs, 0, 10)) for xi in x])*0.25/(10*1.0645) + 0.3
    err = np.full(len(x), 0.02)
    d = clean + rng.normal(0, 1, len(x))*err
    k = make_kernel(xp, perp, 2.0, recentre=True)
    for method, kw in [("Richardson-Lucy", {"iterations": None}), ("Tikhonov", {"log_lambda": None})]:
        r = deconvolve(x, d, k, err=err, method=method, **kw)
        assert r["chi2"] == pytest.approx(1, abs=0.3)                 # stopped / smoothed at the errors
        det = r["determined"]
        ex, est = r["estimate x"][det], r["estimate"][det] - np.median(r["estimate"][det])
        peaks = [ex[i] for i in range(1, len(est) - 1)
                 if est[i] > est[i - 1] and est[i] > est[i + 1] and est[i] > 0.15*est.max()]
        assert peaks == pytest.approx([-90, -60], abs=2.1), (method, peaks)
        lo, hi = bootstrap(x, d, err, xp, perp, pe, 2.0, {"recentre": True}, 30, method,
                           r["iterations"], r["log lambda"], r["estimate x"])
        assert np.all(lo[det] <= r["estimate"][det] + 1e-9) or np.mean(lo[det] <= r["estimate"][det]) > 0.8
        assert np.all(hi >= lo) and np.nanmedian(hi - lo) > 0
    with pytest.raises(ValueError, match="needs the errors"):
        deconvolve(x, d, k, iterations=None)
    # errors 10x too small: chi2 can't reach 1, so auto stops when it stalls, not at the cap
    r = deconvolve(x, d, k, iterations=None, err=err/10)
    assert r["stalled"] and r["chi2"] > 1 and r["iterations"] < 2000


def test_deconvolution_signal_from_setpoint_export(make_tab, tmp_path):
    """A perp CSV from the Setpoint tab (On signal (ms.V)) pairs with an angled
    gated TOF CSV under the one "signal (ms.V)" choice"""
    from analysis_gui.modes.deconvolution import DeconvolutionTab
    x = np.arange(-40, 40.1, 2.)
    perp = 0.2 + np.exp(-x**2/50)
    (tmp_path / "a_perpProbe.csv").write_text("x (MHz),On signal (ms.V),SEM\n" + "".join(
        "%g,%g,0.01\n" % (xi, yi) for xi, yi in zip(x, perp)))
    ang = 0.1 + np.exp(-(x + 5)**2/200)
    (tmp_path / "b_angledProbe.csv").write_text(
        "relativeFreq (MHz),On gated TOF,On gated TOF err,Off gated TOF,Off gated TOF err\n" + "".join(
            "%g,%g,0.01,%g,0.01\n" % (xi, yi, yi) for xi, yi in zip(x, ang)))
    tab = make_tab(DeconvolutionTab)
    for role in ("perp", "angled"):
        tab.selectors[role].refresh()
        tab.selectors[role]._load()
    page = tab.pages[3]
    page.selectors["signal"].setCurrentText("signal (ms.V)")
    page.refresh()
    assert page.last_error is None, page.last_error
    assert page.figure.axes[0].lines[0].get_label() == "Perpendicular, On shots"   # its only curve
    assert page.figure.axes[2].get_ylabel() == "Deconvolved gated TOF (ms.V)"


def test_comparison_page(make_tab, tmp_path, monkeypatch):
    from analysis_gui.modes.deconvolution import DeconvolutionTab, ms_to_mhz
    slowing_csv(make_tab, tmp_path / "005_perpProbeSpectrum.csv", monkeypatch, centre_shift=0, width=0.08)
    slowing_csv(make_tab, tmp_path / "006_angledProbeSpectrum.csv", monkeypatch)      # two groups
    tab = make_tab(DeconvolutionTab)
    for role in ("perp", "angled"):
        tab.selectors[role].refresh()
        tab.selectors[role]._load()
    page = [p for p in tab.pages if p.title == "Comparison"][0]
    assert tab.pages.index(page) == 4
    names = list(tab.spectra["angled"])
    assert len(names) == 2 and tab.picker.selected() == names        # all shown at first
    page.selectors["off mean"].setChecked(False)        # the Off average is tested separately
    page.refresh()
    assert page.last_error is None, page.last_error
    axd, axr = page.figure.axes[:2]
    assert [t.get_text() for t in axd.get_legend().get_texts()] == names
    assert [t.get_text() for t in axr.get_legend().get_texts()] == names
    assert len([l for l in axd.lines if l.get_marker() == "o"]) == 2     # data
    assert len([l for l in axd.lines if l.get_linestyle() == "-"]) == 2  # reconvolved
    assert axr.xaxis.get_label_position() == "top"
    assert any(c.get_xlabel().startswith("Velocity (m/s)") for c in axr.child_axes)
    assert any(len(set(l.get_xdata())) == 1 and l.get_xdata()[0] == pytest.approx(ms_to_mhz(-7))
               for l in axr.lines)
    assert axr.get_ylabel() == "Deconvolved gated TOF (ms.V)"
    assert axr.get_title() == "Deconvolved distributions"
    assert axd.get_title() == "On shots: data (points) and reconvolved estimates (lines)"
    rows = tab.tables["comparison"].rows
    assert {"%s deconvolved On" % n for n in names} <= set().union(*rows)
    # the On curves match the Deconvolution page's for the same spectrum
    tab.deconv_page.selectors["angled"].setCurrentText(names[1])
    tab.deconv_page.refresh()
    dec = {r["x (MHz)"]: r.get("On shots deconvolved") for r in tab.tables["deconvolution"].rows}
    page.refresh()
    cmp_ = {r["x (MHz)"]: r.get("%s deconvolved On" % names[1]) for r in tab.tables["comparison"].rows}
    common = [x for x in dec if dec[x] is not None and cmp_.get(x) is not None]
    assert common and all(dec[x] == pytest.approx(cmp_[x]) for x in common)
    # select one, none, all
    tab.picker.boxes[names[0]].setChecked(False)
    assert page.last_error is None, page.last_error
    assert [t.get_text() for t in page.figure.axes[1].get_legend().get_texts()] == [names[1]]
    assert tab.picker.text() == "1 of 2 shown"
    tab.picker.set_all(False)
    assert not page.figure.axes or "Select" in page.figure.texts[0].get_text() if page.figure.texts else True
    tab.picker.set_all(True)
    assert len(page.figure.axes[1].get_legend().get_texts()) == 2
    # Deconvolution settings carry over (method)
    tab.deconv_page.selectors["method"].setCurrentText("Tikhonov")
    assert page.dirty
    page.refresh()
    assert page.last_error is None and "Tikhonov" in tab.comparison_details


def test_comparison_bootstrap_bands(make_tab, tmp_path, monkeypatch):
    """Bootstrap runs > 0 shades a 16-84 % band on the Comparison page too,
    the same as the Deconvolution page's for the same spectrum, and puts it
    in the Comparison data table"""
    from matplotlib.collections import PolyCollection
    from analysis_gui.modes.deconvolution import DeconvolutionTab
    slowing_csv(make_tab, tmp_path / "005_perpProbeSpectrum.csv", monkeypatch, centre_shift=0, width=0.08)
    slowing_csv(make_tab, tmp_path / "006_angledProbeSpectrum.csv", monkeypatch)      # two groups
    tab = make_tab(DeconvolutionTab)
    for role in ("perp", "angled"):
        tab.selectors[role].refresh()
        tab.selectors[role]._load()
    page = [p for p in tab.pages if p.title == "Comparison"][0]
    names = list(tab.spectra["angled"])
    page.refresh()
    assert not [c for c in page.figure.axes[1].collections if isinstance(c, PolyCollection)]   # off: no band
    tab.deconv_page.selectors["bootstrap"].setValue(15)
    page.refresh()
    assert page.last_error is None, page.last_error
    axr = page.figure.axes[1]
    assert len([c for c in axr.collections if isinstance(c, PolyCollection)]) == 3    # 2 On + Off mean
    assert "band: 16-84 % of 15 bootstrap runs" in tab.comparison_details
    assert "no errors" not in tab.comparison_details          # the groups of 3 scans have errors
    rows = tab.tables["comparison"].rows
    for n in names:
        lo = np.array([r["%s deconvolved On 16%%" % n] for r in rows if "%s deconvolved On 16%%" % n in r])
        hi = np.array([r["%s deconvolved On 84%%" % n] for r in rows if "%s deconvolved On 84%%" % n in r])
        assert len(lo) and np.all(hi[np.isfinite(hi)] >= lo[np.isfinite(lo)] - 1e-12)
        assert np.nanmax(hi - lo) > 0
    # same band as the Deconvolution page (same seed and settings)
    tab.deconv_page.selectors["angled"].setCurrentText(names[1])
    tab.deconv_page.refresh()
    assert tab.deconv_page.last_error is None, tab.deconv_page.last_error
    dec = {r["x (MHz)"]: r.get("On shots deconvolved 84%") for r in tab.tables["deconvolution"].rows}
    page.refresh()
    cmp_ = {r["x (MHz)"]: r.get("%s deconvolved On 84%%" % names[1]) for r in tab.tables["comparison"].rows}
    common = [x for x in dec if dec[x] is not None and cmp_.get(x) is not None and np.isfinite(dec[x])]
    assert common and all(dec[x] == pytest.approx(cmp_[x]) for x in common)
    tab.deconv_page.selectors["bootstrap"].setValue(0)


def test_angled_background_removed():
    """A flat offset on the angled spectrum is removed before deconvolving:
    the result matches the offset-free deconvolution, and the bootstrap
    re-estimates the level for every jittered copy"""
    from analysis_gui.modes.deconvolution import make_kernel, deconvolve, bootstrap
    g = lambda x, c, w: np.exp(-4*np.log(2)*(x - c)**2/w**2)
    x = np.arange(-140, 0.01, 2.0)
    xp = np.arange(-160, -20.01, 1.5)
    kern = make_kernel(xp, 3*g(xp, -92, 10) + 0.5, 2.0, recentre=True)
    meas = 2*g(x, -70, 22)                     # zero far from the peak
    for method, kw in [("Richardson-Lucy", {"iterations": 40}), ("Tikhonov", {"log_lambda": 0.})]:
        ref = deconvolve(x, meas, kern, method=method, **kw)
        r = deconvolve(x, meas + 0.4, kern, method=method, background_percent=20, **kw)
        assert ref["background"] is None
        assert r["background"] == pytest.approx(0.4, abs=1e-3)
        np.testing.assert_allclose(r["data"], ref["data"], atol=2e-3)
        np.testing.assert_allclose(r["estimate"], ref["estimate"], atol=0.02*ref["estimate"].max())
        # without removing it, the offset leaks into the estimate
        raw = deconvolve(x, meas + 0.4, kern, method=method, **kw)
        assert np.abs(raw["estimate"] - ref["estimate"]).max() > 0.1*ref["estimate"].max()
    err = np.full(len(x), 0.05)
    meas_n = meas + 0.4 + np.random.default_rng(3).normal(0, 0.05, len(x))
    r = deconvolve(x, meas_n, kern, 40, err, background_percent=20)
    lo, hi = bootstrap(x, meas_n, err, xp, 3*g(xp, -92, 10) + 0.5, None, 2.0, {"recentre": True}, 30,
                       "Richardson-Lucy", 40, None, r["estimate x"], background_percent=20)
    pk = np.argmax(r["estimate"])
    assert lo[pk] <= r["estimate"][pk] <= hi[pk] and hi[pk] > lo[pk]


def test_angled_background_option_in_gui(make_tab, tmp_path, monkeypatch):
    from analysis_gui.modes.deconvolution import DeconvolutionTab
    slowing_csv(make_tab, tmp_path / "005_perpProbeSpectrum.csv", monkeypatch, centre_shift=0, width=0.08)
    slowing_csv(make_tab, tmp_path / "006_angledProbeSpectrum.csv", monkeypatch)
    tab = make_tab(DeconvolutionTab)
    for role in ("perp", "angled"):
        tab.selectors[role].refresh()
        tab.selectors[role]._load()
    page = tab.deconv_page
    assert page.value("angled background") == 0          # off by default
    page.refresh()
    assert "background" not in page.figure.axes[2].get_title()
    off_rows = tab.tables["deconvolution"].rows
    page.selectors["angled background"].setValue(20)
    assert page.last_error is None, page.last_error
    assert "background" in page.figure.axes[2].get_title().replace(chr(10), ' ') and "lowest 20%" in page.figure.axes[2].get_title().replace(chr(10), ' ')
    assert any("background removed" in t.get_text() for t in page.figure.axes[1].get_legend().get_texts())
    rows = tab.tables["deconvolution"].rows
    assert any("On shots background removed" in r for r in rows)
    assert any("On shots deconvolved" in r for r in rows) and rows != off_rows
    cmp_page = [p for p in tab.pages if p.title == "Comparison"][0]
    cmp_page.refresh()
    assert cmp_page.last_error is None, cmp_page.last_error
    assert "background removed (lowest 20%)" in tab.comparison_details
    page.selectors["angled background"].setValue(0)


def test_comparison_off_average(make_tab, tmp_path, monkeypatch):
    """The Comparison page also deconvolves the Off shots averaged over the
    angled spectra shown, with bands and table columns"""
    from analysis_gui.modes.deconvolution import DeconvolutionTab
    slowing_csv(make_tab, tmp_path / "005_perpProbeSpectrum.csv", monkeypatch, centre_shift=0, width=0.08)
    slowing_csv(make_tab, tmp_path / "006_angledProbeSpectrum.csv", monkeypatch)      # two groups
    tab = make_tab(DeconvolutionTab)
    for role in ("perp", "angled"):
        tab.selectors[role].refresh()
        tab.selectors[role]._load()
    page = [p for p in tab.pages if p.title == "Comparison"][0]
    names = list(tab.spectra["angled"])
    assert page.value("off mean")                       # on by default
    page.refresh()
    assert page.last_error is None, page.last_error
    axd, axr = page.figure.axes[:2]
    assert [t.get_text() for t in axr.get_legend().get_texts()] == names + ["Off, mean of 2"]
    assert axd.get_title() == "On shots and the Off average: data (points) and reconvolved estimates (lines)"
    assert axr.get_title() == "Deconvolved distributions"
    assert "Off: mean of the Off shots of" in tab.comparison_details
    assert "errors propagated" in tab.comparison_details
    # the average of the two groups' Off curves, deconvolved as one curve
    avg = tab.average_off(names, tab.deconv_page.value("signal"))
    sname, curves = tab._signal(tab.spectra["angled"][names[0]], tab.deconv_page.value("signal"))
    y0, e0 = curves["Off"]
    y1, e1 = tab._signal(tab.spectra["angled"][names[1]], tab.deconv_page.value("signal"))[1]["Off"]
    m, e = avg["signals"][sname]["Off"]
    np.testing.assert_allclose(m, (np.asarray(y0) + np.asarray(y1))/2)
    np.testing.assert_allclose(e, np.sqrt(np.asarray(e0)**2 + np.asarray(e1)**2)/2)
    rows = tab.tables["comparison"].rows
    assert any("Off mean deconvolved" in r for r in rows)
    # with one spectrum shown it is that spectrum's Off shots, as on the Deconvolution page
    tab.picker.set_all(False)
    tab.picker.boxes[names[1]].setChecked(True)
    assert page.last_error is None, page.last_error
    assert "Off, mean of 1" in [t.get_text() for t in page.figure.axes[1].get_legend().get_texts()]
    tab.deconv_page.selectors["angled"].setCurrentText(names[1])
    tab.deconv_page.refresh()
    dec = {r["x (MHz)"]: r.get("Off shots deconvolved") for r in tab.tables["deconvolution"].rows}
    page.refresh()
    cmp_ = {r["x (MHz)"]: r.get("Off mean deconvolved") for r in tab.tables["comparison"].rows}
    common = [x for x in dec if dec[x] is not None and cmp_.get(x) is not None]
    assert common and all(dec[x] == pytest.approx(cmp_[x]) for x in common)
    tab.picker.set_all(True)
    # bands
    tab.deconv_page.selectors["bootstrap"].setValue(10)
    page.refresh()
    assert page.last_error is None, page.last_error
    assert any("Off mean deconvolved 84%" in r for r in tab.tables["comparison"].rows)
    tab.deconv_page.selectors["bootstrap"].setValue(0)
    # off
    page.selectors["off mean"].setChecked(False)
    assert page.last_error is None, page.last_error
    assert [t.get_text() for t in page.figure.axes[1].get_legend().get_texts()] == names
    assert not any("Off mean deconvolved" in r for r in tab.tables["comparison"].rows)
    page.selectors["off mean"].setChecked(True)


# ------------------------------------------------------------------ ScanMaster (.zip) files

def fake_slowing_scans(centre_shift=0.05, width=0.2, ids=("011", "012"), passes=3):
    """{label: arrays} of 4-shot setpoint scans, as slowing_csv makes, with their file paths"""
    sp = np.linspace(-1.7, -0.7, 30)
    scans = {}
    for fid in ids:
        for k in range(passes):
            off = 2*np.exp(-4*np.log(2)*(sp + 1.0)**2/width**2)
            on = 1.8*np.exp(-4*np.log(2)*(sp + 1.0 + centre_shift)**2/width**2)
            a = four_shot_scan(on, off, sp, noise=0.01, seed=k)
            a["file"] = "C:/data/%s_angledProbe.zip" % fid
            scans["%s_%d" % (fid, k)] = a
    return scans


ZIP_S = {"SigStart": 20., "SigEnd": 30., "UseSetpoint": True, "fTHz": 542, "Resonance": 542.809124,
         "CalTCLconv": -133.9}


def test_zip_spectra_match_slowing_export(make_tab, tmp_path, monkeypatch):
    """Spectra straight from the scans are the Slowing tab's Group gated TOFs export"""
    from analysis_gui.modes.slowing import SlowingTab
    from analysis_gui.modes.deconvolution import parse_spectra, spectra_from_scans
    scans = fake_slowing_scans()
    tab = make_tab(SlowingTab)
    run_and_draw(tab, scans, {"SigStart": 20, "SigEnd": 30, "CalRestSP": "-1.7"})
    export(tab.tables["tofs"], tmp_path / "x.csv", monkeypatch)
    csv = parse_spectra(str(tmp_path / "x.csv"))
    zipped, problems = spectra_from_scans(scans, ZIP_S, -1.7)
    assert not problems
    assert [s["name"] for s in zipped] == ["011_angledProbe", "012_angledProbe"]
    for c, z in zip(csv, zipped):
        np.testing.assert_allclose(z["x"], c["x"], rtol=1e-9)
        for sig, csig in (("gated TOF", "gated TOF"), ("normalised", "normalised")):
            for shot in ("On", "Off"):
                for k in range(2):
                    np.testing.assert_allclose(z["signals"][sig][shot][k], c["signals"][csig][shot][k], rtol=1e-6)
    # relative frequency from the setpoints: (setpoint - zero setpoint) x TCL calibration
    sp = np.sort(scans["011_0"]["scan params"])
    np.testing.assert_allclose(np.sort(zipped[0]["x"]), np.sort((sp + 1.7)*-133.9), rtol=1e-9)
    # a group averages files; a single scan gets the errors over its shots
    grouped, _ = spectra_from_scans(scans, ZIP_S, -1.7, "011+012")
    assert [s["name"] for s in grouped] == ["011+012"] and len(grouped[0]["scans"]) == 6
    single, _ = spectra_from_scans({"011_0": scans["011_0"]}, ZIP_S, -1.7)
    assert np.all(single[0]["signals"]["gated TOF"]["On"][1] > 0)


def test_deconvolution_tab_zip(make_tab, tmp_path, monkeypatch, app):
    """The panels switched to ScanMaster files load them in the background and every page draws"""
    from analysis_gui import data
    from analysis_gui.modes.deconvolution import DeconvolutionTab
    fakes = {"perp": fake_slowing_scans(centre_shift=0, width=0.08, ids=("001",)),
             "angled": fake_slowing_scans(ids=("002", "003"))}
    by_id = {}
    for role, scans in fakes.items():
        for label, a in scans.items():
            by_id.setdefault(data.label_id(label), []).append(a)
    for name in ["001_perpProbe.zip", "002_angledProbe.zip", "003_angledProbe.zip", "004_other.csv"]:
        (tmp_path / name).write_bytes(b"")
    monkeypatch.setattr(data, "read_file", lambda path, passes: (by_id[data.file_id(path)], False))
    tab = make_tab(DeconvolutionTab)
    assert not tab.zip_box.isVisibleTo(tab)                  # CSV panels by default
    for role in ("perp", "angled"):
        tab.file_types[role].setCurrentIndex(1)
        assert tab.selectors[role].ext == ".zip"
    assert tab.zip_box.isVisibleTo(tab)
    assert [f for f, _ in tab.selectors["angled"].files] == ["002", "003"]
    tab.zip_form.set_raw("SigStart", 20)
    tab.zip_form.set_raw("SigEnd", 30)
    tab.zip_form.set_raw("perpRestSP", -1.0)
    for role in ("perp", "angled"):
        tab.selectors[role]._load()
        tab.workers[role].wait(10000)
        for _ in range(5):
            app.processEvents()
        assert tab.workers[role] is None
    assert list(tab.spectra["perp"]) == ["001_angledProbe"]
    assert list(tab.spectra["angled"]) == ["002_angledProbe", "003_angledProbe"]
    assert not tab.messages, tab.messages
    for page in tab.pages:
        page.refresh(); assert page.last_error is None, page.title + "\n" + str(page.last_error)
    # groups and settings are applied to the loaded scans at once
    tab.group_texts["angled"].setText("002+003")
    tab.group_texts["angled"].editingFinished.emit()
    assert list(tab.spectra["angled"]) == ["002+003"]
    before = tab.spectra["perp"]["001_angledProbe"]["signals"]["gated TOF"]["Off"][0].copy()
    tab.zip_form.set_raw("SigEnd", 25)
    tab.zip_form.changed.emit()
    assert not np.allclose(tab.spectra["perp"]["001_angledProbe"]["signals"]["gated TOF"]["Off"][0], before)
    # the choice is remembered
    tab.save()
    again = make_tab(DeconvolutionTab)
    assert again.is_zip("angled") and again.selectors["angled"].ext == ".zip"
    assert again.group_texts["angled"].text() == "002+003"
    # back to CSV
    tab.file_types["angled"].setCurrentIndex(0)
    assert tab.selectors["angled"].ext == ".csv" and [f for f, _ in tab.selectors["angled"].files] == []
