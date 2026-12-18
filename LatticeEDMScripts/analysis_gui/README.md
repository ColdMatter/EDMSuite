# LatticeEDM analysis GUI

A window for the standard analyses of ScanMaster data, built on
`LatticeEDM_analysis_library.py`. It follows the batch scripts in
`analysis scripts/`, which are unchanged and still work as before.

| Tab | Data | Follows |
|---|---|---|
| Duration | v0Duration scans, 2-shot On/Off | `Duration_batch_SL.py` |
| Setpoint scan | TCL setpoint (V) or WM lock (GHz from an offset) scans, 2-shot On/Off | `setpointScan_batch_SL.py` |
| Slowing (4-shot) | setpoint scans with slowing On/Off and YAG On/Off shots | `setpointScanONOFF_4shot_batch_SL.py` |
| TOF collector | nothing scanned, On/Off statistics (2- or 4-shot) | `TOFcollectorONOFF_SL.py`, `TOFcollectorONOFF_4shot_batch_SL.py` |

## Starting it

* **Desktop shortcut** (once per computer): with the Python you analyse data
  with (Spyder's), run from `LatticeEDMScripts`

      python -m analysis_gui.shortcut

  This puts "LatticeEDM Analysis" on the desktop. It starts the GUI with that
  Python's `pythonw.exe`, without a console window.
* Or double-click `LatticeEDM Analysis.pyw` (if .pyw files open with that Python),
* or run `python -m analysis_gui` from `LatticeEDMScripts`.

It uses the code in the repository as it is, so a `git pull` or an edit of the
library takes effect the next time it starts. Nothing needs building.

## Using it

1. **Data folder** at the top: usually a date, e.g. `...\data\Oct 2026\26`.
   It starts at the data drive of `data_locations.json`.
2. In a tab, the **keyword** picks the files (`Duration` matches
   `*Duration*.zip`). **File IDs** is the `sele` list. Leave it empty to load every
   matching file, or tick files in the list. **Load each pass** is `LoadPasses`.
3. **Load** reads the files in the background. Big files take a few seconds
   each (the .NET reader is the slow part). Loaded files are kept in memory, so
   changing a gate and pressing **Run analysis (F5)** is quick.
   *File → Forget loaded files* frees the memory.
4. **Groups** play the part of the `types` dictionaries of the scripts. In the
   Slowing tab, `004+005, 012` averages 004 and 005 together and fits 012 on its own.
5. Every plot has the matplotlib toolbar (zoom, save). Result tables can be
   copied (Ctrl+C, pastes into Excel/Origin) or exported to CSV.
6. **Gates from file** fills in the gates ScanMaster saved with the scan.

The **log** at the bottom shows everything the library prints, including
skipped scans and failed fits. Settings, groups and the folder are
remembered between sessions.

## Where the code is

* `LatticeEDM_analysis_library.py`, section *Shared processing functions*:
  the calculations, as numpy functions with no plotting, usable from scripts
  too (`EDM.ExtractScanArrays(scan)`, then e.g. `EDM.GatedOnOff(...)`).
* `analysis_gui/modes/*.py`: one file per tab (settings, analysis, plots).
* `Tests/test_analysis_*.py`: the functions on synthetic scans, the tabs
  offscreen, and agreement with the original library functions on real files.

## Differences from the scripts

The numbers are the same as the scripts' except here:

* **Error bars** of gated TOFs are the standard error over the shots of a
  point, in ms.V. The Duration and Setpoint ratios also get error bars.
* **Duration**: the scattering rate error is σ_τ/(τ²|ln BR|).
  With no groups, all scans with good fits are averaged and fitted like a group.
  *4-shot pattern (YAG Off background)*: for scans with YAG On and Off shots
  (detectors 0 and 1), each shot's background is its YAG Off shot in the same
  gate instead of the background gate. The Scan, All scans and Compare between
  groups pages have a *y* choice above the graph: the On/Off ratio, the
  difference On-Off (V.ms), or that difference divided by the Off shots'
  gated TOF in *Norm. gate* (15-30 ms by default; background subtracted the
  same way). The ratio is fitted with the exponential decay as always; the
  differences are fitted as chosen in *Fit*: none (default), exponential decay
  or Gaussian (centre and FWHM in the legend). The fit tables stay on the
  ratio. Compare between groups also has *Legend order*, as Slowing (4-shot) >
  Compare: positions or group names, comma-separated; each group keeps its
  colour and its fit entry.
  *x cursor* and *y cursor* draw solid black vertical / horizontal lines at the
  values typed (μs for x, the y axis's units for y; several separated by
  commas; Enter to apply).
* **Setpoint scan**: each scan decides its own x axis (the script uses the
  last file's). Stacked data are binned on the plotted x axis, in its units, with
  bins centred on the scan points. The default bin width is the scan step.
  *Exclude scans* also applies to the average over passes.
  *Show* (in the settings, and as a shortcut above the Average and Stacked
  pages, which runs the analysis again) picks what is averaged, stacked,
  binned and fitted: the gated On and Off signals as separate traces
  (default; each gets its own Gaussian fit), their On/Off ratio, or the
  On-Off difference (ms.V). The Average and Binned data tables follow it:
  `ratio`/`SEM` or `On-Off (ms.V)`/`SEM` for one curve, and
  `On gated LIF (ms.V)`, `... err`, `Off gated LIF (ms.V)`, `... err` for
  On and Off (read by the Deconvolution tab as On and Off shots). The Gaussian
  fit table has a row per curve.
  *Ignore Off shots* analyses scans with no Off shots (no YAG off, no slowing
  off): the gated On signal (ms.V) takes the place of the On/Off ratio in every
  plot, table and fit. Without it, such a scan stops with a message saying so.
* **TOF collector**: each TOF has the mean of its background window
  subtracted (the script uses one sample at the window start). Errors are
  std/√N, and the ratio SEM is std/√(points) (the script uses std/points).
  The On-Off difference errors (TOF and gated) use the paired shots, and the
  moving-average error bands are taken shot by shot, as
  `TOFcollectorONOFF_4shot_batch_SL.py`. The *vs slowing time* page plots the
  gated On-Off difference and the On/Off ratio of the overlay files against the
  slowing time saved in each file (`pg:v0Duration`).
* **Slowing (4-shot)**: the same as the script. Every group in the table is
  shown on the Compare and TOFs-in-range pages.
  *Relative frequency* on the Scan fit and Group fit pages plots against the
  probe frequency relative to the rest frame (MHz) instead of the velocity:
  df = -v cos(angle) f0/c with the WM, or -v cos(angle)/wavelength with the
  TCL setpoints (i.e. (setpoint - zero-velocity setpoint) x TCL calibration).
  *Normalised* on the Group fit and Compare pages switches between the normalised gated
  TOF (offset removed, divided by the Off fit's amplitude) with its fits and
  the raw gated TOF (ms.V) with the Gaussian fits to it; the centres, widths
  and peak shift are the same either way.
  The Compare page also has *Relative frequency*, as on the fit pages,
  *Off shots* (untick to hide the Off points and fits) and *Legend order*:
  positions in the default order (1 = first) or group names (the start is
  enough), comma-separated, e.g. `3, 1` or `013, 011`; groups not listed
  follow in their usual order. Press Enter to apply.
* **Deconvolution analysis**: no Run button - two data panels load CSV files
  (keywords `perpProbe` and `angledProbe`) exported by the other tabs, e.g.
  Slowing (4-shot) > Group gated TOFs. x is the `relativeFreq (MHz)` column
  (or `x (MHz)`); On/Off column pairs (`On gated TOF`/`Off gated TOF`,
  `On normalised`/...) are the On and Off shots, with their `err` columns;
  a CSV without them gives one curve per other numeric column (error `SEM`).
  Files with `type`/`file IDs` columns give one spectrum per group.
  *Files* on each panel switches it to **ScanMaster scans (.zip)**: 4-shot
  scans are read directly (in the background, as the other tabs) and turned
  into the same spectra as Slowing (4-shot) > Group gated TOFs: gated TOFs
  (YAG On - YAG Off) in the gate of the *ScanMaster scans* box, the passes of
  each file averaged with their standard errors (a single scan gets the
  error over its shots), normalised to the Off fit, against the relative
  frequency (setpoint - zero setpoint) x TCL calibration (or from the WM).
  Each panel has its own zero setpoint; the perpendicular one only matters
  with *Centre kernel at 0 MHz* unticked. *Groups* averages files together
  (`004+005, 012`); empty gives one spectrum per file. Changing a setting
  or the groups updates the spectra without reading the files again. Pages:
  PerpProbeSpectrum, AngledProbeSpectrum (On/Off shots) and Overlay (both
  angled curves and one perpendicular curve, optionally normalised to peak);
  the Overlay data table holds what is plotted, for export.
  The **Deconvolution** page deconvolves the angled On and Off shots by the
  perpendicular spectrum, with no shape assumed. *Signal*: signal (ms.V),
  the first non-normalised signal of each file (e.g. gated TOF, or a
  Setpoint export's On signal), or normalised. The kernel is the
  perpendicular spectrum's Off shots (its only curve if it has no On/Off). *Method*: Richardson-Lucy
  (iterative, non-negative, keeps the area) or Tikhonov (non-negative least
  squares weighted by the errors, with a smoothness penalty). *Auto (chi2)*
  stops Richardson-Lucy at the first iteration where the reconvolved curve
  matches the data within their errors (chi-squared per point <= 1) - or,
  if it can't get there, once chi-squared stops improving (flagged in the
  title: the errors may be underestimated) - and sets
  Tikhonov's smoothing to the largest that still fits (chi-squared per point
  = 1); chi2/point is shown in the title. *Bootstrap runs* repeats the
  deconvolution with the angled data and the perpendicular spectrum jittered
  within their errors (iterations / smoothing held) and shades the 16-84 %
  band; the band is also in the Deconvolution data table.
  *Angled background (%)* (Off by default) subtracts a flat background
  from the angled spectrum before it is deconvolved: the mean of its lowest
  this % of values, as the kernel baseline. It is estimated again in every
  bootstrap run, so its scatter is in the band; the level removed is in the
  title and the Deconvolution data table. With Richardson-Lucy, points
  that go below 0 after the subtraction are set to 0 (counted in the title).
  The **Comparison** page shows the On shots of every angled spectrum ticked
  in *Angled spectra* (all loaded groups, from every loaded angled CSV): the
  data with their reconvolved estimates (top) and the deconvolved
  distributions (bottom, frequency and velocity axes as the Deconvolution
  page), deconvolved with the Deconvolution page's kernel, signal and method
  settings. *Off average* (on by default) adds, in black, the Off shots
  averaged point by point over the spectra shown (on the first one's x,
  errors propagated from theirs, or the scatter between them if any has
  none), deconvolved the same way, as the unslowed reference. All curves get
  the same *Bootstrap runs* error bands (16-84 %) when it is
  on. The Comparison data table holds the deconvolved curves, and their
  bands, for export. The band needs errors on the angled data or the
  kernel (from groups of 2 or more scans); the title says when there are
  none. The
  kernel is the perpendicular curve less a flat baseline - the mean of its
  lowest *Kernel baseline (%)* of values, 20% by default - cut where the peak
  first falls below 1% of its height and normalised to unit sum. The angled
  data are not changed, except that negative points (which the method can't
  take) are set to 0 and counted in the title. The result is shown over the
  angled spectrum's x range: solid where the whole kernel falls on data (fully
  set by the measurement), dashed where it doesn't. *Centre kernel at 0 MHz* (default) puts the result on the angled
  spectrum's relative frequency axis; unticked, the kernel stays at the
  perpendicular line's measured frequency and the result is the shift from
  that line (the same span, moved by the line's position).
