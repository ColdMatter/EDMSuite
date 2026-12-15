"""The EMF monitor against the drive coil: two measurements of the wall
flux through one degauss cycle.

  drive coil (DG stream): flux linkage  lambda_n = |V_n - R I_n| / (n w)
      R = in-phase V/I at the fundamental; current delayed TAU_S for the
      unit's V/I skew (26-27 Nov analysis). lambda_1 / I_1 = L_1.
  pickup coil (emf_cNN.csv): flux per turn  Phi_n = |E_n| / (n w N_p)

Both are taken in 5-period windows between upward zero crossings, each
on its own clock (the DG's rows run on the unit's clock, ~1.15x slow;
the USB-6008's on its own). They are lined up in PC time: DG rows by
when they arrived (the session's pc_clock arrivals), pickup samples
from the trigger mark, then refined by the lag that best matches the
two amplitude envelopes.

The ratio lambda_1 / Phi_1 is the drive coil's effective turns as seen
by the pickup: constant if both coils see the same flux; where it bends
with amplitude, they don't (leakage, saturation of part of the wall).

    python -m bfield.analysis.emf <run folder> [--cycle 1] [--tau 3.4e-3]

writes emf_compare_cNN.csv and .png in the run folder.
"""

from __future__ import annotations

import argparse
import csv
import json
import os

import numpy as np

TAU_S = 3.4e-3            # DG current lags its voltage sample by this
WINDOW_PERIODS = 5
MAX_LAG_S = 3.0
STREAM_RATE_DEFAULT = 400.0


def load_emf(path):
    """(t_s, emf_V, header dict) from an emf_cNN.csv."""
    meta, data = {}, []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("#"):
                for part in line[1:].split():
                    if "=" in part:
                        k, v = part.split("=", 1)
                        meta[k] = v
            elif line.strip() and not line.startswith("t_s"):
                data.append(line)
    a = np.atleast_2d(np.loadtxt(data, delimiter=",", ndmin=2))
    for k in ("fs_hz", "trigger_offset_s"):
        if k in meta:
            meta[k] = float(meta[k])
    if "pickup_turns" in meta:
        meta["pickup_turns"] = int(meta["pickup_turns"])
    return a[:, 0], a[:, 1], meta


def load_stream(path):
    """(I, V, status) from stream_cNN.csv, by column name."""
    from bfield.analysis.dg_waveform import rows_to_arrays
    with open(path, encoding="utf-8") as fh:
        rd = csv.reader(fh)
        cols = next(rd)
        rows = list(rd)
    return rows_to_arrays(rows, cols)


def harmonic_windows(t, x, y=None, periods=WINDOW_PERIODS, ref=None):
    """Per window of `periods` cycles between upward zero crossings of
    `ref` (default x): (t_mid, w, X1, X3[, Y1, Y3]) complex harmonics."""
    ref = x if ref is None else ref
    zc = np.where((ref[:-1] < 0) & (ref[1:] >= 0))[0]
    out = []
    for k in range(0, len(zc) - periods, periods):
        lo, hi = zc[k], zc[k + periods]
        m = slice(lo, hi)
        tt = t[m]
        span = t[hi] - t[lo]
        if span <= 0:
            continue
        w = 2 * np.pi * periods / span

        def h(v, q):
            return np.sum(v * np.exp(-1j * q * w * tt)) * 2 / len(v)
        row = [0.5 * (t[lo] + t[hi]), w, h(x[m], 1), h(x[m], 3)]
        if y is not None:
            row += [h(y[m], 1), h(y[m], 3)]
        out.append(row)
    return out


