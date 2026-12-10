"""Shared processing functions of LatticeEDM_analysis_library (used by the
analysis GUI), on synthetic scans. Where the library already had a function
doing the same calculation, the new one must give the same numbers."""

import numpy as np
import pytest

pytestmark = pytest.mark.slow   # imports the library (pythonnet + SharedCode.dll)

EDM = pytest.importorskip("LatticeEDM_analysis_library")
import tools
from analysis_fakes import (FakeScan, four_shot_scan, onoff_scan, scan_settings, time_axis)

GATES = (22., 30., 60., 70.)


def spp_to_gettofs(tofs):
    """[detector, point, time, shot] -> GetTOFs layout [detector, point*shot, time]"""
    D, P, T, S = tofs.shape
    return np.transpose(tofs, (0, 1, 3, 2)).reshape(D, P*S, T)


# ------------------------------------------------------------- gated counts

def test_gated_onoff_matches_GatedAvgCountsOnOff():
    rng = np.random.default_rng(1)
    A = onoff_scan(rng.uniform(1, 2, 12), rng.uniform(2, 3, 12), np.arange(12), shots=3, noise=0.05)
    _, raw = scan_settings(12, 3)
    t = time_axis()
    on_ref, off_ref = EDM.GatedAvgCountsOnOff(FakeScan(raw), A["on"][0], A["off"][0], t, t, *GATES)
    G = EDM.GatedOnOff(A, *GATES)
    np.testing.assert_allclose(G["on"], on_ref, rtol=1e-10)
    np.testing.assert_allclose(G["off"], off_ref, rtol=1e-10)
    np.testing.assert_allclose(G["ratio"], on_ref/off_ref, rtol=1e-10)


def test_gated_onoff_sem_is_spread_of_shots():
    A = onoff_scan([1.]*4, [2.]*4, np.arange(4), shots=5, noise=0.02, seed=3)
    G = EDM.GatedOnOff(A, *GATES)
    Tconv = A["settings"]["Tconv"]
    shots = EDM.GatedShots(A["on"][0], A["time on"], *GATES, Tconv=Tconv)
    np.testing.assert_allclose(G["on err"], np.std(shots, axis=1)/np.sqrt(5))
    assert np.all(G["on err"] > 0)


def test_bkgsub_errors_are_spread_of_bkgsub_shots():
    rng = np.random.default_rng(4)
    A = onoff_scan(rng.uniform(1, 2, 6), rng.uniform(2, 3, 6), np.arange(6), shots=4, noise=0.05)
    _, raw = scan_settings(6, 4)
    t = time_axis()
    Scan = FakeScan(raw)
    on2, off2 = EDM.GatedAvgCountsOnOff(Scan, A["on"][0], A["off"][0], t, t, *GATES)
    on, off, on_err, off_err = EDM.GatedAvgCountsOnOff(Scan, A["on"][0], A["off"][0], t, t, *GATES,
                                                       return_err=True)
    np.testing.assert_allclose(on, on2)
    np.testing.assert_allclose(off, off2)
    shots = EDM.GatedShots(A["on"][0], t, *GATES, Tconv=A["settings"]["Tconv"])
    np.testing.assert_allclose(on_err, np.std(shots, axis=1)/np.sqrt(4))
    G = EDM.GatedOnOff(A, *GATES)
    np.testing.assert_allclose(on_err, G["on err"])
    np.testing.assert_allclose(off_err, G["off err"])
    mean, err = EDM.GatedAvgCountsBkgSub(Scan, A["on"][0], t, *GATES)
    np.testing.assert_allclose(mean, on2, rtol=1e-10)
    np.testing.assert_allclose(err, on_err)


