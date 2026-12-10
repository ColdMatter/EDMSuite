"""Duration tab: 4-shot background subtraction, and the ratio / difference /
normalised difference y options of the Scan and All scans pages"""
import numpy as np
import pytest
from test_analysis_gui import app, make_tab, run_and_draw
from analysis_fakes import onoff_scan, four_shot_scan
import LatticeEDM_analysis_library as EDM
import tools

EXTRA = {"out:pluginName": "ScanMaster.Acquire.Plugins.PGOutputPlugin", "out:parameter": "v0Duration"}
X = np.linspace(100, 5000, 20)
GATES = {"SigStart": 20, "SigEnd": 30, "BkgStart": 60, "BkgEnd": 70}


def _on(i):
    return 2*tools.exp_decay(X, 0.6, 1000. + 200*i, 0.4)


def test_four_shot_gated_matches_background_gate():
    """YAG Off background in the signal gate vs a background gate: same gated pulse"""
    four = four_shot_scan(_on(0), np.full(20, 2.), X, yag_off_level=0.5, extra=EXTRA)
    two = onoff_scan(_on(0), np.full(20, 2.), X, extra=EXTRA)
    a = EDM.FourShotGatedOnOff(four, 20, 30)
    b = EDM.GatedOnOff(two, 20, 30, 60, 70)
    np.testing.assert_allclose(a["on"], b["on"], rtol=1e-3)
    np.testing.assert_allclose(a["off"], b["off"], rtol=1e-3)
    np.testing.assert_allclose(a["ratio"], b["ratio"], rtol=1e-3)
    # without subtracting the YAG Off shot the 0.5 baseline would add 0.5 V x 10 ms = 5 ms.V
    raw = EDM.GatedShots(EDM.DetectorTOFs(four, "off", 0), four["time off"], 20, 30, Tconv=EDM.ScanTconv(four))
    assert raw.mean() - a["off"].mean() == pytest.approx(5.0, rel=0.01)


def _scans(four):
    scans = {}
    for i, label in enumerate(["001_0", "001_1", "002_0"]):
        if four:
            scans[label] = four_shot_scan(_on(i), np.full(20, 2.), X, noise=0.01, seed=i, extra=EXTRA)
        else:
            scans[label] = dict(onoff_scan(_on(i), np.full(20, 2.), X, noise=0.01, seed=i, extra=EXTRA))
    return scans


def test_four_shot_duration_tab(make_tab):
    from analysis_gui.modes.duration import DurationTab
    tab = make_tab(DurationTab)
    scans = _scans(True)
    assert "tick '4-shot pattern'" in tab.check_scan(scans["001_0"])
    r = run_and_draw(tab, scans, dict(GATES, FourShot=True))
    assert tab.check_scan(scans["001_0"]) == ""
    assert "isn't a 4-shot scan" in tab.check_scan(_scans(False)["001_0"])
    assert r["scans"]["001_0"]["fit"]["best fit"][1] == pytest.approx(1000., rel=0.05)
    expect = EDM.FourShotGatedOnOff(scans["001_0"], 20, 30)
    np.testing.assert_allclose(r["scans"]["001_0"]["on"], expect["on"])
    page = next(p for p in tab.pages if p.title == "Scan")
    page.refresh()
    assert page.last_error is None and "YAG Off background" in page.figure.axes[0].get_title()