def drive_flux(I, V, status, rate, tau=TAU_S):
    """Drive-coil windows: dict of arrays t_dev (s, unit clock), I1 (A),
    lam1, lam3 (Wb-turns), L1 (H). Only driven rows (status 5-7)."""
    t = np.arange(len(I)) / rate
    ok = np.isfinite(I) & np.isfinite(V)
    I = np.where(ok, I, 0.0)
    V = np.where(ok, V, 0.0)
    Is = np.interp(t - tau, t, I)
    driven = np.isin(status, (5, 6, 7)) if np.isfinite(status).any() \
        else np.ones(len(I), bool)
    Is_d = np.where(driven, Is, 0.0)
    res = {"t_dev": [], "I1": [], "lam1": [], "lam3": [], "L1": []}
    for tm, w, I1, I3, V1, V3 in harmonic_windows(t, Is_d, V * driven,
                                                  ref=Is_d):
        if abs(I1) < 1e-3:
            continue
        Z = V1 / I1
        res["t_dev"].append(tm)
        res["I1"].append(abs(I1))
        res["lam1"].append(abs(V1 - Z.real * I1) / w)
        res["lam3"].append(abs(V3 - Z.real * I3) / (3 * w))
        res["L1"].append(Z.imag / w)
    return {k: np.array(v) for k, v in res.items()}


def pickup_flux(t, emf, turns):
    """Pickup windows: t (s from trigger, PC), Phi1, Phi3 (Wb per turn)."""
    res = {"t": [], "Phi1": [], "Phi3": [], "w": []}
    for tm, w, E1, E3 in harmonic_windows(t, emf):
        res["t"].append(tm)
        res["w"].append(w)
        res["Phi1"].append(abs(E1) / w / turns)
        res["Phi3"].append(abs(E3) / (3 * w) / turns)
    return {k: np.array(v) for k, v in res.items()}


def dev_to_pc(t_dev, rate, arrivals):
    """Unit-clock window times -> PC s since trigger, through the rows'
    arrival log ([[pc s, rows so far], ...]). None without one."""
    from bfield.operations.degauss_cycle import arrival_clock
    pc_at = arrival_clock(arrivals)
    if pc_at is None:
        return None
    return np.array([pc_at(td * rate) for td in t_dev])


def best_lag(t_a, a, t_b, b, max_lag=MAX_LAG_S, step=0.02):
    """Shift (s) to add to t_a so a(t) best matches b(t) (envelopes,
    normalised). 0 when there is too little overlap."""
    if len(t_a) < 4 or len(t_b) < 4:
        return 0.0
    a = a / (np.max(a) or 1)
    b = b / (np.max(b) or 1)
    best, best_err = 0.0, np.inf
    for lag in np.arange(-max_lag, max_lag + step / 2, step):
        tt = t_a + lag
        m = (tt >= t_b[0]) & (tt <= t_b[-1])
        if m.sum() < 4:
            continue
        err = np.mean((a[m] - np.interp(tt[m], t_b, b)) ** 2)
        if err < best_err:
            best, best_err = lag, err
    return float(best)


