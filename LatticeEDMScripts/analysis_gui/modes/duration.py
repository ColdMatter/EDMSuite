"""Duration scans (v0Duration): slowing On/Off ratio against slowing duration,
fitted with an exponential decay, as Duration_batch_SL.py."""

import numpy as np

import LatticeEDM_analysis_library as EDM
import tools
from analysis_gui import data
from analysis_gui.modes.base import ModeTab, color, show_message, legend_order, LEGEND_ORDER_TIP

# Branching ratios back to the cycle (Duration_batch_SL.py)
B = [0.93178, 0.06474, 0.00284, 0.00010]
BR_CHOICES = ["v0 (b0)", "up to v1 (b0+b1)", "up to v2 (b0+b1+b2)", "up to v3 (b0+...+b3)"]

# y quantities of the Scan and All scans pages
Y_RATIO, Y_DIFF, Y_NORM = "Ratio On/Off", "Difference On-Off (V.ms)", "Normalised difference On-Off"
Y_CHOICES = [Y_RATIO, Y_DIFF, Y_NORM]
NORM_GATE = (15., 30.)        # default gate (ms) of the Off shots' gated TOF that normalises the difference
# fits of the differences (the ratio is always fitted with the exponential decay)
FIT_NONE, FIT_EXP, FIT_GAUSS = "No fit", "Exponential", "Gaussian"
FIT_CHOICES = [FIT_NONE, FIT_EXP, FIT_GAUSS]