def test_paired_ratio_error():
    rng = np.random.default_rng(5)
    off = rng.uniform(1, 2, (3, 50))
    # On exactly twice Off shot by shot: the ratio has no spread at all
    ratio, err = EDM.PairedRatioWithError(2*off, off, axis=1)
    np.testing.assert_allclose(ratio, 2.)
    np.testing.assert_allclose(err, 0., atol=1e-12)
    # first-order error with the covariance term
    on = 0.5*off + rng.normal(0, 0.1, off.shape)
    ratio, err = EDM.PairedRatioWithError(on, off, axis=1)
    n = off.shape[1]
    mOn, mOff = on.mean(axis=1), off.mean(axis=1)
    cov = np.mean((on - mOn[:, None])*(off - mOff[:, None]), axis=1)
    var = (np.var(on, axis=1)/mOn**2 + np.var(off, axis=1)/mOff**2 - 2*cov/(mOn*mOff))/n
    np.testing.assert_allclose(err, np.abs(ratio)*np.sqrt(var), rtol=1e-10)


def test_four_shot_onoff_matches_FourShotGated():
    # GatedAvgCountsOnOff4Shot is the 4-shot function to use from now on:
    # same means and errors as the GUI's FourShotGated, in ms.V
    rng = np.random.default_rng(6)
    A = four_shot_scan(rng.uniform(1, 2, 5), rng.uniform(2, 3, 5), np.linspace(-1, 0, 5),
                       shots=3, noise=0.05)
    _, raw = scan_settings(5, 3)
    t = time_axis()
    on, off, on_err, off_err = EDM.GatedAvgCountsOnOff4Shot(
        FakeScan(raw), A["on"][0] - A["on"][1], A["off"][0] - A["off"][1], t, t, 27, 37)
    G = EDM.FourShotGated(A, 27, 37)
    Tconv = A["settings"]["Tconv"]
    for mine, ref in [(on, G["on"]), (off, G["off"]), (on_err, G["on err"]), (off_err, G["off err"])]:
        np.testing.assert_allclose(mine, ref*Tconv, rtol=1e-10)


def test_gated_onoff_difference_is_paired():
    rng = np.random.default_rng(8)
    # 2-shot with background gate: mean = mean On - mean Off, SEM from the paired shots
    A = onoff_scan(rng.uniform(1, 2, 4), rng.uniform(2, 3, 4), np.arange(4), shots=5, noise=0.05)
    mean, sem, n = EDM.GatedOnOffDifference(A, *GATES)
    G = EDM.GatedOnOff(A, *GATES)
    assert n == 20
    assert mean == pytest.approx(np.mean(G["on"]) - np.mean(G["off"]), rel=1e-10)
    Tconv = A["settings"]["Tconv"]
    d = (EDM.GatedShots(A["on"][0], A["time on"], *GATES, Tconv=Tconv)
         - EDM.GatedShots(A["off"][0], A["time off"], *GATES, Tconv=Tconv)).ravel()
    assert sem == pytest.approx(np.std(d, ddof=1)/np.sqrt(20), rel=1e-10)
    # 4-shot: YAG Off subtracted, no background gate; same as the script's
    # GatedShots of (SlowOns - SlowOffs) and GatedAvgCountsOnOff4Shot's means
    A = four_shot_scan(rng.uniform(1, 2, 4), rng.uniform(2, 3, 4), np.arange(4), shots=3, noise=0.05)
    mean, sem, n = EDM.GatedOnOffDifference(A, 27, 37, FourShot=True)
    t = A["time on"]
    _, raw = scan_settings(4, 3)
    on, off, _, _ = EDM.GatedAvgCountsOnOff4Shot(FakeScan(raw), A["on"][0] - A["on"][1],
                                                 A["off"][0] - A["off"][1], t, t, 27, 37)
    assert n == 12
    assert mean == pytest.approx(np.mean(on) - np.mean(off), rel=1e-10)


def test_signal_with_background_subtraction_spp_error():
    rng = np.random.default_rng(7)
    t = time_axis()
    Data = rng.normal(0, 0.05, (len(t), 2, 6, 3)) + rng.normal(0, 1, (1, 2, 6, 3))  # shared baseline
    mean, err, _ = EDM.GetSignalwithBackgroundSubtractionSPP(Data, t, *GATES)
    sig = (t*1000 > GATES[0]) & (t*1000 < GATES[1])
    bkg = (t*1000 > GATES[2]) & (t*1000 < GATES[3])
    _, wsig = EDM.GateMask(t, *GATES[:2])
    _, wbkg = EDM.GateMask(t, *GATES[2:])
    shots = Data[sig].sum(axis=0) - Data[bkg].sum(axis=0)*wsig/wbkg
    np.testing.assert_allclose(mean, shots.mean(axis=1), rtol=1e-10)
    np.testing.assert_allclose(err, shots.std(axis=1)/np.sqrt(6))