def compare_cycle(run_dir, cycle=1, tau=TAU_S):
    """Line the two up for one cycle; returns (table dict, info dict)."""
    doc = json.load(open(os.path.join(run_dir, "degauss_session.json"),
                         encoding="utf-8"))
    rec = next(c for c in doc["cycles"] if c.get("index") == cycle)
    rate = ((rec.get("qc") or {}).get("stream_rate_hz")
            or STREAM_RATE_DEFAULT)
    I, V, S = load_stream(os.path.join(run_dir, rec["stream_csv"]))
    d = drive_flux(I, V, S, rate, tau)
    emf_file = (rec.get("emf") or {}).get("file") or f"emf_c{cycle:02d}.csv"
    t, e, meta = load_emf(os.path.join(run_dir, emf_file))
    p = pickup_flux(t, e, int(meta.get("pickup_turns", 1)))
    t_pc = dev_to_pc(d["t_dev"], rate,
                     (rec.get("pc_clock") or {}).get("arrivals"))
    how = "arrivals"
    if t_pc is None:
        # no arrival log: unit clock as is, the lag fit does the rest
        t_pc, how = d["t_dev"].copy(), "unit clock"
    lag = best_lag(t_pc, d["I1"], p["t"], p["Phi1"])
    t_pc = t_pc + lag
    inside = (t_pc >= p["t"][0]) & (t_pc <= p["t"][-1]) if len(p["t"]) \
        else np.zeros(len(t_pc), bool)
    phi1 = np.where(inside, np.interp(t_pc, p["t"], p["Phi1"])
                    if len(p["t"]) else np.nan, np.nan)
    phi3 = np.where(inside, np.interp(t_pc, p["t"], p["Phi3"])
                    if len(p["t"]) else np.nan, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = d["lam1"] / phi1
    table = {"t_pc_s": t_pc, "I1_A": d["I1"], "L1_H": d["L1"],
             "lam1_Wbt": d["lam1"], "lam3_Wbt": d["lam3"],
             "Phi1_Wb": phi1, "Phi3_Wb": phi3, "lam1_over_Phi1": ratio}
    info = {"coil": doc.get("coil"), "rate_hz": rate, "lag_s": lag,
            "aligned_by": how, "emf_file": emf_file,
            "pickup_turns": int(meta.get("pickup_turns", 1)),
            "pickup_f_hz": (float(np.median(p["w"])) / (2 * np.pi)
                            if len(p["w"]) else None)}
    return table, info


def write_outputs(run_dir, cycle, table, info):
    base = os.path.join(run_dir, f"emf_compare_c{cycle:02d}")
    keys = list(table)
    with open(base + ".csv", "w", newline="\n", encoding="utf-8") as fh:
        fh.write(f"# coil={info['coil']} lag_s={info['lag_s']:.3f} "
                 f"aligned_by={info['aligned_by'].replace(' ', '_')} "
                 f"pickup_turns={info['pickup_turns']}\n")
        fh.write(",".join(keys) + "\n")
        for k in range(len(table["I1_A"])):
            fh.write(",".join(f"{table[c][k]:.6g}" for c in keys) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(7, 6.5), sharex=True)
    I1 = table["I1_A"]
    a1.plot(I1, table["lam1_Wbt"] * 1e3, "C0-", lw=1, label="drive λ₁ (V−RI)")
    a1.plot(I1, table["lam3_Wbt"] * 1e3, "C0--", lw=1, label="drive λ₃")
    ax = a1.twinx()
    ax.plot(I1, table["Phi1_Wb"] * 1e3, "C3-", lw=1, label="pickup Φ₁ / turn")
    ax.plot(I1, table["Phi3_Wb"] * 1e3, "C3--", lw=1, label="pickup Φ₃ / turn")
    a1.set_ylabel("drive coil (mWb·turn)", color="C0")
    ax.set_ylabel("pickup (mWb per turn)", color="C3")
    h1, l1 = a1.get_legend_handles_labels()
    h2, l2 = ax.get_legend_handles_labels()
    a1.legend(h1 + h2, l1 + l2, fontsize=8, loc="upper left")
    a1.set_title(f"{os.path.basename(os.path.normpath(run_dir))} cycle "
                 f"{cycle}, {info['coil']}: drive vs pickup flux "
                 f"(lag {info['lag_s']:+.2f} s)")
    a2.plot(I1, table["lam1_over_Phi1"], "k-", lw=1)
    a2.set(xlabel="drive current amplitude I₁ (A)",
           ylabel="λ₁ / Φ₁ (effective turns)")
    for a in (a1, a2):
        a.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(base + ".png", dpi=120)
    plt.close(fig)
    return base + ".csv", base + ".png"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("run_dir")
    p.add_argument("--cycle", type=int, default=1)
    p.add_argument("--tau", type=float, default=TAU_S)
    a = p.parse_args(argv)
    table, info = compare_cycle(a.run_dir, a.cycle, a.tau)
    for path in write_outputs(a.run_dir, a.cycle, table, info):
        print(path)
    r = table["lam1_over_Phi1"]
    r = r[np.isfinite(r)]
    print(f"lag {info['lag_s']:+.2f} s ({info['aligned_by']}); "
          f"pickup {info['pickup_f_hz'] or float('nan'):.3f} Hz; "
          f"lambda1/Phi1 median {np.median(r) if len(r) else float('nan'):.4g}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
