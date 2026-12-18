"""Deconvolution analysis: spectra taken with the probe perpendicular to the
molecular beam and at an angle to it, read back from CSV files exported by the
other tabs (e.g. Slowing (4-shot) > Group gated TOFs, with its relativeFreq
(MHz) column) or straight from 4-shot ScanMaster scans (.zip, processed as
that export), plotted against the relative probe frequency and overlaid.

Unlike the other tabs there is no Run button: each of the two data panels
loads its files and the pages update at once (and again when a ScanMaster
setting changes)."""

import csv
import math
import os
import re
import textwrap
import traceback

import numpy as np
from qtpy import QtCore, QtWidgets

import LatticeEDM_analysis_library as EDM
from analysis_gui import data
from analysis_gui.modes.base import color
from analysis_gui.widgets import DataSelector, PlotPage, ResultsTable, SettingsForm, show_message

XLABEL = "Relative frequency (MHz)"
# the Deconvolution page's signal choices
DECONV_SIGNALS = ["signal (ms.V)", "normalised"]


def with_unit(name):
    """y-axis label of a signal: gated TOF is in ms.V"""
    return "gated TOF (ms.V)" if name == "gated TOF" else name
# velocity axis of the deconvolved result: v (m/s) = f (MHz) x wavelength (um) / cos(angle)
WAVELENGTH_UM = 0.552
PROBE_ANGLE_DEG = 45.
MARK_VELOCITY = -7.           # m/s, marked with a vertical line on the deconvolved graph


def mhz_to_ms(f):
    return np.asarray(f, float)*WAVELENGTH_UM/np.cos(np.radians(PROBE_ANGLE_DEG))


def ms_to_mhz(v):
    return np.asarray(v, float)*np.cos(np.radians(PROBE_ANGLE_DEG))/WAVELENGTH_UM
ROLES = [("perp", "Perp probe spectrum", "perpProbe"),
         ("angled", "Angled probe spectrum", "angledProbe")]
# columns that are never a signal
NOT_SIGNAL = re.compile(r"^(x\b|x \(|relativeFreq|setpoint|slowing time|points|SEM$|type$|file IDs$|scans$)|"
                        r" err$", re.IGNORECASE)


# ------------------------------------------------------------------ reading

def _number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return math.nan


def read_table(path):
    """Header and rows (lists of strings) of a CSV (, or tab separated) file"""
    with open(path, newline="", encoding="utf-8-sig") as f:
        text = f.read()
    sep = "\t" if text.count("\t") > text.count(",") else ","
    lines = [r for r in csv.reader(text.splitlines(), delimiter=sep) if any(c.strip() for c in r)]
    if not lines:
        raise ValueError("empty file")
    return [h.strip() for h in lines[0]], lines[1:]


def x_column(header):
    for name in header:
        if name == "relativeFreq (MHz)":
            return name
    for name in header:
        if name.startswith("relativeFreq"):
            return name
    for name in header:
        if name == "x (MHz)":
            return name
    return None


def signal_columns(header, cols):
    """{signal name: {curve: (value column, error column or None)}}: On/Off
    pairs such as "On gated TOF"/"Off gated TOF" (curves "On" and "Off"), or
    else every other numeric column as a single curve ("")"""
    signals = {}
    for name in header:
        m = re.match(r"^(On|Off) (.+)$", name)
        if m and not name.endswith(" err"):
            err = name + " err" if name + " err" in header else None
            signals.setdefault(m.group(2), {})[m.group(1)] = (name, err)
    if signals:
        return {k: {c: v[c] for c in ("On", "Off") if c in v} for k, v in signals.items()}
    for name in header:
        if NOT_SIGNAL.search(name) or not np.any(np.isfinite(cols[name])):
            continue
        err = name + " err" if name + " err" in header else ("SEM" if "SEM" in header else None)
        signals[name] = {"": (name, err)}
    return signals


def parse_spectra(path):
    """The spectra in an exported CSV: one per group (type and file IDs
    columns, as the Group gated TOFs table) or one for the whole file.
    Each is {"name", "file", "group", "x", "signals": {signal: {curve: (y, err)}}},
    sorted by x."""
    header, rows = read_table(path)
    xcol = x_column(header)
    if xcol is None:
        raise ValueError("no relative frequency column (relativeFreq (MHz)); columns are: " + ", ".join(header))
    raw = {h: [r[i] if i < len(r) else "" for r in rows] for i, h in enumerate(header)}
    cols = {h: np.array([_number(v) for v in raw[h]]) for h in header}
    signals = signal_columns(header, cols)
    if not signals:
        raise ValueError("no signal columns besides %s" % xcol)
    group_keys = [k for k in ("type", "file IDs") if k in header]
    keys = [" ".join(raw[k][i] for k in group_keys).strip() for i in range(len(rows))]
    fname = os.path.splitext(os.path.basename(path))[0]
    spectra = []
    for g in dict.fromkeys(keys):
        idx = np.array([i for i, k in enumerate(keys) if k == g and np.isfinite(cols[xcol][i])], dtype=int)
        if len(idx) == 0:
            continue
        idx = idx[np.argsort(cols[xcol][idx], kind="stable")]
        sig = {}
        for sname, curves in signals.items():
            sig[sname] = {c: (cols[v][idx], None if e is None else cols[e][idx]) for c, (v, e) in curves.items()}
        spectra.append({"name": fname + (": " + g if g and len(set(keys)) > 1 else ""),
                        "file": path, "group": g, "x": cols[xcol][idx], "xcol": xcol, "signals": sig})
    if not spectra:
        raise ValueError("no rows with a relative frequency")
    return spectra


# ScanMaster scans (.zip) are turned into the same spectra as the Slowing
# (4-shot) tab's Group gated TOFs export; these settings are that tab's
ZIP_SETTINGS = [
    ("--", "ScanMaster scans (.zip), processed as Slowing (4-shot)"),
    ("SigStart", "Signal start (ms)", "float", 27,
     "Gate of the gated TOFs; each shot's background is its YAG Off shot, as Slowing (4-shot)"),
    ("SigEnd", "Signal end (ms)", "float", 37),
    ("UseSetpoint", "Use TCL setpoints (ignore WM)", "bool", True),
    ("fTHz", "WM channel of the probe (THz)", "int", 542),
    ("Resonance", "Rest frame probe frequency (THz)", "float", 542.809124,
     "Zero of the relative frequency when it comes from the WM reading"),
    ("CalTCLconv", "TCL calibration (MHz/V)", "float", -133.9,
     "Relative frequency from the setpoints: (setpoint - zero setpoint) x this"),
    ("perpRestSP", "Perp zero setpoint (V)", "float", 0.,
     "Setpoint of 0 MHz for the perpendicular probe. With 'Centre kernel at 0 MHz' (the default) "
     "it doesn't change the result"),
    ("angledRestSP", "Angled zero-velocity setpoint (V)", "float", -1.7,
     "Setpoint of 0 MHz (zero velocity) for the angled probe, as Slowing (4-shot)"),
]