# ------------------------------------------- variable gates (duration scans)

DURATIONS = np.array([0., 1000., 2000., 3000., 4000.])     # us, scanned v0Duration
DURATION_EXTRA = {"pg:v0Start": 10000, "out:parameter": "v0Duration",
                  "out:pluginName": "ScanMaster.Acquire.Plugins.PGOutputPlugin"}
BKG = (60., 70.)


def _duration_scan(noise=0.02, shots=4):
    off_amps = np.full(len(DURATIONS), 2.)
    on_amps = off_amps*(0.3 + 0.7*np.exp(-DURATIONS/1500))
    A = onoff_scan(on_amps, off_amps, DURATIONS, shots=shots, noise=noise, seed=7,
                   extra=DURATION_EXTRA)
    _, raw = scan_settings(len(DURATIONS), shots, DURATION_EXTRA)
    return A, FakeScan(raw), on_amps/off_amps


def test_variable_gate_windows():
    A, _, _ = _duration_scan()
    starts, ends = EDM.VariableGateWindows(A["settings"], DURATIONS, 1., 10.)
    np.testing.assert_allclose(starts, [11., 12., 13., 14., 15.])
    np.testing.assert_allclose(ends, starts + 10.)


def test_variable_gate_windows_need_v0_duration_scan():
    settings, _ = scan_settings(5, 1, dict(DURATION_EXTRA, **{"out:parameter": "v3Duration"}))
    with pytest.raises(ValueError, match="V0 duration"):
        EDM.VariableGateWindows(settings, DURATIONS, 1., 10.)
    settings, _ = scan_settings(5, 1, {"out:parameter": "v0Duration"})   # no pg:v0Start
    with pytest.raises(ValueError, match="v0Start"):
        EDM.VariableGateWindows(settings, DURATIONS, 1., 10.)


def test_per_point_gates_match_GatedAvgCountsOnOff_point_by_point():
    A, Scan, _ = _duration_scan()
    t = time_axis()
    starts, ends = EDM.VariableGateWindows(A["settings"], DURATIONS, 1., 10.)
    on, off, on_err, off_err, ratio, ratio_err = EDM.GatedOnOffPerPoint(
        Scan, A["on"][0], A["off"][0], t, t, starts, ends, *BKG)
    Tconv = A["settings"]["Tconv"]
    for p in range(len(DURATIONS)):
        sl = slice(p, p + 1)
        on_ref, off_ref, on_err_ref, off_err_ref = EDM.GatedAvgCountsOnOff(
            Scan, A["on"][0][sl], A["off"][0][sl], t, t, starts[p], ends[p], *BKG,
            return_err=True)
        np.testing.assert_allclose(on[p], on_ref[0], rtol=1e-10)
        np.testing.assert_allclose(off[p], off_ref[0], rtol=1e-10)
        np.testing.assert_allclose(on_err[p], on_err_ref[0], rtol=1e-10)
        np.testing.assert_allclose(off_err[p], off_err_ref[0], rtol=1e-10)
        shots_on = EDM.GatedShots(A["on"][0][sl], t, starts[p], ends[p], *BKG, Tconv=Tconv)[0]
        shots_off = EDM.GatedShots(A["off"][0][sl], t, starts[p], ends[p], *BKG, Tconv=Tconv)[0]
        r, r_err = EDM.PairedRatioWithError(shots_on, shots_off)
        np.testing.assert_allclose([ratio[p], ratio_err[p]], [r, r_err], rtol=1e-10)
    np.testing.assert_allclose(ratio, on/off, rtol=1e-10)