class DurationTab(ModeTab):
    NAME = "Duration"
    KEY = "duration"
    KEYWORD = "Duration"
    DESCRIPTION = ("V0 duration scans: gated On/Off ratio against slowing duration, "
                   "fitted with A exp(-t/tau) + C, as Duration_batch_SL.py.")
    SETTINGS = [
        ("--", "Gates (ms)"),
        ("SigStart", "Signal start", "float", 24),
        ("SigEnd", "Signal end", "float", 30),
        ("BkgStart", "Background start", "float", 70),
        ("BkgEnd", "Background end", "float", 78),
        ("detector", "Detector", "int", 0, "TOF channel (0 = first, usually the PMT)"),
        ("FourShot", "4-shot pattern (YAG Off background)", "bool", False,
         "Scans with YAG On and Off shots (saved as detectors 0 and 1): the background of each shot is "
         "its YAG Off shot in the same gate, instead of the background gate"),
        ("--", "Fits"),
        ("BR", "Branching ratio", BR_CHOICES, BR_CHOICES[0],
         "Branching ratio back into the cycle, for the scattering rate -1/(tau ln BR)"),
        ("Weighted", "Weighted group fits", "bool", True,
         "Group fits are weighted by the standard error of the averaged scans (absolute sigma)"),
        ("UseIndivP0", "Group fit starts from scan fits", "bool", True,
         "Initial guess of a group fit = mean of the good individual fits of its scans"),
        ("p0_default", "Default guess A, tau, C", "floats", "0.5, 2500, 0.5"),
        ("Exclude", "Exclude scans", "text", "",
         "Scans to leave out of the averages, e.g. 003_0, 004_0"),
    ]
    GROUPS = (("Group", "File IDs"),
              "File IDs averaged together, e.g. 002, 003. No groups: all scans with a good fit are averaged.")

    def build(self):
        self.add_tof_page()
        page = self.add_page("Scan", self.render_scan)
        page.add_combo("scan", "Scan")
        self._add_y_controls(page)
        page = self.add_page("All scans", self.render_all)
        page.add_combo("file", "File", arrows=True)
        self._add_y_controls(page)
        page = self.add_page("Compare between groups", self.render_groups)
        self._add_y_controls(page)
        page.add_text("order", "Legend order", placeholder="e.g. 3, 1, 2", tip=LEGEND_ORDER_TIP)
        page.add_text("x cursor", "x cursor", placeholder="e.g. 1000", width=90,
                      tip="Solid black vertical lines at these x values (μs), separated by commas. "
                          "Press Enter to apply")
        page.add_text("y cursor", "y cursor", placeholder="e.g. 0.5", width=90,
                      tip="Solid black horizontal lines at these y values, separated by commas. "
                          "Press Enter to apply")
        self.add_table("scans", "Scan fits")
        self.add_table("groups", "Group fits")
        self.plot_tabs.setCurrentIndex(3)

    @staticmethod
    def _add_y_controls(page):
        page.add_combo("y", "y")
        page.set_items("y", Y_CHOICES)
        page.selectors["y"].setToolTip(
            "Ratio On/Off; difference On-Off of the gated TOFs (V.ms); or that difference divided by the "
            "Off shots' gated TOF in the normalisation gate")
        tip = "Gate (ms) of the Off shots' gated TOF that normalises the difference"
        page.add_dspin("norm start", "Norm. gate (ms)", 0, 1000, NORM_GATE[0], decimals=1, tip=tip)
        page.add_dspin("norm end", "to", 0, 1000, NORM_GATE[1], decimals=1, tip=tip)
        page.add_combo("fit", "Fit")
        page.set_items("fit", FIT_CHOICES)
        page.selectors["fit"].setToolTip(
            "Fit of the difference and normalised difference: none, exponential decay A exp(-t/tau) + C, "
            "or Gaussian. The ratio is always fitted with the exponential decay")

    def check_scan(self, arrays):
        p = arrays["settings"]["output plugin"] or ""
        if "PGOutputPlugin" not in p:
            return "doesn't look like a duration scan (%s)" % p.split(".")[-1]
        four = "FourShot" in (arrays["settings"]["pattern plugin"] or "")
        try:
            ticked = self.settings()["FourShot"]
        except (ValueError, KeyError):
            ticked = None
        if ticked is False and four:
            return "is a 4-shot scan - tick '4-shot pattern' to use its YAG Off shots as background"
        if ticked and not four:
            return "isn't a 4-shot scan - untick '4-shot pattern'"
        return ""

    # ------------------------------------------------------------ analysis
    def analyse(self, s):
        BR = sum(B[:BR_CHOICES.index(s["BR"]) + 1])
        exclude = set(data.parse_ids(s["Exclude"]))
        p0_default = s["p0_default"] or [0.5, 2500., 0.5]
        if len(p0_default) != 3:
            raise ValueError("Default guess needs 3 numbers: A, tau, C")

        scans = {}
        for label, arrays in self.scans.items():
            if s["FourShot"]:
                R = EDM.FourShotGatedOnOff(arrays, s["SigStart"], s["SigEnd"])
            else:
                R = EDM.GatedOnOff(arrays, s["SigStart"], s["SigEnd"], s["BkgStart"], s["BkgEnd"],
                                   s["detector"])
            x = np.asarray(arrays["scan params"], dtype=float)
            end = arrays["settings"]["end"] or np.max(x)
            # DurationRunSingle: unweighted, p0 = [1, end/3, 0]
            fit = EDM.FitDecay(x, R["ratio"], [1., end/3, 0.])
            rate = EDM.ScatteringRate(fit["best fit"][1], fit["error"][1], BR)
            scans[label] = dict(R, x=x, fit=fit, rate=rate)
            print("%s: tau = %.5g +- %.4g us%s" % (label, fit["best fit"][1], fit["error"][1],
                                                  "" if fit["ok"] else "  (bad fit, not averaged)"))

        # The passes of each file, averaged and fitted (All scans page)
        files = {}
        for label in scans:
            files.setdefault(data.label_id(label), []).append(label)
        file_results = {}
        for fid, labels in files.items():
            members = [l for l in labels if l not in exclude]
            file_results[fid] = dict(labels=labels, excluded=[l for l in labels if l in exclude],
                                     average=self._average(members, scans, s, p0_default, BR, quiet=True))

        if s["groups"]:
            groups = [(name, data.parse_ids(ids)) for name, ids in s["groups"]]
        else:
            groups = [("All good fits", None)]

        group_results = {}
        for name, ids in groups:
            members = [l for l in scans
                       if (ids is None and scans[l]["fit"]["ok"]) or
                       (ids is not None and data.label_id(l) in ids)]
            for l in [m for m in members if m in exclude]:
                print("Excluding %s from %s" % (l, name))
            members = [m for m in members if m not in exclude]
            if not members:
                print(name + ": no scans left - skipped")
                continue
            g = self._average(members, scans, s, p0_default, BR, name)
            if g is None:
                continue
            group_results[name] = g
            fit = g["fit"]
            print("%s (%s): tau = %.5g +- %.4g us%s" % (name, ", ".join(members), fit["best fit"][1],
                                                       fit["error"][1], "" if fit["ok"] else " (bad fit)"))
        self._off_cache = {}
        return {"scans": scans, "files": file_results, "groups": group_results, "BR": BR}

    @staticmethod
    def _average(members, scans, s, p0_default, BR, name="", quiet=False):
        """Mean ratio of the scans members, its standard error and decay fit;
        None if there are none or they have different scan points"""
        if not members:
            return None
        n_points = {len(scans[m]["x"]) for m in members}
        if len(n_points) > 1:
            if not quiet:
                print(name + ": scans have different numbers of points %s - skipped" % sorted(n_points))
            return None
        x = scans[members[0]]["x"]
        p0 = p0_default
        if s["UseIndivP0"]:
            good = [m for m in members if scans[m]["fit"]["ok"]] or \
                   [m for m in members if np.all(np.isfinite(scans[m]["fit"]["best fit"]))]
            if good:
                p0 = np.mean([scans[m]["fit"]["best fit"] for m in good], axis=0)
        avg, sem, fit = EDM.AverageDecayGroup([scans[m]["ratio"] for m in members], x, p0, s["Weighted"])
        rate = EDM.ScatteringRate(fit["best fit"][1], fit["error"][1], BR)
        return dict(members=members, x=x, avg=avg, sem=sem, fit=fit, rate=rate)

    def fill_tables(self):
        rows = []
        for label, r in self.results["scans"].items():
            f, e = r["fit"]["best fit"], r["fit"]["error"]
            settings = self.scans[label]["settings"]
            rows.append({"scan": label, "points": len(r["x"]), "shots/point": settings["shotsPerPoint"],
                         "tau (us)": f[1], "tau err": e[1], "A": f[0], "A err": e[0],
                         "C": f[2], "C err": e[2], "good fit": r["fit"]["ok"],
                         "scattering rate (MHz)": r["rate"][0], "rate err": r["rate"][1]})
        self.tables["scans"].set_rows(rows)
        rows = []
        for name, g in self.results["groups"].items():
            f, e = g["fit"]["best fit"], g["fit"]["error"]
            rows.append({"group": name, "scans": " ".join(g["members"]),
                         "tau (us)": f[1], "tau err": e[1], "A": f[0], "A err": e[0],
                         "C": f[2], "C err": e[2], "weighted": g["fit"]["weighted"],
                         "good fit": g["fit"]["ok"], "BR": self.results["BR"],
                         "scattering rate (MHz)": g["rate"][0], "rate err": g["rate"][1]})
        self.tables["groups"].set_rows(rows)

    # ------------------------------------------------------------ y quantities
    def off_gated(self, label, start, end):
        """Off shots' gated TOF (ms.V) in the gate start-end at each point, and
        its standard error, background-subtracted as the analysis (YAG Off
        shots, or the background gate)"""
        key = (label, start, end)
        if key not in self._off_cache:
            s, arrays = self.last_settings, self.scans[label]
            if s["FourShot"]:
                R = EDM.FourShotGatedOnOff(arrays, start, end)
            else:
                R = EDM.GatedOnOff(arrays, start, end, s["BkgStart"], s["BkgEnd"], s["detector"])
            self._off_cache[key] = (R["off"], R["off err"])
        return self._off_cache[key]

    def y_curve(self, label, page):
        """y and its error at each point of a scan, for the page's y choice"""
        r = self.results["scans"][label]
        mode = page.value("y")
        if mode == Y_RATIO:
            return r["ratio"], r["ratio err"]
        diff = r["on"] - r["off"]
        diff_err = np.sqrt(r["on err"]**2 + r["off err"]**2)
        if mode == Y_DIFF:
            return diff, diff_err
        off, off_err = self.off_gated(label, *self.norm_gate(page))
        return EDM.RatioWithError(diff, diff_err, off, off_err)

    @staticmethod
    def norm_gate(page):
        return tuple(sorted((page.value("norm start"), page.value("norm end"))))

    def y_label(self, page):
        mode = page.value("y")
        if mode == Y_NORM:
            lo, hi = self.norm_gate(page)
            return "(On-Off) / Off gated TOF %g-%g ms" % (lo, hi)
        return {Y_RATIO: "On/Off ratio", Y_DIFF: "On-Off difference (V.ms)"}[mode]

    @staticmethod
    def fit_kind(page):
        """The fit of the page's y: the ratio is always the exponential decay"""
        page.selectors["fit"].setEnabled(page.value("y") != Y_RATIO)
        return FIT_EXP if page.value("y") == Y_RATIO else page.value("fit")

    @staticmethod
    def fit_curve(x, y, kind, ratio=False, sigma=None, absolute_sigma=False, p0=None):
        """Fit of a y curve: exponential decay (tools.exp_decay) or Gaussian
        (tools.Gaussian_FWHM), None for no fit. The ratio's decay starts from
        the usual guess [1, end/3, 0]; otherwise the guess comes from the data."""
        if kind == FIT_NONE:
            return None
        x, y = np.asarray(x, float), np.asarray(y, float)
        order = np.argsort(x)
        xs, ys = x[order], y[order]
        if kind == FIT_EXP:
            if p0 is None:
                p0 = [1., np.max(x)/3, 0.] if ratio else [ys[0] - ys[-1], np.max(x)/3, ys[-1]]
            fit = EDM.FitDecay(x, y, p0, sigma=sigma, absolute_sigma=absolute_sigma)
        else:
            base = np.median(ys)
            i = int(np.argmax(np.abs(ys - base)))
            p0 = p0 if p0 is not None else [ys[i] - base, xs[i], (xs[-1] - xs[0])/4, base]
            fit = EDM.FitModel(tools.Gaussian_FWHM, x, y, p0, ["amplitude", "centre", "FWHM", "offset"],
                               sigma=sigma, absolute_sigma=absolute_sigma)
        fit["kind"] = kind
        return fit

    def average_curves(self, members, page):
        """Point-by-point mean of the page's y of the scans members, its
        standard error and fit (weighted by the standard error as the groups)"""
        x = self.results["scans"][members[0]]["x"]
        ys = [self.y_curve(m, page)[0] for m in members]
        avg, sem = EDM.MeanAndSEM(np.asarray(ys, float), axis=0)
        sigma = sem if len(ys) > 1 and np.all(sem > 0) else None
        fit = self.fit_curve(x, avg, self.fit_kind(page), sigma=sigma,
                             absolute_sigma=self.last_settings["Weighted"] and sigma is not None)
        rate = None
        if fit is not None and fit["kind"] == FIT_EXP:
            rate = EDM.ScatteringRate(fit["best fit"][1], fit["error"][1], self.results["BR"])
        return dict(members=members, x=x, avg=avg, sem=sem, fit=fit, rate=rate)

    # ------------------------------------------------------------ plots
    def xlabel(self, label):
        param = self.scans[label]["settings"]["pg param"]
        if param in (None, "v0Duration", "DurationV0"):
            return "V0 slowing duration (μs)"
        return str(param)

    def render_scan(self, page, fig):
        label = page.value("scan")
        if label not in self.results["scans"]:
            show_message(fig, "No scan")
            return
        r = self.results["scans"][label]
        s = self.last_settings
        ax1, ax2 = fig.subplots(2, 1, sharex=True)
        ax1.errorbar(r["x"], r["on"], yerr=r["on err"], fmt=".", color=color(0), label="Slowing On")
        ax1.errorbar(r["x"], r["off"], yerr=r["off err"], fmt=".", color=color(1), label="Slowing Off")
        ax1.set_ylabel("Gated LIF (ms.V)")
        ax1.set_title("%s, %g-%g ms gate%s, %s shots per point" % (
            label, s["SigStart"], s["SigEnd"], ", YAG Off background" if s["FourShot"] else "",
            self.scans[label]["settings"]["shotsPerPoint"]))
        ax1.legend()
        mode = page.value("y")
        kind = self.fit_kind(page)
        y, y_err = self.y_curve(label, page)
        fit = r["fit"] if mode == Y_RATIO else self.fit_curve(r["x"], y, kind)
        ax2.plot(r["x"], y, ".", color=color(0), label={Y_RATIO: "On/Off", Y_DIFF: "On-Off",
                                                         Y_NORM: "(On-Off)/Off"}[mode])
        self._fit_line(ax2, r["x"], fit, color(0))
        ax2.set_xlabel(self.xlabel(label))
        ax2.set_ylabel(self.y_label(page))
        ax2.legend()

    @staticmethod
    def _fit_line(ax, x, fit, c, prefix=""):
        if fit is None:
            return
        f, e = fit["best fit"], fit["error"]
        if not np.all(np.isfinite(f)):
            ax.plot([], [], " ", label=prefix + "%s fit failed" % fit.get("kind", FIT_EXP).lower())
            return
        bad = "" if fit["ok"] else " (bad fit)"
        if fit.get("kind", FIT_EXP) == FIT_GAUSS:
            span = np.linspace(np.min(x), np.max(x), 500)
            ax.plot(span, tools.Gaussian_FWHM(span, *f), color=c, linestyle="-" if fit["ok"] else ":",
                    label=prefix + "centre %.5g ± %.3g μs, FWHM %.4g μs%s" % (f[1], e[1], abs(f[2]), bad))
            return
        span = np.linspace(min(0, np.min(x)), np.max(x), 500)
        ax.plot(span, tools.exp_decay(span, *f), color=c, linestyle="-" if fit["ok"] else ":",
                label=prefix + r"$\tau$ = %.5g ± %.3g μs%s" % (f[1], e[1], bad))

    def selector_items(self, name):
        if name == "y":
            return Y_CHOICES
        if name == "fit":
            return FIT_CHOICES
        if name == "file" and self.results is not None:
            return list(self.results["files"].keys())
        return super().selector_items(name)

    def render_all(self, page, fig):
        """The passes of one file in grey, their average with its standard
        error band and fit in colour"""
        fid = page.value("file")
        if fid not in self.results["files"]:
            show_message(fig, "No file")
            return
        f = self.results["files"][fid]
        scans = self.results["scans"]
        mode = page.value("y")
        curves = {l: self.y_curve(l, page) for l in f["labels"]}
        avg = f["average"]
        self.fit_kind(page)
        if avg is not None and mode != Y_RATIO:
            # the same passes averaged (and fitted, if chosen) in the chosen y
            avg = self.average_curves(avg["members"], page)
        ax = fig.add_subplot()
        if len(f["labels"]) > 1:
            passes = [l for l in f["labels"] if l not in f["excluded"]]
            for k, label in enumerate(passes):
                ax.plot(scans[label]["x"], curves[label][0], ".-", color="0.75", lw=0.8, ms=5, zorder=1,
                        label="passes" if k == 0 else None)
        for k, label in enumerate(f["excluded"]):
            ax.plot(scans[label]["x"], curves[label][0], "x", color="0.75", ms=5, zorder=1,
                    label="excluded" if k == 0 else None)
        if avg is not None:
            n = len(avg["members"])
            if n > 1:
                ax.plot(avg["x"], avg["avg"], "o", ms=4, color=color(0), zorder=3, label="average of %d passes" % n)
                ax.fill_between(avg["x"], avg["avg"] - avg["sem"], avg["avg"] + avg["sem"], color=color(0),
                                alpha=0.3, lw=0, zorder=2, label="standard error")
            else:
                # one scan (e.g. loaded without passes): error bars from the shots
                r = scans[avg["members"][0]]
                y, y_err = curves[avg["members"][0]]
                ax.errorbar(r["x"], y, yerr=y_err, fmt="o", ms=4, color=color(0), zorder=3,
                            label=avg["members"][0])
            self._fit_line(ax, avg["x"], avg["fit"], color(0))
            if avg["rate"] is not None and avg["fit"]["ok"]:
                rate, rate_err = avg["rate"]
                ax.text(0.98, 0.98, "scattering rate %.4g ± %.2g MHz (BR = %.5f)" % (rate, rate_err, self.results["BR"]),
                        transform=ax.transAxes, ha="right", va="top", fontsize=9)
        elif len(f["excluded"]) < len(f["labels"]):
            ax.text(0.5, 0.98, "Passes have different scan points - not averaged", transform=ax.transAxes,
                    ha="center", va="top", fontsize=9, color="0.3")
        ax.set_xlabel(self.xlabel(f["labels"][0]))
        ax.set_ylabel(self.y_label(page))
        ax.set_title("%s: %d pass%s%s, %g-%g ms gate%s" % (
            fid, len(f["labels"]), "" if len(f["labels"]) == 1 else "es",
            " (%d excluded)" % len(f["excluded"]) if f["excluded"] else "",
            self.last_settings["SigStart"], self.last_settings["SigEnd"],
            ", YAG Off background" if self.last_settings["FourShot"] else ""))
        ax.legend(fontsize=8, loc="lower left")

    @staticmethod
    def cursor_values(text):
        """Numbers in a cursor box (comma or space separated) and the bits that aren't numbers"""
        values, bad = [], []
        for token in text.replace(";", ",").replace(",", " ").split():
            try:
                values.append(float(token))
            except ValueError:
                bad.append(token)
        return values, bad

    def render_groups(self, page, fig):
        groups = self.results["groups"]
        if not groups:
            show_message(fig, "No groups to show - check the group file IDs and exclusions")
            return
        mode = page.value("y")
        self.fit_kind(page)
        ax = fig.add_subplot()
        # the groups drawn (so listed) in the order asked; each keeps its colour
        names = list(groups)
        order, bad = legend_order(names, page.value("order"))
        for i in order:
            name, g = names[i], groups[names[i]]
            if mode != Y_RATIO:
                g = self.average_curves(g["members"], page)
            ax.plot(g["x"], g["avg"], ".", color=color(i),
                    label="%s (%d scan%s)" % (name, len(g["members"]), "" if len(g["members"]) == 1 else "s"))
            if len(g["members"]) > 1:
                ax.fill_between(g["x"], g["avg"] - g["sem"], g["avg"] + g["sem"], color=color(i), alpha=0.3)
            self._fit_line(ax, g["x"], g["fit"], color(i))
        notes = ["legend order: no group matches %s" % ", ".join(bad)] if bad else []
        for axis in ("x", "y"):
            values, wrong = self.cursor_values(page.value(axis + " cursor"))
            for v in values:
                (ax.axvline if axis == "x" else ax.axhline)(v, color="k", linewidth=1, linestyle="-")
            if wrong:
                notes.append("%s cursor: not numbers %s" % (axis, ", ".join(wrong)))
        ax.set_xlabel(self.xlabel(groups[next(iter(groups))]["members"][0]))
        ax.set_ylabel(self.y_label(page))
        fitted = self.fit_kind(page) != FIT_NONE
        ax.set_title("Averaged pumping curves%s, %g-%g ms gate%s" % (
            " with weighted fit" if self.last_settings["Weighted"] and fitted else "",
            self.last_settings["SigStart"], self.last_settings["SigEnd"],
            ", YAG Off background" if self.last_settings["FourShot"] else "") +
            ("\n" + "; ".join(notes) if notes else ""))
        ax.legend(fontsize=8)