def spectra_from_scans(scans, s, rest_sp, groups_text=""):
    """Spectra (as parse_spectra) from 4-shot ScanMaster scans {label: arrays}
    (data.LoadWorker), as Slowing (4-shot) > Group gated TOFs: gated TOFs
    (YAG On - YAG Off) in the gate s["SigStart"]-s["SigEnd"], the passes of
    each file (or of each group of groups_text, e.g. "004+005, 012") averaged
    with their standard errors, normalised to the Off fit's amplitude, against
    the relative probe frequency (MHz) from the setpoints (zero at rest_sp) or
    the WM. A group of one scan gets the standard errors over its shots.
    Returns (spectra, problems)."""
    from analysis_gui.modes.slowing import SlowingTab, parse_subgroups
    # the relative frequency doesn't depend on the angle or wavelength: they
    # only go into the velocity axis and back out
    st = dict(s, CalRestSP=rest_sp, angle=45., wavelength=552.)
    problems = []
    per = {}
    for label, arrays in scans.items():
        if arrays["off"] is None or arrays["on"].shape[0] < 2:
            problems.append("%s isn't a 4-shot scan (%s) - left out" % (
                label, (arrays["settings"]["pattern plugin"] or "").split(".")[-1]))
            continue
        gated = EDM.FourShotGated(arrays, s["SigStart"], s["SigEnd"])
        axis = EDM.SlowingXAxis(arrays, s["UseSetpoint"], s["fTHz"], s["Resonance"], st["angle"],
                                s["CalTCLconv"], rest_sp, st["wavelength"])
        per[label] = {"On": gated["on"], "Off": gated["off"], "On err": gated["on err"],
                      "Off err": gated["off err"], "x": axis["x"], "x unit": "m/s",
                      "setpoint": arrays["scan params"], "axis": axis, "file": arrays.get("file", "")}
    ids = list(dict.fromkeys(data.label_id(l) for l in per))
    groups = parse_subgroups(groups_text) or [[i] for i in ids]
    spectra = []
    for gids in groups:
        members = [l for l in per if data.label_id(l) in gids]
        gname = "+".join(gids)
        if not members:
            problems.append("%s: no 4-shot scans loaded" % gname)
            continue
        if len(members) == 1:
            m = per[members[0]]
            order = np.argsort(m["setpoint"])
            avg = {k: np.asarray(m[k])[order] for k in ("On", "Off", "On err", "Off err", "x", "setpoint")}
        else:
            try:
                avg = EDM.AverageSlowingScans([per[m] for m in members])
            except ValueError as e:
                problems.append("%s not averaged: %s" % (gname, e))
                continue
        axis = per[members[0]]["axis"]
        signals = {"gated TOF": {"On": (avg["On"], avg["On err"]), "Off": (avg["Off"], avg["Off err"])}}
        weighted = len(members) > 2       # as Slowing (4-shot): only averages of more than 2 scans
        try:
            res = EDM.FitSlowingOnOff(avg["x"], avg["On"], avg["Off"], False, axis["from setpoint"],
                                      OnErr=avg["On err"], OffErr=avg["Off err"], Weighted=weighted,
                                      CalTCLconv=s["CalTCLconv"], CalTCLconverr=0., angle=st["angle"],
                                      wavelength=st["wavelength"])
        except Exception as e:      # fit trouble only loses the normalised signal
            print("%s: fit failed - %s" % (gname, e))
            res = None
        if res is None:
            print("%s: Gaussian fits failed - no normalised signal" % gname)
        else:
            signals["normalised"] = {"On": (res["norm On"], res["norm On err"]),
                                     "Off": (res["norm Off"], res["norm Off err"])}
        x = SlowingTab.mhz_per_ms(axis, st)*np.asarray(avg["x"], float)
        order = np.argsort(x, kind="stable")
        signals = {name: {c: (np.asarray(y, float)[order], None if e is None else np.asarray(e, float)[order])
                          for c, (y, e) in curves.items()} for name, curves in signals.items()}
        files = list(dict.fromkeys(per[m]["file"] for m in members))
        name = (os.path.splitext(os.path.basename(files[0]))[0] if len(gids) == 1 and len(files) == 1
                and files[0] else gname)
        spectra.append({"name": name, "file": files[0], "group": gname, "x": x[order],
                        "xcol": "relativeFreq (MHz) from " + axis["source"], "signals": signals,
                        "scans": members})
    return spectra, problems


# ------------------------------------------------------------------ deconvolution

def perp_baseline(y, percent=20.):
    """Flat baseline of the perpendicular probe spectrum: the mean of its
    lowest `percent` % of values (at least one point)."""
    y = np.asarray(y, float)
    y = np.sort(y[np.isfinite(y)])
    n = max(1, int(round(len(y)*percent/100.)))
    return float(np.mean(y[:n]))