def test_per_point_constant_gate_is_GatedAvgCountsOnOff():
    A, Scan, _ = _duration_scan()
    t = time_axis()
    n = len(DURATIONS)
    on, off, *_ = EDM.GatedOnOffPerPoint(Scan, A["on"][0], A["off"][0], t, t,
                                         np.full(n, 22.), np.full(n, 30.), *BKG)
    on_ref, off_ref = EDM.GatedAvgCountsOnOff(Scan, A["on"][0], A["off"][0], t, t, 22., 30., *BKG)
    np.testing.assert_allclose(on, on_ref, rtol=1e-10)
    np.testing.assert_allclose(off, off_ref, rtol=1e-10)


def test_per_point_gates_checked():
    A, Scan, _ = _duration_scan()
    t = time_axis()
    n = len(DURATIONS)
    starts = np.linspace(20., 55., n)
    with pytest.raises(ValueError, match="overlaps the background"):
        EDM.GatedOnOffPerPoint(Scan, A["on"][0], A["off"][0], t, t, starts, starts + 10., *BKG)
    with pytest.raises(ValueError, match="past the end of the TOF"):
        EDM.GatedOnOffPerPoint(Scan, A["on"][0], A["off"][0], t, t, starts + 30., starts + 40.)
    with pytest.raises(ValueError, match="gates"):
        EDM.GatedOnOffPerPoint(Scan, A["on"][0], A["off"][0], t, t, starts[:-1], starts[:-1] + 5.)


def test_duration_run_single_variable_gates(monkeypatch):
    A, Scan, true_ratio = _duration_scan(noise=0.)
    t = time_axis()
    monkeypatch.setattr(EDM, "GetTOFsSPP", lambda S: (t, A["on"], t, A["off"]))
    monkeypatch.setattr(EDM, "GetScanParameterArray", lambda S: DURATIONS)

    # Without gate arguments: as before, the fixed gate
    _, _, x, R = EDM.DurationRunSingle(Scan, "test", 22., 30., *BKG, ToPrint=False, plotFit=False)
    on_ref, off_ref = EDM.GatedAvgCountsOnOff(Scan, A["on"][0], A["off"][0], t, t, 22., 30., *BKG)
    np.testing.assert_allclose(R, on_ref/off_ref, rtol=1e-10)
    np.testing.assert_allclose(x, DURATIONS)

    # Variable gates: SigStart/SigEnd ignored, the per-point gates used
    _, fit, _, Rv = EDM.DurationRunSingle(Scan, "test", 0., 1., *BKG, ToPrint=False, plotFit=False,
                                          GateDelay=1., GateDuration=10.)
    starts, ends = EDM.VariableGateWindows(A["settings"], DURATIONS, 1., 10.)
    *_, ratio, _ = EDM.GatedOnOffPerPoint(Scan, A["on"][0], A["off"][0], t, t, starts, ends, *BKG)
    np.testing.assert_allclose(Rv, ratio, rtol=1e-10)
    np.testing.assert_allclose(Rv, true_ratio, rtol=1e-8)   # same pulse shape On and Off
    np.testing.assert_allclose(fit["best fit"][1], 1500., rtol=1e-4)

    with pytest.raises(ValueError, match="both"):
        EDM.DurationRunSingle(Scan, "test", 22., 30., *BKG, ToPrint=False, plotFit=False,
                              GateDelay=1.)


def test_gate_outside_tof_raises():
    A = onoff_scan([1.], [1.], [0.])
    with pytest.raises(ValueError, match="No TOF samples"):
        EDM.GatedOnOff(A, 100., 110., 60., 70.)


def test_missing_detector_raises():
    A = onoff_scan([1.], [1.], [0.])
    with pytest.raises(ValueError, match="detector"):
        EDM.GatedOnOff(A, *GATES, detector=1)


def test_four_shot_gated_matches_GetGatedAvgCounts4Shot():
    rng = np.random.default_rng(2)
    A = four_shot_scan(rng.uniform(1, 2, 10), rng.uniform(2, 3, 10), np.linspace(-1, 0, 10),
                       shots=2, noise=0.05)
    _, raw = scan_settings(10, 2)
    t = time_axis()
    for shot in ["on", "off"]:
        tofs = spp_to_gettofs(A[shot])
        ref = EDM.GetGatedAvgCounts4Shot(FakeScan(raw), tofs[0] - tofs[1], t, 27, 37)
        # the legacy function gives V x samples; FourShotGated gives ms.V
        np.testing.assert_allclose(EDM.FourShotGated(A, 27, 37)[shot], ref*A["settings"]["Tconv"],
                                   rtol=1e-10)