@pytest.mark.parametrize("four", [False, True])
def test_y_options(make_tab, four):
    from analysis_gui.modes.duration import DurationTab, Y_CHOICES, Y_RATIO, Y_DIFF, Y_NORM
    tab = make_tab(DurationTab)
    scans = _scans(four)
    r = run_and_draw(tab, scans, dict(GATES, FourShot=four))
    s = r["scans"]["001_0"]
    for title in ("Scan", "All scans"):
        page = next(p for p in tab.pages if p.title == title)
        combo = page.selectors["y"]
        assert [combo.itemText(i) for i in range(combo.count())] == Y_CHOICES
        assert (page.value("norm start"), page.value("norm end")) == (15, 30)
    page = next(p for p in tab.pages if p.title == "Scan")
    page.selectors["scan"].setCurrentText("001_0")
    # ratio (unchanged)
    page.refresh()
    ax = page.figure.axes[1]
    np.testing.assert_allclose(ax.lines[0].get_ydata(), s["ratio"])
    assert ax.get_ylabel() == "On/Off ratio"
    # difference
    page.selectors["y"].setCurrentText(Y_DIFF)
    assert page.last_error is None, page.last_error
    ax = page.figure.axes[1]
    np.testing.assert_allclose(ax.lines[0].get_ydata(), s["on"] - s["off"])
    assert ax.get_ylabel() == "On-Off difference (V.ms)"
    assert len(ax.lines) == 1                                  # no fit by default
    assert page.selectors["fit"].isEnabled()
    page.selectors["fit"].setCurrentText("Exponential")
    ax = page.figure.axes[1]
    assert "tau" in ax.get_legend().get_texts()[1].get_text()
    tau = float(ax.get_legend().get_texts()[1].get_text().split("= ")[1].split(" ")[0])
    assert tau == pytest.approx(1000., rel=0.05)              # same decay as the ratio
    page.selectors["fit"].setCurrentText("Gaussian")
    assert page.last_error is None, page.last_error
    text = page.figure.axes[1].get_legend().get_texts()[1].get_text()
    assert "centre" in text or text == "gaussian fit failed"
    page.selectors["fit"].setCurrentText("No fit")
    # normalised difference, default gate 15-30 ms, then 10-40 ms
    page.selectors["y"].setCurrentText(Y_NORM)
    assert page.last_error is None, page.last_error
    if four:
        off = EDM.FourShotGatedOnOff(scans["001_0"], 15, 30)["off"]
    else:
        off = EDM.GatedOnOff(scans["001_0"], 15, 30, 60, 70)["off"]
    np.testing.assert_allclose(page.figure.axes[1].lines[0].get_ydata(), (s["on"] - s["off"])/off)
    assert page.figure.axes[1].get_ylabel() == "(On-Off) / Off gated TOF 15-30 ms"
    page.selectors["norm start"].setValue(10)
    page.selectors["norm end"].setValue(40)
    assert page.last_error is None, page.last_error
    off2 = (EDM.FourShotGatedOnOff(scans["001_0"], 10, 40) if four else
            EDM.GatedOnOff(scans["001_0"], 10, 40, 60, 70))["off"]
    np.testing.assert_allclose(page.figure.axes[1].lines[0].get_ydata(), (s["on"] - s["off"])/off2)
    # All scans: passes and their average in the chosen y
    page = next(p for p in tab.pages if p.title == "All scans")
    page.selectors["file"].setCurrentText("001")
    page.selectors["fit"].setCurrentText("Exponential")
    for mode in (Y_DIFF, Y_NORM, Y_RATIO):
        page.selectors["y"].setCurrentText(mode)
        page.refresh()
        assert page.last_error is None, page.last_error
        ax = page.figure.axes[0]
        avg_line = next(l for l in ax.lines if l.get_label().startswith("average of 2"))
        if mode == Y_DIFF:
            exp = np.mean([r["scans"][l]["on"] - r["scans"][l]["off"] for l in ("001_0", "001_1")], axis=0)
            np.testing.assert_allclose(avg_line.get_ydata(), exp)
        if mode == Y_RATIO:
            np.testing.assert_allclose(avg_line.get_ydata(), r["files"]["001"]["average"]["avg"])
        fit_text = [t.get_text() for t in ax.get_legend().get_texts() if "tau" in t.get_text()][0]
        assert "bad" not in fit_text

    # ratio: always the exponential fit, the fit choice greyed out
    assert not page.selectors["fit"].isEnabled()
    page.selectors["fit"].setCurrentText("No fit")
    page.selectors["y"].setCurrentText(Y_DIFF)
    ax = page.figure.axes[0]
    assert not [t for t in ax.get_legend().get_texts() if "tau" in t.get_text()]
    assert not [t for t in ax.texts if "scattering rate" in t.get_text()]


def test_gaussian_fit_curve():
    from analysis_gui.modes.duration import DurationTab, FIT_GAUSS, FIT_NONE
    x = np.linspace(0, 5000, 30)
    y = tools.Gaussian_FWHM(x, -2.5, 2100., 900., 0.3)
    fit = DurationTab.fit_curve(x, y + np.random.default_rng(1).normal(0, 0.01, len(x)), FIT_GAUSS)
    assert fit["ok"]
    np.testing.assert_allclose(fit["best fit"][:2], [-2.5, 2100.], rtol=0.02)
    assert abs(fit["best fit"][2]) == pytest.approx(900., rel=0.03)
    assert DurationTab.fit_curve(x, y, FIT_NONE) is None