def make_kernel(x, y, dx, recentre=False, floor=0.01, baseline_percent=20.):
    """Kernel for the deconvolution from the perpendicular probe spectrum:
    a flat baseline, the mean of its lowest `baseline_percent` % of values,
    is subtracted, the peak is kept
    out to where it first falls below `floor` of its height on each side
    (wings and negative noise set to 0), and it is resampled onto a grid of
    spacing dx symmetric about 0 MHz and normalised to unit sum. Kept at its
    measured frequency, or with its centroid moved to 0 if recentre.
    Returns a dict: "x", "k" (the kernel), "baseline" (the level), "baseline used"
    (mask of the points averaged), "subtracted" (perp minus baseline),
    "support" (x from, x to), "centroid"."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    base = perp_baseline(y, baseline_percent)
    n_used = max(1, int(round(len(y)*baseline_percent/100.)))
    used = np.zeros(len(y), bool)
    used[np.argsort(y, kind="stable")[:n_used]] = True
    sub = y - base
    ip = int(np.argmax(sub))
    if sub[ip] <= 0:
        raise ValueError("the perpendicular spectrum has no peak above its baseline")
    lo = ip
    while lo > 0 and sub[lo - 1] > floor*sub[ip]:
        lo -= 1
    hi = ip
    while hi < len(sub) - 1 and sub[hi + 1] > floor*sub[ip]:
        hi += 1
    ks = np.where((np.arange(len(sub)) >= lo) & (np.arange(len(sub)) <= hi), np.clip(sub, 0, None), 0.)
    centroid = np.sum(ks*x)/np.sum(ks)
    shift = centroid if recentre else 0.
    half = max(abs(x[lo] - shift), abs(x[hi] - shift))
    n = int(np.ceil(half/dx)) + 1
    xk = np.arange(-n, n + 1)*dx
    k = np.interp(xk + shift, x[lo:hi + 1], ks[lo:hi + 1], left=0., right=0.)
    if np.sum(k) <= 0:
        raise ValueError("the kernel is narrower than the angled spectrum's point spacing")
    return {"x": xk, "k": k/np.sum(k), "baseline": base, "baseline used": used, "subtracted": sub,
            "data x": x, "support": (x[lo], x[hi]), "centroid": centroid, "shift": shift,
            "points across": int(np.sum(k > 0))}


RL_MAX_ITERATIONS = 20000     # cap for the automatic (chi-squared) stopping
RL_STALL = 1e-3               # ... which also stops when chi2 improves by less than this fraction over
RL_STALL_WINDOW = 10          # this many iterations (the data can't be fitted to their errors)


def chi2_per_point(model, d, err):
    """Mean squared normalised residual, over the points with an error"""
    ok = np.isfinite(err) & (err > 0)
    if not np.any(ok):
        return math.nan
    return float(np.mean(((model[ok] - d[ok])/err[ok])**2))


def forward_matrix(k, n):
    """Matrix A with A @ u = np.convolve(u, k, "valid") for u of n + len(k) - 1 points"""
    m = len(k)
    A = np.zeros((n, n + m - 1))
    for i in range(n):
        A[i, i:i + m] = k[::-1]
    return A


def richardson_lucy(d, k, iterations, err=None):
    """Richardson-Lucy deconvolution of data d (uniform grid) by kernel k (odd
    length, centred, unit sum). The estimate lives on the data grid extended by
    half the kernel on each side, so the edges of the data need no padding;
    only the data points are compared with the model.
    iterations: a number, or None to stop automatically at the first iteration
    where the model matches the data to within their errors err (chi-squared
    per point <= 1), or, if it never gets there, once chi-squared stops
    improving (by less than RL_STALL over RL_STALL_WINDOW iterations), at most
    RL_MAX_ITERATIONS.
    Returns the estimate (on the extended grid, len(d) + len(k) - 1 points
    starting half the kernel before the data), the model (estimate convolved
    with the kernel, on the data grid), the iterations run, chi-squared per
    point (NaN without errors) and whether automatic stopping stalled above 1."""
    d = np.asarray(d, float)
    err = None if err is None else np.asarray(err, float)
    auto = iterations is None
    if auto and (err is None or not np.any(np.isfinite(err) & (err > 0))):
        raise ValueError("automatic stopping needs the errors of the angled spectrum")
    norm = np.convolve(np.ones(len(d)), k[::-1], "full")      # adjoint of the forward model on ones
    u = np.full(len(d) + len(k) - 1, max(np.mean(d), 1e-30))
    tiny = 1e-300
    n_max = RL_MAX_ITERATIONS if auto else int(iterations)
    n = 0
    model = np.convolve(u, k, "valid")
    history = []
    stalled = False
    while n < n_max:
        if auto:
            chi2 = chi2_per_point(model, d, err)
            if chi2 <= 1:
                break
            history.append(chi2)
            if len(history) > RL_STALL_WINDOW and \
                    history[-RL_STALL_WINDOW - 1] - chi2 < RL_STALL*history[-RL_STALL_WINDOW - 1]:
                stalled = True
                break
        ratio = np.where(model > tiny, d/np.maximum(model, tiny), 0.)
        u = u*np.convolve(ratio, k[::-1], "full")/np.maximum(norm, tiny)
        model = np.convolve(u, k, "valid")
        n += 1
    chi2 = chi2_per_point(model, d, err) if err is not None else math.nan
    return u, model, n, chi2, stalled or (auto and n >= n_max)


def tikhonov(d, k, err, log_lambda):
    """Non-negative least-squares deconvolution with a smoothness penalty:
    minimises sum((A u - d)/err)^2 + lambda sum((second difference of u)/e)^2
    over u >= 0, where A convolves with the kernel and e is the median error
    (so lambda is dimensionless). Same extended grid as richardson_lucy.
    log_lambda: log10(lambda), or None to choose it so that chi-squared per
    point is 1 (the largest smoothing the data allow).
    Returns the estimate, the model, log10(lambda) and chi-squared per point."""
    from scipy.optimize import nnls
    d = np.asarray(d, float)
    err = np.asarray(err, float) if err is not None else np.full(len(d), np.nan)
    ok = np.isfinite(err) & (err > 0)
    if log_lambda is None and not np.any(ok):
        raise ValueError("automatic smoothing needs the errors of the angled spectrum")
    e = np.where(ok, err, np.median(err[ok]) if np.any(ok) else 1.)
    A = forward_matrix(k, len(d))
    n = A.shape[1]
    D2 = (np.eye(n, k=0)[:-2] - 2*np.eye(n, k=1)[:-2] + np.eye(n, k=2)[:-2])/np.median(e)
    Aw, dw = A/e[:, None], d/e

    def solve(ll):
        u, _ = nnls(np.vstack([Aw, np.sqrt(10.**ll)*D2]), np.concatenate([dw, np.zeros(n - 2)]),
                    maxiter=50*n)
        return u, A @ u

    if log_lambda is None:
        lo, hi = -8., 8.            # chi2 grows with lambda: bisect for chi2/point = 1
        if chi2_per_point(solve(lo)[1], d, err) > 1:
            log_lambda = lo
        elif chi2_per_point(solve(hi)[1], d, err) <= 1:
            log_lambda = hi
        else:
            for _ in range(30):
                mid = (lo + hi)/2
                if chi2_per_point(solve(mid)[1], d, err) <= 1:
                    lo = mid
                else:
                    hi = mid
            log_lambda = lo
    u, model = solve(log_lambda)
    return u, model, log_lambda, chi2_per_point(model, d, err)


def deconvolve(x, y, kernel, iterations=50, err=None, method="Richardson-Lucy", log_lambda=0.,
               background_percent=0.):
    """Deconvolution of the angled spectrum (x, y, errors err) by kernel
    (make_kernel), with Richardson-Lucy (iterations, None = automatic) or
    Tikhonov (log_lambda, None = automatic). If background_percent > 0, a flat
    background, the mean of the lowest background_percent % of the angled
    values (as the kernel's baseline), is subtracted first. The data are only resampled onto
    a uniform grid (the kernel's spacing) if their x spacing isn't; negative
    values, which Richardson-Lucy can't take, are set to 0 and counted.
    Returns a dict: "x", "data" (as deconvolved), "err", "model" (on x),
    "estimate x", "estimate" (over the data's x range, less the kernel's
    offset from 0), "determined" (mask: the whole kernel falls on the data, so
    the estimate there is fully set by the measurement), "negative",
    "resampled", "iterations", "log lambda", "chi2", "stalled" (automatic
    Richardson-Lucy stopped because chi2 stopped improving above 1),
    "background" (the level subtracted, None if none)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    err = np.full(len(x), np.nan) if err is None else np.asarray(err, float)
    ok = np.isfinite(x) & np.isfinite(y)
    x, y, err = x[ok], y[ok], err[ok]
    background = None
    if background_percent:
        background = perp_baseline(y, background_percent)
        y = y - background
    dx = kernel["x"][1] - kernel["x"][0]
    steps = np.diff(x)
    resampled = not np.allclose(steps, dx, rtol=1e-3, atol=0)
    if resampled:
        grid = x[0] + dx*np.arange(int(np.floor((x[-1] - x[0])/dx + 1e-9)) + 1)
        y = np.interp(grid, x, y)
        err = np.interp(grid, x, err)
        x = grid
    has_err = np.any(np.isfinite(err) & (err > 0))
    negative = 0
    its, ll, stalled = None, None, False
    if method == "Richardson-Lucy":
        negative = int(np.sum(y < 0))
        d = np.clip(y, 0, None)
        est, model, its, chi2, stalled = richardson_lucy(d, kernel["k"], iterations, err if has_err else None)
    else:
        d = y
        est, model, ll, chi2 = tikhonov(d, kernel["k"], err if has_err else None, log_lambda)
    c = (len(kernel["k"]) - 1)//2
    ex = x[0] - c*dx + dx*np.arange(len(est))
    # only where the whole kernel falls on data is the estimate fully set by
    # the data; further out it soaks up the edges (e.g. the background)
    nz = kernel["x"][kernel["k"] > 0]
    full = (ex + nz.min() >= x[0] - 1e-9*dx) & (ex + nz.max() <= x[-1] + 1e-9*dx)
    # shown over the same x range as the angled data (on the shift axis when
    # the kernel is at the perp line's measured frequency: that range minus
    # the line's position)
    off = kernel["centroid"] - kernel["shift"]
    shown = (ex >= x[0] - off - 1e-6*dx) & (ex <= x[-1] - off + 1e-6*dx)
    return {"x": x, "data": d, "err": err, "estimate x": ex[shown], "estimate": est[shown],
            "determined": full[shown], "model": model, "negative": negative, "resampled": resampled,
            "iterations": its, "log lambda": ll, "chi2": chi2, "stalled": stalled, "background": background}


def bootstrap(x, y, err, px, py, perr, dx, kernel_options, runs, method, iterations, log_lambda,
              estimate_x, seed=0, background_percent=0.):
    """16th and 84th percentiles of the deconvolved estimate at estimate_x over
    `runs` deconvolutions of the angled data (x, y) jittered by its errors err
    and of the kernel rebuilt from the perpendicular spectrum (px, py) jittered
    by perr (each None or NaN = not jittered). The iteration count or lambda is
    held at the nominal result's; the angled background (background_percent)
    is estimated again from each jittered copy, so its scatter is in the band."""
    rng = np.random.default_rng(seed)
    y, py = np.asarray(y, float), np.asarray(py, float)
    jit = lambda e, n: np.nan_to_num(np.asarray(e, float)) if e is not None else np.zeros(n)
    e, pe = jit(err, len(y)), jit(perr, len(py))
    out = []
    for _ in range(int(runs)):
        k = make_kernel(px, py + rng.normal(0, 1, len(py))*pe, dx, **kernel_options)
        r = deconvolve(x, y + rng.normal(0, 1, len(y))*e, k, iterations, err, method, log_lambda,
                       background_percent)
        out.append(np.interp(estimate_x, r["estimate x"], r["estimate"], left=np.nan, right=np.nan))
    out = np.array(out)
    return np.nanpercentile(out, 16, axis=0), np.nanpercentile(out, 84, axis=0)


def spacing(x):
    """Typical point spacing (MHz) of a spectrum"""
    steps = np.diff(np.sort(np.asarray(x, float)))
    steps = steps[steps > 0]
    return float(np.median(steps))


def peak_stats(x, y):
    """Centroid and FWHM (half-maximum crossings, interpolated) of a curve"""
    y = np.asarray(y, float)
    if not np.any(y > 0):
        return math.nan, math.nan
    c = np.sum(x*y)/np.sum(y)
    i = int(np.argmax(y))
    half = y[i]/2
    lo = i
    while lo > 0 and y[lo] > half:
        lo -= 1
    hi = i
    while hi < len(y) - 1 and y[hi] > half:
        hi += 1
    def cross(a, b):
        return x[a] + (half - y[a])*(x[b] - x[a])/(y[b] - y[a]) if y[b] != y[a] else x[a]
    left = cross(lo, lo + 1) if y[lo] <= half else math.nan
    right = cross(hi - 1, hi) if y[hi] <= half else math.nan
    return c, right - left


# ------------------------------------------------------------------ tab

class SpectrumPicker(QtWidgets.QToolButton):
    """A button with a drop-down list of check boxes, one per spectrum; the
    list stays open while boxes are ticked. changed is emitted on every tick."""

    changed = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.setMenu(QtWidgets.QMenu(self))
        self.boxes = {}
        self.set_names([])

    def set_names(self, names):
        """List these spectra, keeping the ticks of those already listed (new ones ticked)"""
        old = {n: b.isChecked() for n, b in self.boxes.items()}
        menu = self.menu()
        menu.clear()
        self.boxes = {}
        for label, state in (("Select all", True), ("Select none", False)):
            action = menu.addAction(label)
            action.triggered.connect(lambda _, st=state: self.set_all(st))
        menu.addSeparator()
        for name in names:
            box = QtWidgets.QCheckBox(name)
            box.setChecked(old.get(name, True))
            box.toggled.connect(self._toggled)
            act = QtWidgets.QWidgetAction(menu)
            act.setDefaultWidget(box)
            menu.addAction(act)
            self.boxes[name] = box
        self._update_text()

    def set_all(self, state):
        for box in self.boxes.values():
            box.blockSignals(True)
            box.setChecked(state)
            box.blockSignals(False)
        self._toggled()

    def selected(self):
        return [n for n, b in self.boxes.items() if b.isChecked()]

    def _toggled(self, *_):
        self._update_text()
        self.changed.emit()

    def _update_text(self):
        self.setText("%d of %d shown" % (len(self.selected()), len(self.boxes)))


class _Selectors:
    """Both data panels, for the main window's folder refresh"""

    def __init__(self, selectors):
        self.selectors = selectors

    def refresh(self):
        for s in self.selectors:
            s.refresh()


class DeconvolutionTab(QtWidgets.QWidget):
    NAME = "Deconvolution analysis"
    KEY = "deconvolution"
    DESCRIPTION = ("Perpendicular and angled probe spectra, from CSV files exported by the other tabs "
                   "(e.g. Slowing (4-shot) > Group gated TOFs, with relativeFreq (MHz)) or straight from "
                   "4-shot ScanMaster scans (.zip), plotted against the relative probe frequency, "
                   "overlaid and deconvolved.")
    FILE_TYPES = [("Exported CSV (.csv)", ".csv"), ("ScanMaster scans (.zip)", ".zip")]

    def __init__(self, folder_getter, qsettings, parent=None):
        super().__init__(parent)
        self.folder_getter = folder_getter
        self.qsettings = qsettings
        self.spectra = {role: {} for role, _, _ in ROLES}
        self.raw_scans = {role: None for role, _, _ in ROLES}   # loaded .zip scans, processed again on changes
        self.workers = {role: None for role, _, _ in ROLES}
        self.load_problems = {role: [] for role, _, _ in ROLES}
        self.pages = []
        self.tables = {}
        self._ready = False     # no drawing while the pages are being added

        left = QtWidgets.QWidget()
        left_layout = QtWidgets.QVBoxLayout(left)
        desc = QtWidgets.QLabel(self.DESCRIPTION)
        desc.setWordWrap(True)
        left_layout.addWidget(desc)
        self.selectors = {}
        self.file_types = {}
        self.group_texts = {}
        for role, title, keyword in ROLES:
            sel = DataSelector(folder_getter, keyword, title=title, ext=".csv", passes=False)
            sel.load_requested.connect(lambda files, passes, role=role: self.load(role, files, passes))
            sel.cancel_button.clicked.connect(lambda _=False, role=role: self.cancel_load(role))
            kind = QtWidgets.QComboBox()
            kind.addItems([t for t, _ in self.FILE_TYPES])
            kind.setToolTip("CSV files exported by the other tabs, or 4-shot ScanMaster scans read directly "
                            "(gated and averaged as Slowing (4-shot) > Group gated TOFs, with the settings below)")
            sel.add_row("Files", kind)
            groups = QtWidgets.QLineEdit()
            groups.setPlaceholderText("empty = each file on its own")
            groups.setToolTip("ScanMaster scans: files averaged together joined with +, spectra separated by "
                              "commas, e.g. 004+005, 012. Empty: one spectrum per file (its passes averaged)")
            groups.editingFinished.connect(lambda role=role: self.reprocess(role))
            sel.add_row("Groups", groups)
            self.file_types[role] = kind
            self.group_texts[role] = groups
            kind.currentIndexChanged.connect(lambda _, role=role: self._type_changed(role))
            left_layout.addWidget(sel)
            self.selectors[role] = sel
        self.selector = _Selectors(list(self.selectors.values()))
        self.zip_box = QtWidgets.QGroupBox("ScanMaster scans")
        box_layout = QtWidgets.QVBoxLayout(self.zip_box)
        self.zip_form = SettingsForm(ZIP_SETTINGS)
        self.zip_form.changed.connect(self.reprocess)
        box_layout.addWidget(self.zip_form)
        left_layout.addWidget(self.zip_box)
        left_layout.addStretch()
        scroll = QtWidgets.QScrollArea()
        scroll.setWidget(left)
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(340)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)

        self.plot_tabs = QtWidgets.QTabWidget()
        self.plot_tabs.currentChanged.connect(self._page_shown)
        self.table_tabs = QtWidgets.QTabWidget()
        right = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        right.addWidget(self.plot_tabs)
        right.addWidget(self.table_tabs)
        right.setStretchFactor(0, 3)
        right.setStretchFactor(1, 1)
        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        splitter.addWidget(scroll)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.addWidget(splitter)

        page = self.add_page("PerpProbeSpectrum", self.render_perp)
        page.add_combo("perp", "Spectrum")
        page.add_combo("signal", "Signal")
        page = self.add_page("AngledProbeSpectrum", self.render_angled)
        page.add_combo("angled", "Spectrum")
        page.add_combo("signal", "Signal")
        page.add_combo("shots", "Shots")
        page.set_items("shots", ["On and Off", "On", "Off"])
        page = self.add_page("Overlay", self.render_overlay)
        page.add_combo("angled", "Angled")
        page.add_combo("perp", "Perp")
        page.add_combo("signal", "Signal")
        page.add_combo("perp curve", "Perp curve")
        page.add_check("norm", "Normalise to peak", checked=True,
                       tip="Divide every curve by its largest value, so spectra of different sizes can be compared")
        page = self.add_page("Deconvolution", self.render_deconvolution)
        page.add_combo("angled", "Angled")
        page.add_combo("perp", "Kernel")
        page.add_combo("signal", "Signal")
        page.fixed_signals = DECONV_SIGNALS
        page.selectors["signal"].setToolTip(
            "signal (ms.V): the gated signal as exported (e.g. gated TOF); normalised: the normalised one. "
            "The kernel is the perpendicular spectrum's Off shots (its only curve if it has no On/Off)")
        page.add_spin("baseline", "Kernel baseline (%)", 1, 100, 20,
                      tip="Flat baseline subtracted from the kernel: the mean of the lowest this % of "
                          "the perpendicular spectrum's values")
        page.add_spin("angled background", "Angled background (%)", 0, 100, 0, special="Off",
                      tip="Flat background subtracted from the angled spectrum before the deconvolution: "
                          "the mean of the lowest this % of its values (as the kernel baseline). Off: none")
        page.add_combo("method", "Method")
        page.set_items("method", ["Richardson-Lucy", "Tikhonov"])
        page.selectors["method"].setToolTip(
            "Richardson-Lucy: iterative, non-negative, keeps the area. Tikhonov: non-negative least "
            "squares weighted by the errors, with a smoothness penalty (no shape assumed)")
        page.add_spin("iterations", "Iterations", 0, 100000, 0, special="Auto (chi2)",
                      tip="Richardson-Lucy iterations: more sharpens the result but amplifies noise. "
                          "Auto: stop when the reconvolved data match the data within their errors "
                          "(chi-squared per point <= 1)")
        page.add_spin("smoothing", "Tikhonov log10(lambda)", -9, 8, -9, special="Auto (chi2)",
                      tip="Tikhonov smoothing: larger is smoother. Auto: the largest smoothing that still "
                          "fits the data within their errors (chi-squared per point = 1)")
        page.add_spin("bootstrap", "Bootstrap runs", 0, 2000, 0, special="Off",
                      tip="Error bands on the deconvolved distributions (here and on the Comparison page): "
                          "repeat the deconvolution with the angled data and the perpendicular spectrum "
                          "jittered within their errors; the shaded band is the 16-84 % range. Needs "
                          "errors in the CSV (groups of 2 or more scans)")
        page.add_check("recentre", "Centre kernel at 0 MHz", checked=True,
                       tip="Move the kernel's centroid to 0 MHz, so the result is on the angled spectrum's "
                           "relative frequency axis and range. Off: the kernel stays at the perpendicular "
                           "line's measured frequency, so the result is the shift from that line (the same "
                           "span, moved by the line's position)")
        self.deconv_page = page
        page = self.add_page("Comparison", self.render_comparison)
        self.picker = SpectrumPicker()
        self.picker.setToolTip("The angled spectra (groups) to show")
        self.picker.changed.connect(page.refresh)
        page._add_header("Angled spectra", self.picker)
        page.add_check("off mean", "Off average", checked=True,
                       tip="Also deconvolve the Off shots averaged over the angled spectra shown (point by "
                           "point; errors propagated from theirs, else the scatter between them), in black")
        note = QtWidgets.QLabel("(settings from the Deconvolution page)")
        note.setToolTip("The kernel, signal, method and bootstrap settings are those of the Deconvolution page")
        page._add_header("", note)
        self.compare_page = page
        self.add_table("spectra", "Spectra")
        self.add_table("overlay", "Overlay data")
        self.add_table("deconvolution", "Deconvolution data")
        self.add_table("comparison", "Comparison data")

        self.restore()
        for role in self.selectors:
            self._type_changed(role, refresh=False)
        self._ready = True
        for page in self.pages:
            show_message(page.figure, "Load the perpendicular and angled probe spectra (CSV or ScanMaster .zip) "
                                      "to start")
            page.canvas.draw_idle()

    # ---------------------------------------------------------- building
    def add_page(self, title, render):
        page = PlotPage(title, render)
        self.pages.append(page)
        self.plot_tabs.addTab(page, title)
        return page

    def add_table(self, key, title):
        table = ResultsTable(title)
        self.tables[key] = table
        self.table_tabs.addTab(table, title)
        return table

    def save(self):
        for role, sel in self.selectors.items():
            group = "%s_%s_data" % (self.KEY, role)
            sel.save(self.qsettings, group)
            self.qsettings.setValue(group + "/type", self.file_types[role].currentIndex())
            self.qsettings.setValue(group + "/groups", self.group_texts[role].text())
        self.zip_form.save(self.qsettings, self.KEY + "_zip")

    def restore(self):
        for role, sel in self.selectors.items():
            group = "%s_%s_data" % (self.KEY, role)
            sel.load(self.qsettings, group)
            try:
                index = int(self.qsettings.value(group + "/type", 0) or 0)
            except (TypeError, ValueError):
                index = 0
            self.file_types[role].blockSignals(True)
            self.file_types[role].setCurrentIndex(min(max(index, 0), len(self.FILE_TYPES) - 1))
            self.file_types[role].blockSignals(False)
            if self.qsettings.contains(group + "/groups"):
                self.group_texts[role].setText(str(self.qsettings.value(group + "/groups")))
        self.zip_form.load(self.qsettings, self.KEY + "_zip")

    @property
    def worker(self):
        """A loading worker still running (the main window waits for it on closing)"""
        return next((w for w in self.workers.values() if w is not None), None)

    def cancel_load(self, role=None):
        for r, w in self.workers.items():
            if w is not None and role in (None, r):
                w.cancel()

    def is_zip(self, role):
        return self.FILE_TYPES[self.file_types[role].currentIndex()][1] == ".zip"

    def _type_changed(self, role, refresh=True):
        """CSV or ScanMaster files for a panel: the extension looked for, and
        the fields that only apply to ScanMaster scans"""
        sel = self.selectors[role]
        zip_ = self.is_zip(role)
        sel.passes.setVisible(zip_)
        sel.cancel_button.setVisible(zip_)
        label = sel.extra.labelForField(self.group_texts[role])
        for w in (self.group_texts[role], label):
            if w is not None:
                w.setVisible(zip_)
        sel.load_button.setToolTip(
            "Load the selected %s (all matching files if none are selected)" %
            ("ScanMaster scans and average their passes" if zip_ else "CSV files"))
        self.zip_box.setVisible(any(self.is_zip(r) for r in self.selectors))
        if refresh:
            sel.set_ext(self.FILE_TYPES[self.file_types[role].currentIndex()][1])
            self.save()
        else:
            sel.ext = self.FILE_TYPES[self.file_types[role].currentIndex()][1]
            sel._keyword_tip()

    # ---------------------------------------------------------- loading
    def load(self, role, files, passes=True):
        if self.is_zip(role):
            self.load_scans(role, files, passes)
            return
        self.save()
        self.raw_scans[role] = None
        spectra, problems = {}, []
        print("\n=== %s: loading %d %s file(s) from %s" % (self.NAME, len(files), role, self.folder_getter()))
        for _, path in files:
            try:
                for sp in parse_spectra(path):
                    spectra[sp["name"]] = sp
                    print("%s: %d points, %s, signals: %s" % (sp["name"], len(sp["x"]), sp["xcol"],
                                                              ", ".join(sp["signals"])))
            except Exception as e:
                problems.append("%s: %s" % (os.path.basename(path), e))
        self.spectra[role] = spectra
        text = "%d spectr%s loaded" % (len(spectra), "um" if len(spectra) == 1 else "a")
        if problems:
            text += "\n" + "\n".join(problems)
            for p in problems:
                print("WARNING: " + p)
        self.selectors[role].status.setText(text)
        for table in self.tables.values():
            table.export_dir = self.folder_getter()
        self.update_pages()

    def load_scans(self, role, files, passes):
        """Read ScanMaster files in the background (as the other tabs), then process them"""
        if self.workers[role] is not None:
            return
        self.save()
        sel = self.selectors[role]
        sel.set_busy(True)
        sel.progress.setRange(0, len(files))
        sel.progress.setValue(0)
        worker = data.LoadWorker(files, passes, self)
        self.workers[role] = worker

        def progress(i, n, name):
            sel.progress.setValue(i)
            sel.status.setText("Loading %s (%d of %d)..." % (name, i + 1, n) if name else "")

        def done():
            self.workers[role] = None
            sel.set_busy(False)

        worker.progress.connect(progress)
        worker.loaded.connect(lambda scans, problems: self._scans_loaded(role, scans, problems))
        worker.finished.connect(done)
        print("\n=== %s: loading %d %s ScanMaster file(s) from %s" % (self.NAME, len(files), role,
                                                                    self.folder_getter()))
        worker.start()

    def _scans_loaded(self, role, scans, problems):
        self.raw_scans[role] = scans
        self.load_problems[role] = list(problems)
        self.reprocess(role)

    def reprocess(self, role=None):
        """Spectra of the loaded ScanMaster scans with the current settings
        (all panels holding scans if role is None)"""
        roles = [r for r in self.selectors if (role is None or r == role) and self.raw_scans[r] is not None
                 and self.is_zip(r)]
        if not roles:
            return
        self.save()
        try:
            s = self.zip_form.values()
        except ValueError as e:
            for r in roles:
                self.selectors[r].status.setText("Settings: %s" % e)
            return
        for r in roles:
            scans = self.raw_scans[r]
            problems = list(self.load_problems[r])
            spectra = {}
            print("\n=== %s: %s probe spectra from %d scan(s), gate %g-%g ms" % (
                self.NAME, r, len(scans), s["SigStart"], s["SigEnd"]))
            try:
                found, more = spectra_from_scans(scans, s, s[r + "RestSP"], self.group_texts[r].text())
                problems += more
                for sp in found:
                    spectra[sp["name"]] = sp
                    print("%s (%s): %d points, %s, signals: %s" % (
                        sp["name"], ", ".join(sp["scans"]), len(sp["x"]), sp["xcol"], ", ".join(sp["signals"])))
            except Exception as e:
                print(traceback.format_exc())
                problems.append(str(e))
            self.spectra[r] = spectra
            n_files = len({data.label_id(l) for l in scans})
            text = "%d spectr%s from %d scan%s of %d file%s" % (
                len(spectra), "um" if len(spectra) == 1 else "a", len(scans), "" if len(scans) == 1 else "s",
                n_files, "" if n_files == 1 else "s")
            if problems:
                text += "\n" + "\n".join(problems)
                for p in problems:
                    print("WARNING: " + p)
            self.selectors[r].status.setText(text)
        for table in self.tables.values():
            table.export_dir = self.folder_getter()
        self.update_pages()

    def signal_names(self, roles):
        names = []
        for role in roles:
            for sp in self.spectra[role].values():
                for s in sp["signals"]:
                    if s not in names:
                        names.append(s)
        return names

    def update_pages(self):
        perp, angled = list(self.spectra["perp"]), list(self.spectra["angled"])
        items = {"perp": perp, "angled": angled}
        for page in self.pages:
            for name in ("perp", "angled"):
                if name in page.selectors:
                    page.set_items(name, items[name])
            roles = [r for r in ("perp", "angled") if r in page.selectors]
            if "signal" in page.selectors:
                page.set_items("signal", getattr(page, "fixed_signals", None) or self.signal_names(roles))
            if "perp curve" in page.selectors:
                curves = []
                for sp in self.spectra["perp"].values():
                    for c in sorted(next(iter(sp["signals"].values())), key=lambda c: c != "Off"):
                        name = c or "signal"
                        if name not in curves:
                            curves.append(name)
                page.set_items("perp curve", curves)
            page.dirty = True
        self.picker.set_names(angled)
        self.fill_spectra_table()
        current = self.plot_tabs.currentWidget()
        if current is not None:
            current.refresh()

    def _page_shown(self, _):
        page = self.plot_tabs.currentWidget()
        if self._ready and page is not None and page.dirty:
            page.refresh()

    def fill_spectra_table(self):
        rows = []
        for role, title, _ in ROLES:
            for name, sp in self.spectra[role].items():
                rows.append({"probe": title.replace(" spectrum", ""), "spectrum": name,
                             "file": os.path.basename(sp["file"]), "points": len(sp["x"]),
                             "x from (MHz)": float(np.min(sp["x"])), "x to (MHz)": float(np.max(sp["x"])),
                             "signals": ", ".join("%s (%s)" % (s, "/".join(c or "single" for c in curves))
                                                  for s, curves in sp["signals"].items())})
        self.tables["spectra"].set_rows(rows)

    # ---------------------------------------------------------- plots
    @staticmethod
    def _signal(sp, wanted):
        """The signal of a spectrum called wanted, or its first one. On the
        Deconvolution page wanted is "signal (ms.V)" (the first signal that
        isn't normalised, e.g. gated TOF) or "normalised"."""
        if wanted in DECONV_SIGNALS and wanted not in sp["signals"]:
            names = list(sp["signals"])
            norm = [n for n in names if "normalised" in n]
            raw = [n for n in names if "normalised" not in n]
            pick = (norm if wanted == "normalised" else raw) or names
            return pick[0], sp["signals"][pick[0]]
        if wanted in sp["signals"]:
            return wanted, sp["signals"][wanted]
        name = next(iter(sp["signals"]))
        return name, sp["signals"][name]

    @staticmethod
    def _draw(ax, x, y, err, i, label, norm=False, marker="o", fill=True):
        scale = 1.
        if norm:
            peak = np.nanmax(np.abs(y)) if np.any(np.isfinite(y)) else 0
            scale = 1/peak if peak else 1.
        y = y*scale
        ax.plot(x, y, marker + "-", color=color(i), markersize=4, linewidth=1,
                markerfacecolor=color(i) if fill else "none", label=label)
        if err is not None and np.any(np.isfinite(err)):
            ax.fill_between(x, y - err*scale, y + err*scale, color=color(i), alpha=0.2, linewidth=0)
        return y, None if err is None else err*scale

    def _missing(self, fig, role):
        show_message(fig, "Load the %s probe spectrum" % ("perpendicular" if role == "perp" else "angled"))

    def render_perp(self, page, fig):
        sp = self.spectra["perp"].get(page.value("perp"))
        if sp is None:
            self._missing(fig, "perp")
            return
        sname, curves = self._signal(sp, page.value("signal"))
        ax = fig.add_subplot()
        for i, (c, (y, err)) in enumerate(sorted(curves.items(), key=lambda kv: kv[0] != "Off")):
            self._draw(ax, sp["x"], y, err, i, "%s shots" % c if c else sname)
        ax.set_xlabel(XLABEL)
        ax.set_ylabel(sname)
        ax.set_title("Perpendicular probe: %s" % sp["name"])
        ax.legend()

    def render_angled(self, page, fig):
        sp = self.spectra["angled"].get(page.value("angled"))
        if sp is None:
            self._missing(fig, "angled")
            return
        sname, curves = self._signal(sp, page.value("signal"))
        shots = page.value("shots")
        ax = fig.add_subplot()
        shown = 0
        for i, c in enumerate(["Off", "On"]):
            if c in curves and (shots == "On and Off" or shots == c):
                y, err = curves[c]
                self._draw(ax, sp["x"], y, err, i, "%s shots" % c)
                shown += 1
        if "" in curves:
            y, err = curves[""]
            self._draw(ax, sp["x"], y, err, 0, sname)
            shown += 1
        title = "Angled probe: %s" % sp["name"]
        if not shown:
            title += "\n(no %s shots in this file)" % shots
        ax.set_xlabel(XLABEL)
        ax.set_ylabel(sname)
        ax.set_title(title)
        if shown:
            ax.legend()

    def render_overlay(self, page, fig):
        angled = self.spectra["angled"].get(page.value("angled"))
        perp = self.spectra["perp"].get(page.value("perp"))
        if angled is None and perp is None:
            show_message(fig, "Load the perpendicular and angled probe spectra")
            self.tables["overlay"].set_rows([])
            return
        norm = page.value("norm")
        wanted = page.value("signal")
        ax = fig.add_subplot()
        rows = []
        names = []

        def add(sp, probe, curve, y, err, i, label, marker, fill):
            y, err = self._draw(ax, sp["x"], y, err, i, label, norm, marker, fill)
            for k in range(len(sp["x"])):
                rows.append({"curve": label, "probe": probe, "spectrum": sp["name"],
                             "relativeFreq (MHz)": sp["x"][k], "signal": y[k],
                             "signal err": None if err is None else err[k]})

        if angled is not None:
            sname, curves = self._signal(angled, wanted)
            names.append(sname)
            for i, c in enumerate(["Off", "On"]):
                if c in curves:
                    add(angled, "angled", c, *curves[c], i, "Angled, %s shots" % c, "o", True)
            if "" in curves:
                add(angled, "angled", "", *curves[""], 0, "Angled", "o", True)
        if perp is not None:
            sname, curves = self._signal(perp, wanted)
            names.append(sname)
            c = self._perp_curve(curves, page.value("perp curve"))
            label = "Perpendicular" + (", %s shots" % c if c else "")
            add(perp, "perp", c, *curves[c], 2, label, "s", False)
        ax.set_xlabel(XLABEL)
        ylabel = " / ".join(dict.fromkeys(names))
        ax.set_ylabel(ylabel + (" (normalised to peak)" if norm else ""))
        ax.set_title("\n".join("%s: %s" % (probe, sp["name"]) for probe, sp in
                                [("Angled", angled), ("Perpendicular", perp)] if sp is not None))
        ax.legend()
        self.tables["overlay"].set_rows(rows)


    @staticmethod
    def _perp_curve(curves, wanted):
        """The perpendicular curve chosen ("signal" = the single curve), else Off, else the first"""
        c = "" if wanted == "signal" else wanted
        if c not in curves:
            c = "Off" if "Off" in curves else next(iter(curves))
        return c

    def average_off(self, names, signal):
        """Off curves of the angled spectra `names` (those with Off shots)
        averaged point by point on the first one's x (the others interpolated
        onto it, NaN outside their range), as a spectrum dict for
        deconvolve_spectrum, or None if none has Off shots. The error is the
        propagated one, sqrt(sum err^2)/n, if every curve has errors, else the
        standard error of the scatter between the curves (n >= 2), else None."""
        x0, ys, es, used, sname = None, [], [], [], None
        for n in names:
            sp = self.spectra["angled"][n]
            name, curves = self._signal(sp, signal)
            if "Off" not in curves:
                continue
            sname = sname or name
            y, e = curves["Off"]
            x = np.asarray(sp["x"], float)
            y = np.asarray(y, float)
            e = None if e is None else np.asarray(e, float)
            if x0 is None:
                x0 = x
            order = np.argsort(x)
            on_x0 = lambda v: np.interp(x0, x[order], v[order], left=np.nan, right=np.nan)
            ys.append(on_x0(y))
            es.append(None if e is None or not np.any(np.isfinite(e) & (e > 0)) else on_x0(e))
            used.append(n)
        if not used:
            return None
        Y = np.array(ys)
        count = np.sum(np.isfinite(Y), axis=0)
        with np.errstate(invalid="ignore", divide="ignore"):
            mean = np.nanmean(Y, axis=0) if len(used) > 1 else Y[0]
            if all(e is not None for e in es):
                err = np.sqrt(np.nansum(np.array(es)**2, axis=0))/count
                how = "errors propagated"
            elif len(used) > 1:
                err = np.where(count > 1, np.nanstd(Y, axis=0, ddof=1)/np.sqrt(count), np.nan)
                how = "errors from the scatter"
            else:
                err, how = None, "no errors"
        return {"name": "Off mean", "x": x0, "signals": {sname: {"Off": (mean, err)}},
                "used": used, "how": how}

    def deconv_settings(self):
        """The Deconvolution page's settings, shared by the Comparison page"""
        page = self.deconv_page
        smoothing = page.value("smoothing")
        return {"perp": page.value("perp"), "signal": page.value("signal"), "method": page.value("method"),
                "iterations": page.value("iterations") or None,            # 0 = automatic
                "log lambda": None if smoothing == -9 else float(smoothing),
                "bootstrap": page.value("bootstrap"), "recentre": page.value("recentre"),
                "baseline": page.value("baseline"), "angled background": page.value("angled background")}

    def deconvolve_spectrum(self, angled, perp, st, shots=("Off", "On", ""), runs=0):
        """Kernel and deconvolution results {curve: deconvolve dict} of an
        angled spectrum's curves (those of `shots` it has) with settings st"""
        sname, curves = self._signal(angled, st["signal"])
        psname, pcurves = self._signal(perp, st["signal"])
        pc = self._perp_curve(pcurves, "Off")
        kopts = {"recentre": st["recentre"], "baseline_percent": st["baseline"]}
        dx = spacing(angled["x"])
        kernel = make_kernel(perp["x"], pcurves[pc][0], dx, **kopts)
        results = {}
        for c in shots:
            if c in curves:
                y, err = curves[c]
                r = deconvolve(angled["x"], y, kernel, st["iterations"], err, st["method"], st["log lambda"],
                               st["angled background"])
                if runs:
                    # without errors on the data or the kernel there is nothing to jitter
                    r["band errors"] = any(e is not None and np.any(np.isfinite(e) & (np.asarray(e) > 0))
                                           for e in (err, pcurves[pc][1]))
                    r["band"] = bootstrap(angled["x"], y, err, perp["x"], pcurves[pc][0], pcurves[pc][1], dx,
                                          kopts, runs, st["method"], r["iterations"], r["log lambda"],
                                          r["estimate x"], background_percent=st["angled background"])
                results[c] = r
        return sname, psname, pc, kernel, results

    @staticmethod
    def result_axes(axr, recentre, ylabel):
        """Frequency on the top axis, velocity on the bottom, lines at y = 0 and MARK_VELOCITY"""
        axr.set_ylabel(ylabel, fontsize=8)
        axr.xaxis.tick_top()
        axr.xaxis.set_label_position("top")
        axr.set_xlabel((XLABEL + " (kernel centroid moved to 0)" if recentre
                        else "Frequency shift (MHz) from the perpendicular line"), fontsize=8)
        axr.axhline(0, color="k", linewidth=0.8)
        axr.axvline(float(ms_to_mhz(MARK_VELOCITY)), color="k", linewidth=0.8)
        vel = axr.secondary_xaxis("bottom", functions=(mhz_to_ms, ms_to_mhz))
        vel.set_xlabel("Velocity (m/s) = f x %g um / cos %g deg" % (WAVELENGTH_UM, PROBE_ANGLE_DEG))

    def render_deconvolution(self, page, fig):
        self.compare_page.dirty = True          # it uses this page's settings
        angled = self.spectra["angled"].get(page.value("angled"))
        perp = self.spectra["perp"].get(page.value("perp"))
        if angled is None or perp is None:
            show_message(fig, "Load the perpendicular (kernel) and angled probe spectra")
            self.tables["deconvolution"].set_rows([])
            return
        st = self.deconv_settings()
        method, iterations, log_lambda, runs = st["method"], st["iterations"], st["log lambda"], st["bootstrap"]
        sname, psname, pc, kernel, results = self.deconvolve_spectrum(angled, perp, st, runs=runs)
        if not results:
            raise ValueError("no angled curves")

        axk, axd, axr = fig.subplots(3, 1, gridspec_kw={"height_ratios": [1, 1.2, 1.8]})
        # kernel
        kx = kernel["data x"]
        axk.plot(kx, kernel["subtracted"] + kernel["baseline"], "s", color="0.5", markersize=3,
                 markerfacecolor="none", label="Perpendicular, %s" % ("%s shots" % pc if pc else psname))
        axk.axhline(kernel["baseline"], linestyle="--", color="0.5", linewidth=1,
                    label="Baseline: mean of the lowest %d%% (filled)" % page.value("baseline"))
        axk.plot(kx[kernel["baseline used"]], (kernel["subtracted"] + kernel["baseline"])[kernel["baseline used"]],
                 "s", color="0.5", markersize=3)
        peak = np.max(kernel["subtracted"])
        nz = np.flatnonzero(kernel["k"] > 0)
        sl = slice(max(nz[0] - 1, 0), nz[-1] + 2)       # where the kernel is non-zero
        kshow = kernel["k"][sl]/np.max(kernel["k"])*peak
        xshow = kernel["x"][sl] + kernel["centroid"]*(kernel["shift"] != 0)
        axk.plot(xshow, kshow + kernel["baseline"],
                 "-", color=color(2), linewidth=1.5,
                 label="Kernel (baseline removed, %d points%s)" % (
                     kernel["points across"], ", centroid moved to 0" if kernel["shift"] else ""))
        axk.set_ylabel(psname, fontsize=8)
        axk.legend(fontsize=7)
        axk.set_title("Kernel: %s" % perp["name"], fontsize=9)

        # data and the model (estimate convolved with the kernel)
        rows = {}
        notes = []
        undetermined = False
        for i, (c, r) in enumerate(results.items()):
            lab = "%s shots" % c if c else sname
            axd.plot(r["x"], r["data"], "o", color=color(i), markersize=3,
                     label="Data, " + lab + ("" if r["background"] is None else ", background removed"))
            axd.plot(r["x"], r["model"], "-", color=color(i), linewidth=1, label="Reconvolved, " + lab)
            det = r["determined"]
            if "band" in r:
                axr.fill_between(r["estimate x"], r["band"][0], r["band"][1], color=color(i), alpha=0.25,
                                 linewidth=0)
            axr.plot(r["estimate x"], r["estimate"], "--", color=color(i), linewidth=1)
            axr.plot(r["estimate x"], np.where(det, r["estimate"], np.nan), "-", color=color(i), linewidth=1.5,
                     label=lab)
            undetermined = undetermined or not np.all(det)
            if r["negative"]:
                notes.append("%d negative %s point(s) set to 0" % (r["negative"], lab))
            for k in range(len(r["x"])):
                row = rows.setdefault(round(r["x"][k], 9), {})
                row["%s data" % lab] = r["data"][k]
                row["%s reconvolved" % lab] = r["model"][k]
                if r["background"] is not None:
                    row["%s background removed" % lab] = r["background"]
            for k in range(len(r["estimate x"])):
                row = rows.setdefault(round(r["estimate x"][k], 9), {})
                row["%s deconvolved" % lab] = r["estimate"][k]
                if "band" in r:
                    row["%s deconvolved 16%%" % lab] = r["band"][0][k]
                    row["%s deconvolved 84%%" % lab] = r["band"][1][k]
                row["fully determined"] = bool(r["determined"][k])
        axd.set_ylabel(with_unit(sname), fontsize=8)
        axd.legend(fontsize=7)
        axd.set_title("Angled: %s" % angled["name"], fontsize=9)
        def per_curve(key, fmt):
            plain = [fmt % r[key] for r in results.values()]
            if len(set(plain)) == 1:
                return plain[0]
            return ", ".join(("%s " % c if c else "") + v for c, v in zip(results, plain))
        if method == "Richardson-Lucy":
            title = "Richardson-Lucy, %s iterations%s" % (per_curve("iterations", "%d"),
                                                          " (auto)" if iterations is None else "")
        else:
            title = "Tikhonov, log10(lambda) %s%s" % (per_curve("log lambda", "%.2f"),
                                                       " (auto)" if log_lambda is None else "")
        if all(np.isfinite(r["chi2"]) for r in results.values()):
            title += ", chi2/point %s" % per_curve("chi2", "%.2f")
        stalled = [("%s shots" % c if c else sname) for c, r in results.items() if r["stalled"]]
        if stalled:
            notes.append("%s: chi2 stopped improving above 1 - errors may be underestimated"
                         % " and ".join(stalled))
        if undetermined:
            title += "  (dashed: using padded zeros for the kernel wings)"
        bg = [r["background"] for r in results.values() if r["background"] is not None]
        if bg:
            notes.insert(0, "background removed (lowest %d%%): %s" % (
                st["angled background"], per_curve("background", "%.3g")))
        if runs:
            notes.append("band: 16-84 %% of %d bootstrap runs" % runs)
            no_err = [("%s shots" % c if c else sname) for c, r in results.items() if not r["band errors"]]
            if no_err:
                notes.append("no errors to jitter for %s - no band" % " and ".join(no_err))
        if notes:
            title += "\n" + textwrap.fill("; ".join(notes), 130)
        axd.set_xlabel(XLABEL, fontsize=8)
        self.result_axes(axr, st["recentre"], "Deconvolved " + with_unit(sname))
        axr.set_title(title, fontsize=9, pad=24)
        axr.legend(fontsize=7)
        self.tables["deconvolution"].set_rows([dict({"x (MHz)": k}, **rows[k]) for k in sorted(rows)])

    def render_comparison(self, page, fig):
        """On shots of every selected angled spectrum: data and reconvolved
        estimates (top), deconvolved distributions (bottom), with the
        Deconvolution page's kernel, signal and method"""
        perp = self.spectra["perp"].get(self.deconv_page.value("perp"))
        names = [n for n in self.picker.selected() if n in self.spectra["angled"]]
        if perp is None or not self.spectra["angled"]:
            show_message(fig, "Load the perpendicular (kernel) and angled probe spectra")
            self.tables["comparison"].set_rows([])
            return
        if not names:
            show_message(fig, "Select the angled spectra to compare")
            self.tables["comparison"].set_rows([])
            return
        st = self.deconv_settings()
        runs = st["bootstrap"]
        # as little margin as possible: both graphs get the whole page
        fig.get_layout_engine().set(w_pad=0.01, h_pad=0.01, hspace=0.01)
        axd, axr = fig.subplots(2, 1, gridspec_kw={"height_ratios": [1, 1.15]})
        rows = {}
        skipped, its, ylabel, no_err, backgrounds = [], [], None, [], []
        for i, name in enumerate(names):
            sname, _, _, _, results = self.deconvolve_spectrum(self.spectra["angled"][name], perp, st,
                                                               shots=("On", ""), runs=runs)
            r = results.get("On", results.get(""))
            if r is None:
                skipped.append(name)
                continue
            ylabel = ylabel or with_unit(sname)
            col = color(i)
            axd.plot(r["x"], r["data"], "o", color=col, markersize=3, label=name)
            if r["background"] is not None:
                backgrounds.append("%s %.3g" % (name, r["background"]))
            axd.plot(r["x"], r["model"], "-", color=col, linewidth=1)
            det = r["determined"]
            if "band" in r:
                axr.fill_between(r["estimate x"], r["band"][0], r["band"][1], color=col, alpha=0.25,
                                 linewidth=0)
                if not r["band errors"]:
                    no_err.append(name)
            axr.plot(r["estimate x"], r["estimate"], "--", color=col, linewidth=1)
            axr.plot(r["estimate x"], np.where(det, r["estimate"], np.nan), "-", color=col, linewidth=1.5,
                     label=name)
            its.append(r["iterations"] if st["method"] == "Richardson-Lucy" else r["log lambda"])
            for k in range(len(r["estimate x"])):
                row = rows.setdefault(round(r["estimate x"][k], 9), {})
                row["%s deconvolved On" % name] = r["estimate"][k]
                if "band" in r:
                    row["%s deconvolved On 16%%" % name] = r["band"][0][k]
                    row["%s deconvolved On 84%%" % name] = r["band"][1][k]
        off_note = None
        if page.value("off mean"):
            avg = self.average_off(names, st["signal"])
            if avg is not None:
                sname, _, _, _, results = self.deconvolve_spectrum(avg, perp, st, shots=("Off",), runs=runs)
                r = results["Off"]
                ylabel = ylabel or with_unit(sname)
                lab = "Off, mean of %d" % len(avg["used"])
                axd.plot(r["x"], r["data"], "s", color="k", markersize=3, markerfacecolor="none", label=lab)
                axd.plot(r["x"], r["model"], "-", color="k", linewidth=1)
                if "band" in r:
                    axr.fill_between(r["estimate x"], r["band"][0], r["band"][1], color="k", alpha=0.15,
                                     linewidth=0)
                    if not r["band errors"]:
                        no_err.append("Off mean")
                axr.plot(r["estimate x"], r["estimate"], "--", color="k", linewidth=1)
                axr.plot(r["estimate x"], np.where(r["determined"], r["estimate"], np.nan), "-", color="k",
                         linewidth=1.5, label=lab)
                if r["background"] is not None:
                    backgrounds.append("Off mean %.3g" % r["background"])
                its.append(r["iterations"] if st["method"] == "Richardson-Lucy" else r["log lambda"])
                for k in range(len(r["estimate x"])):
                    row = rows.setdefault(round(r["estimate x"][k], 9), {})
                    row["Off mean deconvolved"] = r["estimate"][k]
                    if "band" in r:
                        row["Off mean deconvolved 16%"] = r["band"][0][k]
                        row["Off mean deconvolved 84%"] = r["band"][1][k]
                off_note = "Off: mean of the Off shots of %s (%s)" % (", ".join(avg["used"]), avg["how"])
            else:
                off_note = "no Off shots to average"
        if ylabel is None:
            raise ValueError("none of the selected spectra has On shots")
        axd.set_ylabel(ylabel, fontsize=8)
        axd.set_xlabel(XLABEL, fontsize=8)
        axd.set_title("On shots%s: data (points) and reconvolved estimates (lines)" % (
            " and the Off average" if off_note and not off_note.startswith("no") else ""), fontsize=9)
        axd.legend(fontsize=7)
        vals = [str(n) for n in its] if st["method"] == "Richardson-Lucy" else ["%.2f" % v for v in its]
        vals = vals[:1] if len(set(vals)) == 1 else vals
        if st["method"] == "Richardson-Lucy":
            how = "Richardson-Lucy, %s iterations%s" % (", ".join(vals), " (auto)" if st["iterations"] is None else "")
        else:
            how = "Tikhonov, log10(lambda) %s%s" % (", ".join(vals), " (auto)" if st["log lambda"] is None else "")
        title = "On shots deconvolved: %s  (dashed: using padded zeros for the kernel wings)\nkernel: %s" % (
            how, perp["name"])
        notes = [off_note] if off_note else []
        if backgrounds:
            notes.append("background removed (lowest %d%%): %s" % (st["angled background"], ", ".join(backgrounds)))
        if runs:
            notes.append("band: 16-84 %% of %d bootstrap runs" % runs)
        if no_err:
            notes.append("no errors to jitter for " + ", ".join(no_err) + " - no band")
        if skipped:
            notes.append("no On shots: " + ", ".join(skipped))
        if notes:
            title += "\n" + "\n".join(notes)
        # the details go to the log, so the graphs keep the space
        self.comparison_details = title
        print("Comparison - " + title)
        self.result_axes(axr, st["recentre"], "Deconvolved " + ylabel)
        axr.set_title("Deconvolved distributions", fontsize=9)
        axr.legend(fontsize=7)
        self.tables["comparison"].set_rows([dict({"x (MHz)": k}, **rows[k]) for k in sorted(rows)])