def test_four_shot_gated_is_integral_in_ms_V():
    """Gate integral of a known pulse: amplitude x sqrt(2 pi) x width (ms), in ms.V"""
    A = four_shot_scan([1.5], [2.0], [0.], shots=1)
    g = EDM.FourShotGated(A, 5., 45.)     # pulse at 25 ms, 3 ms rms width, well inside the gate
    np.testing.assert_allclose(g["on"], 1.5*np.sqrt(2*np.pi)*3., rtol=1e-3)
    np.testing.assert_allclose(g["off"], 2.0*np.sqrt(2*np.pi)*3., rtol=1e-3)


# --------------------------------------------------------------- Duration

def test_fit_decay_and_scattering_rate():
    x = np.linspace(0, 6000, 40)
    y = tools.exp_decay(x, 0.7, 1200., 0.3)
    fit = EDM.FitDecay(x, y + 0.001*np.random.default_rng(0).standard_normal(40), [1., 2000., 0.])
    assert fit["ok"]
    assert fit["best fit"][1] == pytest.approx(1200., rel=0.02)
    rate, err = EDM.ScatteringRate(1000., 100., 0.9)
    assert rate == pytest.approx(-1/(1000*np.log(0.9)))
    assert err == pytest.approx(rate*0.1)   # relative error of tau


def test_fit_decay_failure_is_reported_not_raised():
    fit = EDM.FitDecay(np.arange(3.), np.array([np.nan, 1., 2.]), [1., 1., 0.])
    assert not fit["ok"]
    assert np.all(np.isnan(fit["best fit"]))


def test_average_decay_group_weighting():
    x = np.linspace(0, 5000, 20)
    curves = [tools.exp_decay(x, 0.6, 1000., 0.4) + d for d in (-0.01, 0.0, 0.01)]
    avg, sem, fit = EDM.AverageDecayGroup(curves, x, [0.5, 900., 0.5], Weighted=True)
    np.testing.assert_allclose(avg, curves[1])
    np.testing.assert_allclose(sem, np.std(curves, axis=0)/np.sqrt(3))
    assert fit["weighted"]
    assert fit["best fit"][1] == pytest.approx(1000., rel=1e-3)
    _, sem1, fit1 = EDM.AverageDecayGroup(curves[:1], x, [0.5, 900., 0.5])
    assert np.all(sem1 == 0) and not fit1["weighted"]


# ---------------------------------------------------------- setpoint scans

def _setpoint_scan(wm, extra=None):
    sp = np.linspace(-1, 1, len(wm))
    return onoff_scan([1.]*len(wm), [2.]*len(wm), sp, wm=wm, extra=extra)


def test_axis_auto_wm_lock_and_setpoint():
    sp = np.linspace(-1, 1, 11)
    # WM follows a WM lock scan in GHz: 1000 MHz per GHz -> WM
    A = _setpoint_scan(288.7 + sp*1e-3)
    assert EDM.SetpointScanAxis(A, 288)["mode"] == "WM"
    # WM on the TCL-scanned laser, -235 MHz/V < 800 -> not WM; no offset -> setpoint, fitted cal
    A = _setpoint_scan(288.7 - 235e-6*sp)
    ax = EDM.SetpointScanAxis(A, 288, TCLcal=-100., TCLcalerr=1.)
    assert ax["mode"] == "setpoint"
    assert ax["TCLconv"] == pytest.approx(-235., rel=1e-6)
    assert EDM.SetpointScanAxis(A, 288, TCLcal=-100., ManualTCL=True)["TCLconv"] == -100.
    # with a saved WM lock offset -> WM lock
    A = _setpoint_scan(288.7 - 235e-6*sp, extra={"out:offset": 288.73})
    ax = EDM.SetpointScanAxis(A, 288)
    assert ax["mode"] == "WM lock" and ax["offset"] == 288.73
    # WM on another laser -> manual calibration
    A = _setpoint_scan(np.full(11, 270.26))
    ax = EDM.SetpointScanAxis(A, 288, TCLcal=-235.1, TCLcalerr=0.83)
    assert ax["mode"] == "setpoint" and ax["TCLconv"] == -235.1 and "not 288" in ax["note"]
    with pytest.raises(ValueError):
        EDM.SetpointScanAxis(A, 288, Mode="WM lock")