def test_compare_between_groups(make_tab):
    from analysis_gui.modes.duration import DurationTab, Y_CHOICES, Y_RATIO, Y_DIFF, Y_NORM
    tab = make_tab(DurationTab)
    r = run_and_draw(tab, _scans(False), dict(GATES), [("first", "001"), ("second", "002")])
    titles = [p.title for p in tab.pages]
    assert "Compare between groups" in titles and "Groups" not in titles
    page = tab.pages[titles.index("Compare between groups")]
    combo = page.selectors["y"]
    assert [combo.itemText(i) for i in range(combo.count())] == Y_CHOICES
    page.refresh()
    ax = page.figure.axes[0]
    assert ax.get_ylabel() == "On/Off ratio"
    np.testing.assert_allclose(ax.lines[0].get_ydata(), r["groups"]["first"]["avg"])   # as before
    assert sum("tau" in t.get_text() for t in ax.get_legend().get_texts()) == 2
    page.selectors["y"].setCurrentText(Y_DIFF)
    assert page.last_error is None, page.last_error
    ax = page.figure.axes[0]
    exp = np.mean([r["scans"][l]["on"] - r["scans"][l]["off"] for l in ("001_0", "001_1")], axis=0)
    np.testing.assert_allclose(ax.lines[0].get_ydata(), exp)
    assert ax.get_ylabel() == "On-Off difference (V.ms)"
    assert not any("tau" in t.get_text() for t in ax.get_legend().get_texts())       # no fit
    page.selectors["fit"].setCurrentText("Exponential")
    assert sum("tau" in t.get_text() for t in page.figure.axes[0].get_legend().get_texts()) == 2
    page.selectors["y"].setCurrentText(Y_NORM)
    assert page.last_error is None, page.last_error
    assert page.figure.axes[0].get_ylabel().startswith("(On-Off) / Off gated TOF 15-30 ms")


def test_compare_between_groups_legend_order(make_tab):
    from analysis_gui.modes.duration import DurationTab, Y_DIFF
    tab = make_tab(DurationTab)
    scans = _scans(False)
    scans["003_0"] = onoff_scan(_on(3), np.full(20, 2.), X, noise=0.01, seed=7, extra=EXTRA)
    run_and_draw(tab, scans, dict(GATES), [("first", "001"), ("second", "002"), ("third", "003")])
    page = next(p for p in tab.pages if p.title == "Compare between groups")
    page.refresh()

    def groups_in_legend():
        texts = [t.get_text() for t in page.figure.axes[0].get_legend().get_texts()]
        return [t.split(" (")[0] for t in texts if "scan" in t]

    def colours():
        return {l.get_label().split(" (")[0]: l.get_color() for l in page.figure.axes[0].lines
                if "scan" in l.get_label()}

    assert groups_in_legend() == ["first", "second", "third"]
    before = colours()
    page.selectors["order"].setText("3, 1")
    page.selectors["order"].editingFinished.emit()
    assert page.last_error is None, page.last_error
    assert groups_in_legend() == ["third", "first", "second"]
    assert colours() == before                                    # colours stay with their group
    # each group's fit entry stays next to it
    texts = [t.get_text() for t in page.figure.axes[0].get_legend().get_texts()]
    assert texts[0].startswith("third") and "tau" in texts[1]
    page.selectors["order"].setText("sec")                         # by name, the start is enough
    page.selectors["order"].editingFinished.emit()
    assert groups_in_legend() == ["second", "first", "third"]
    page.selectors["y"].setCurrentText(Y_DIFF)                      # kept in the other y choices
    assert groups_in_legend() == ["second", "first", "third"]
    page.selectors["order"].setText("x")
    page.selectors["order"].editingFinished.emit()
    assert "no group matches x" in page.figure.axes[0].get_title()


def test_compare_between_groups_cursors(make_tab):
    from analysis_gui.modes.duration import DurationTab
    tab = make_tab(DurationTab)
    run_and_draw(tab, _scans(False), dict(GATES), [("first", "001"), ("second", "002")])
    page = next(p for p in tab.pages if p.title == "Compare between groups")
    names = list(page.selectors)
    assert names.index("x cursor") == names.index("order") + 1 and names.index("y cursor") == names.index("order") + 2
    page.refresh()

    assert not [l for l in page.figure.axes[0].lines if l.get_color() == "k"]    # no cursors yet
    page.selectors["x cursor"].setText("1000, 2500")
    page.selectors["x cursor"].editingFinished.emit()
    page.selectors["y cursor"].setText("0.5")
    page.selectors["y cursor"].editingFinished.emit()
    assert page.last_error is None, page.last_error
    ax = page.figure.axes[0]
    vert = [l for l in ax.lines if l.get_color() == "k" and list(l.get_xdata()) in ([1000, 1000], [2500, 2500])]
    horiz = [l for l in ax.lines if l.get_color() == "k" and list(l.get_ydata()) == [0.5, 0.5]]
    assert len(vert) == 2 and len(horiz) == 1
    assert all(l.get_linestyle() == "-" for l in vert + horiz)
    # not in the legend
    assert not any(t.get_text().startswith("_") or t.get_text() == "" for t in ax.get_legend().get_texts())
    assert len(ax.get_legend().get_texts()) == 4          # 2 groups + 2 fits
    page.selectors["y cursor"].setText("abc")
    page.selectors["y cursor"].editingFinished.emit()
    assert "y cursor: not numbers abc" in page.figure.axes[0].get_title()