def test_setpoint_curves_sorted_and_frequencies():
    sp = np.linspace(1, -1, 5)   # a down pass
    A = onoff_scan([1, 2, 3, 4, 5], [2.]*5, sp)
    ax = {"mode": "setpoint", "TCLconv": -200., "offset": None}
    C = EDM.SetpointScanCurves(A, ax, *GATES)
    np.testing.assert_allclose(C["X"], sp[::-1])
    assert np.all(np.diff(C["on"]) < 0)   # largest pulse was taken first, at the top setpoint
    f = EDM.SetpointToFreqTHz(C["X"], ax, SET=0., SETfreq=288.)
    np.testing.assert_allclose(f, 288. + C["X"]*-200e-6)
    lock = {"mode": "WM lock", "offset": 288.5, "TCLconv": None}
    np.testing.assert_allclose(EDM.SetpointToFreqTHz([2.], lock), [288.502])
    assert EDM.SetpointToFreqTHz([0.], ax) is None
    v = EDM.FreqToVelocity(542.8 - 1e-6, 542.8, 552e-9)
    assert v == pytest.approx(0.552)



def test_setpoint_curves_ignore_off():
    sp = np.linspace(-1, 1, 5)
    A = onoff_scan([1, 2, 3, 4, 5], [2.]*5, sp)
    ax = {"mode": "setpoint", "TCLconv": -200., "offset": None}
    full = EDM.SetpointScanCurves(A, ax, *GATES)
    C = EDM.SetpointScanCurves(A, ax, *GATES, IgnoreOff=True)
    np.testing.assert_allclose(C["on"], full["on"])
    np.testing.assert_allclose(C["ratio"], C["on"])
    assert np.all(np.isnan(C["off"]))
    # a scan with no Off shots at all
    A["off"], A["time off"] = None, None
    with pytest.raises(ValueError, match="no Off shots"):
        EDM.SetpointScanCurves(A, ax, *GATES)
    np.testing.assert_allclose(EDM.SetpointScanCurves(A, ax, *GATES, IgnoreOff=True)["ratio"], full["on"])

def test_bin_xy():
    X = np.array([0., 0., 1., 1., 2.])
    Y = np.array([1., 3., 2., 4., 5.])
    bx, by, berr, bn = EDM.BinXY(X, Y, 1.)
    np.testing.assert_allclose(bx, [0., 1., 2.])
    np.testing.assert_allclose(by, [2., 3., 5.])
    np.testing.assert_array_equal(bn, [2, 2, 1])
    np.testing.assert_allclose(berr[:2], [1., 1.])   # std(ddof=1)/sqrt(2)
    assert berr[2] == pytest.approx(1.)              # single point: mean SEM of the others


def test_gaussian_peak_fit_finds_dip():
    x = np.linspace(-100, 100, 81)
    y = tools.Gaussian(x, 12., 15., -0.3, 1.)
    fit = EDM.GaussianPeakFit(x, y)
    assert fit["ok"]
    assert fit["best fit"][0] == pytest.approx(12., abs=1e-3)
    assert fit["FWHM"] == pytest.approx(15*2*np.sqrt(2*np.log(2)), rel=1e-4)


# ------------------------------------------------------------ 4-shot slowing

def test_fit_slowing_on_off_recovers_shift():
    x = np.linspace(-10, 70, 30)
    off = tools.Gaussian_FWHM(x, 300., 40., 22., 50.)
    on = tools.Gaussian_FWHM(x, 250., 30., 28., 50.)
    res = EDM.FitSlowingOnOff(x, on, off, InVolts=False)
    assert res["peak shift"][0] == pytest.approx(-10., abs=1e-3)
    assert res["fit OFF"]["best fit"][0] == pytest.approx(1., rel=1e-4)   # normalised to Off
    assert res["shift unit"] == "m/s"


def test_fit_slowing_volts_converted_with_calibration():
    x = np.linspace(-1.7, -0.7, 30)
    off = tools.Gaussian_FWHM(x, 300., -1.2, 0.2, 50.)
    on = tools.Gaussian_FWHM(x, 300., -1.1, 0.2, 50.)
    res = EDM.FitSlowingOnOff(x, on, off, InVolts=True, CalTCLconv=-133.9, CalTCLconverr=6.5,
                              angle=45., wavelength=552.)
    fac = -1/np.cos(np.pi/4)*552e-3
    assert res["shift unit"] == "m/s"
    assert res["peak shift"][0] == pytest.approx(0.1*-133.9*fac, rel=1e-4)


def test_slowing_axis_choices():
    A = four_shot_scan([1.]*5, [1.]*5, np.linspace(-1.7, -0.7, 5))
    ax = EDM.SlowingXAxis(A, True, 542, 542.809124, 45.)
    assert ax["in volts"] and not ax["from setpoint"]
    ax = EDM.SlowingXAxis(A, True, 542, 542.809124, 45., CalTCLconv=-133.9, CalRestSP=-1.7, wavelength=552.)
    assert not ax["in volts"] and ax["from setpoint"]
    assert ax["x"][0] == pytest.approx(0.)
    A["wm THz"] = np.full(5, 542.809124 - 50e-6)
    ax = EDM.SlowingXAxis(A, False, 542, 542.809124, 45.)
    assert ax["source"] == "WM"
    assert ax["x"][0] == pytest.approx(tools.VelocityfromFshift(-50., 542.809124, 45.))


def test_average_slowing_scans_sorts_passes():
    sp = np.linspace(0, 1, 4)
    up = {"On": np.arange(4.), "Off": np.ones(4), "x": sp*10, "setpoint": sp, "x unit": "m/s"}
    down = {k: (v[::-1] if isinstance(v, np.ndarray) else v) for k, v in up.items()}
    avg = EDM.AverageSlowingScans([up, down])
    np.testing.assert_allclose(avg["On"], np.arange(4.))
    np.testing.assert_allclose(avg["On err"], 0.)
    assert EDM.AverageSlowingScans([up])["On err"] is None
    other = dict(up, setpoint=sp + 1)
    with pytest.raises(ValueError, match="same setpoints"):
        EDM.AverageSlowingScans([up, other])


def test_fit_shift_vs_time():
    fit = EDM.FitShiftVsTime([4., 8., 12.], [-4., -8., -12.], [0.5, 0.5, 0.5], FixOrigin=True)
    assert fit["best fit"][0] == pytest.approx(-1.) and fit["best fit"][1] == 0.
    assert EDM.FitShiftVsTime([0.], [0.], [1.], FixOrigin=True) is None
    fit = EDM.FitShiftVsTime([4., 8.], [-3., -7.], [0.5, 0.5], FixOrigin=False)
    assert fit["best fit"][1] == pytest.approx(1.)


# ------------------------------------------------------------- TOF collector

def test_tof_traces_order_and_background():
    A = onoff_scan([1., 2.], [1., 1.], [0, 1], shots=3)
    A["on"][0, 1, :, 2] += 7.   # last shot taken
    traces = EDM.TOFTraces(A, "on", BkgStart=60., BkgEnd=70.)
    assert traces.shape == (6, A["on"].shape[2])
    bkg = (A["time on"]*1000 > 60) & (A["time on"]*1000 < 70)
    np.testing.assert_allclose(np.mean(traces[:, bkg], axis=1), 0., atol=1e-12)
    assert np.max(traces[5]) == pytest.approx(2., rel=1e-6)   # constant offset removed
    four = EDM.TOFTraces(four_shot_scan([1.], [1.], [0]), "on", FourShot=True)
    assert np.min(four) == pytest.approx(0., abs=1e-9)


def test_chunk_means():
    traces = np.arange(10.)[:, None]*np.ones((10, 3))
    chunks = EDM.ChunkMeans(traces, 4)
    assert [(a, b) for a, b, _, _ in chunks] == [(0, 4), (4, 8), (8, 10)]
    np.testing.assert_allclose(chunks[0][2], 1.5)
