# -*- coding: utf-8 -*-
"""
Created on Wed Aug  6 14:15:48 2025

To analyse V0 duration measurements.

Copy of Duration_batch_SL.py with variable gates (VariableGates = True):
the signal gate of each scan point starts GateDelay after that point's
slowing pulse ends (v0Start + v0Duration) and lasts GateDuration. The Off
shots of a point use its On shots' gate. See EDM.VariableGateWindows.

Use different cells to process for different purposes:
    - Stacked
    - Averaged over multiple files

@author: sl5119
"""

#%% Import libraries
import sys
import os
import re

# On macOS, pythonnet needs pointing at Mono before anything imports clr
if sys.platform == "darwin":
    from pythonnet import load
    load("mono", libmono="/Library/Frameworks/Mono.framework/Versions/Current/lib/libmonosgen-2.0.dylib")

# Add LatticeEDMScripts (parent of "analysis scripts") to the path so the
# library imports work whatever the working directory or OS
try:
    scriptDir = os.path.dirname(os.path.abspath(__file__))
except NameError:  # __file__ isn't defined when running cells interactively
    scriptDir = os.getcwd()
sys.path.append(os.path.dirname(scriptDir))
import LatticeEDM_analysis_library as EDM

import numpy as np

import glob
import matplotlib.pyplot as plt
from scipy.optimize import curve_fit


import tools as tools

tools.set_plots()

prop_cycle = plt.rcParams['axes.prop_cycle']
colors = prop_cycle.by_key()['color']

#%% Load data
###When we were using OneDrive:
#datadrive=str(os.environ["Onedrive"]+"\\Desktop\\Lattice EDM\\data")
#month="September2025"
#date="29"
#subfolder = ""
#blockdrive=datadrive+"\\BlockData\\"

###When we are using Box:
#datadrive=str(os.environ["Onedrive"]+"\\Desktop\\Lattice EDM\\data")
datadrive = EDM.get_datadrive()  # set per device in data_locations.json
month = "Oct 2026"
date = "21"
#blockdrive=datadrive+"\\BlockData\\"
#
drive = os.path.join(datadrive, month, date, "")# + subfolder
print(drive)

pattern="*Duration*.zip"
files = glob.glob(f'{drive}{pattern}', recursive=True)
print("Matching files: ", [os.path.basename(f) for f in files])

#%% Selection
#sele = ["001", "005", "006", "007", "008", "009", "010", "011", "014", "016"]
sele = ["003", "004", "005", "006", "009"] # leave empty, sele = [], to load all matching files
#%%
LoadPasses = True

if len(files) > 0:
    print("%g matching files found. Loading"%len(files))
    if len(sele) == 0:
        # No selection: select every matching file by its ID
        sele = sorted(set(re.split(r'[_]', os.path.basename(f))[0] for f in files))
        print("No selection - loading all matching files: ", sele)
    Data = {}
    fileLabels = []
    Lasers = []
    for i in range(0, len(files)):
        fileLabel = re.split(r'[_]', os.path.basename(files[i]))[0]
        Laser = re.split(r'[.]', re.split(r'[_]', os.path.basename(files[i]))[-2])[0]
       
       #Use this part if have selections
        for j in range(0, len(sele)):
            if fileLabel == sele[j]:
                print("File "+fileLabel+" selected")
       ###
                if LoadPasses:
                    Scans = EDM.ReadAllScansInZippedXML(files[i])
                    for k in range(0, len(Scans)):
                        Data[fileLabel+"_%g"%k] = Scans[k]
                        print("loaded file " + files[i] + ", scan %g"%k)
                        fileLabels.append(fileLabel+"_%g"%k)
                        Lasers.append(Laser)
                else:
                    Data[fileLabel] = EDM.ReadAverageScanInZippedXML(files[i])
                    print("loaded file " + files[i])
                    fileLabels.append(fileLabel)
                    Lasers.append(Laser)

else:
    print("No matching files.")

#%% Analysis settings
"""Can also read from scan settings (optional, for later)"""
SigStart = 24
SigEnd = 30
BkgStart = 70
BkgEnd = 78

VariableGates = True # True: the gate of each point starts GateDelay after its slowing ends
GateDelay = 1        # ms, gate start after the end of the slowing pulse
GateDuration = 15    # ms
# Off shots use the same gate as the On shots of their point.
# SigStart, SigEnd are ignored with variable gates; the background gate is fixed.

# Passed to every EDM.DurationRunSingle call below
GateArgs = dict(GateDelay=GateDelay, GateDuration=GateDuration) if VariableGates else {}

showTOF = False
shot_for_TOF = 20

showPlots = True

b0 = 0.93178
b1 = 0.06474
b2 = 0.00284
b3 = 0.00010

#%% Check the gate windows
"""Averaged TOFs of one scan with the signal gates of its shortest and
longest durations and the background gate, to check the gates sit on the
signal and stay clear of the background gate and the end of the TOF."""
checkLabel = fileLabels[0]

Scan = Data[checkLabel]
Settings = EDM.GetScanSettings(Scan)
ScanParams = EDM.GetScanParameterArray(Scan)
TimeOnSPP, DataOnSPP, TimeOffSPP, DataOffSPP = EDM.GetTOFsSPP(Scan)

if VariableGates:
    SigStarts, SigEnds = EDM.VariableGateWindows(Settings, ScanParams, GateDelay, GateDuration)
else:
    SigStarts = np.full(len(ScanParams), float(SigStart))
    SigEnds = np.full(len(ScanParams), float(SigEnd))
first, last = np.argmin(ScanParams), np.argmax(ScanParams)

plt.plot(TimeOffSPP*1000, np.mean(DataOffSPP[0], axis=(0, 2)), color=colors[0],
         label="Slowing Off, all points")
plt.plot(TimeOnSPP*1000, np.mean(DataOnSPP[0][first], axis=-1), color=colors[1],
         label="Slowing On, %gus"%ScanParams[first])
plt.plot(TimeOnSPP*1000, np.mean(DataOnSPP[0][last], axis=-1), color=colors[2],
         label="Slowing On, %gus"%ScanParams[last])
plt.axvspan(SigStarts[first], SigEnds[first], color=colors[1], alpha=0.2,
            label="gate, %gus"%ScanParams[first])
plt.axvspan(SigStarts[last], SigEnds[last], color=colors[2], alpha=0.2,
            label="gate, %gus"%ScanParams[last])
plt.axvspan(BkgStart, BkgEnd, color="0.5", alpha=0.2, label="background gate")
plt.title("Gate windows, " + checkLabel)
plt.xlabel("time (ms)")
plt.ylabel("Signal (V)")
plt.legend(bbox_to_anchor=(1.0, 1.0))
plt.show()

#%% Plot and fit each scan file individually
'''Removed fitting. It's definitely not exponential'''

Durations = []
Ratios = []
Diff = []

AllRatios = {}
AllRatioserr = {}
AllDurations = {}
AllDiff = {}
AllDifferr = {}

for i in range(0, len(fileLabels)):  #for i in range(0, len(files)):
    Scan = Data[fileLabels[i]]
    print('For file ' + re.split(r'[\\]', fileLabels[i])[-1])   #files[i]
    Settings = EDM.GetScanSettings(Scan)
    
    ScanParams, Ratio, Ratioerr, diff, differr = EDM.DurationRunSingle(Scan, fileLabels[i],\
                                            SigStart, SigEnd, BkgStart, BkgEnd,\
                                            plotFit=False, plotDiff=True, **GateArgs)
    
    AllRatios[fileLabels[i]] = Ratio
    AllRatioserr[fileLabels[i]] = Ratioerr
    AllDurations[fileLabels[i]] = ScanParams
    AllDiff[fileLabels[i]] = diff
    AllDifferr[fileLabels[i]] = differr
    
    print('\n')
    
#%% Average of the same scan type
BR = b0

DurationAvg = np.average(Durations, axis=0)
RatioAvg = np.average(Ratios, axis=0)
RatioErr = np.std(Ratios, axis=0) / np.sqrt(len(Ratios))

title = "Gated TOF ratio (On/Off) over " +\
   str(Settings["shotsPerPoint"]) + " shots per point \n from " +\
   str(SigStart) + "ms to " + str(SigEnd) + "ms gate " + fileLabel
   
title2 = "Population remaining in X, N=1, v=0 over time. Gated TOF ratio (On/Off)"

fig, fit_results = tools.Fitexp_decay(0, DurationAvg, RatioAvg,\
                    p0=[1., Settings["end"]/3, 0.], xstep=Settings["end"]*1e-3, \
            plot=True, display=True, Toprint=True,\
            title=title2, xlabel="V0 slowing duration (us)", ylabel="ratio",\
                plotErr=True, errY=RatioErr)

fit = fit_results['best fit']
fiterr = fit_results['error']
    
Scat = -1 / (fit[1] * np.log(BR))
Scaterr = -fiterr[1] / (fit[1] * np.log(BR)) / (fit[1]**2 * np.log(BR))
print("\n Scatterint rate (MHz): %.4g +- %.3g"%(Scat, Scaterr))

#%% Selectively average and fit
#(doesn't work) The fit chose forces amplitude + background = 1.0
#Use weighted least square fitting where possible

#types = {#"V3":['007', '010'],
#         "4fv0, R&Q, 1W tot":['001', '006', '009'],
#         "+4fv1, R, 500mW":['005', '008'],
         #"only 4fv1, R, 500mW":['011'],
#         "4fv0, also in OFF shots": ['014'],
#         "+4fv1, also in OFF shots": ['016']}

types = {"-50MHz, 40m/s, no 4fv1": ["003"],
         "-50MHz, 40m/s, +4fv1": ["004"],
         "-37MHz, 30m/s": ["005"],
         "-37MHz, 30m/s, long": ["006"],
         "-20MHz, 14m/s": ["009"]
         }

ExcludeLabels = [] # bad scans to discard manually, e.g. ["002_0"] for the first pass of file 002

keys = list(types.keys())

Avg = {}
ErrComb = {}
Dur = {}
StandardErr = {}

showRatio = False
showDiff = True

tspan = np.arange(0, 17000, 1)

for i in range(0, len(keys)):
    keyList = types[keys[i]]
    toAvg = []
    toAvgKeys = []
    toErrComb = []
    
    for k in keyList:    
        for f in fileLabels: 
            if f[:3] == k:
                if f in ExcludeLabels:
                    print("Excluding " + f + " from " + keys[i])
                    continue
                toAvgKeys.append(f)
                if showRatio:
                    toAvg.append(AllRatios[f])
                    toErrComb.append(AllRatioserr[f])
                if showDiff:
                    toAvg.append(AllDiff[f])
                    toErrComb.append(AllDifferr[f])
                    
    if len(toAvgKeys) == 0:
        print(keys[i] + ": no scans left after exclusions - skipped")
        continue

    avg = np.average(np.array(toAvg), axis=0)
    dur = AllDurations[toAvgKeys[0]]
    errs = np.array(toErrComb)

    combined_err = np.linalg.norm(errs, axis=0)
    
    Avg[keys[i]] = avg
    Dur[keys[i]] = dur
    StandardErr[keys[i]] = combined_err
    
    plt.plot(dur, avg, '.', color=colors[i],
             label=keys[i])# + (" (bad fit)" if badFit else ""))
    plt.fill_between(dur, y1=avg-combined_err, y2=avg+combined_err, alpha=0.3,
                         color=colors[i])

# =============================================================================
#     if not badFit:
#         plt.plot(tspan, tools.exp_decay(tspan, *fit), color=colors[i],
#                  label=r'$\tau=$%.5g+-%.4g $\mu$s'%(fit[1], err[1]))
# =============================================================================

plt.xlabel(r'V0 slowing duration ($\mu$s)')
plt.ylabel('Slowing On-Off difference in LIF (ms.V)')
plt.title('Angled V0 duration scan targeting different velocity classes')
#plt.ylim(0.3, 1.1)
plt.legend(bbox_to_anchor=(1.0, 1.0))
plt.show()

#%% Stacked plots
'''Plotting multiple decay curves on the same plot.

   Change types dictionary for legends.

'''

types = {'004':'004, pump with V0V1V2', 
         '005':'005, pump with V0V1V2 + 610mW of 4fv0',
         '006':'006, pump with V0V1V2 + 330mW of 4fv0'}
PlotFit = {'004':True, '005':True, '006':True}
MovAvg = {'004':False, '005':False, '006':False}

BR = b0 + b1 + b2 + b3

tspan = np.arange(0., 3000, 0.1)

for i in range(0, len(sele)):
    Scan = Data[fileLabels[i]]
    print('For file ' + re.split(r'[\\]', fileLabels[i])[-1]) #files[i]
    Settings = EDM.GetScanSettings(Scan)
    fig, fit_results, ScanParams, Ratio = EDM.DurationRunSingle(Scan, fileLabel,\
                                            SigStart, SigEnd, BkgStart, BkgEnd,\
                                            plotFit=False, **GateArgs)
    
    plt.plot(ScanParams, Ratio, '.', label=types[fileLabels[i]], color=colors[i])
    
    if PlotFit[fileLabels[i]]:
        fit = fit_results['best fit']
        fiterr = fit_results['error']
        
        plt.plot(tspan, tools.exp_decay(tspan, *fit_results['best fit']), color=colors[i],\
                 label="Decay time (μs): %.4g +- %.3g"%(fit[1], fiterr[1]))
        print("\n File " + fileLabels[i] + ", " + types[fileLabels[i]], ": ", fit_results)
        
        Scat = -1 / (fit[1] * np.log(BR))
        Scaterr = -fiterr[1] / (fit[1] * np.log(BR)) / (fit[1]**2 * np.log(BR))
        print("\n Scatterint rate (MHz): %.4g +- %.3g"%(Scat, Scaterr))
        print("\n Decay time (μs): %.4g +- %.3g"%(fit[1], fiterr[1]))
        
        print("\n")

plt.title("V3 pump-back, Aug 20th 2026, 2ms pump duration")
plt.xlabel("V3 pump-back duration (μs)")
plt.ylabel("Population remaining in optical cycle")
plt.legend(bbox_to_anchor=(1.0, 1.1))
plt.show()    

#%% Combine multiple dataset into one
fig, fit_results, ScanParams1, Ratio1 = EDM.DurationRunSingle(Data["005"], fileLabel,\
                                        SigStart, SigEnd, BkgStart, BkgEnd,\
                                        plotFit=False, **GateArgs)
    
fig, fit_results, ScanParams2, Ratio2 = EDM.DurationRunSingle(Data["006"], fileLabel,\
                                        SigStart, SigEnd, BkgStart, BkgEnd,\
                                        plotFit=False, **GateArgs)
    
Combi_ScanParams = np.concatenate((ScanParams1, ScanParams2))
Combi_Ratio = np.concatenate((Ratio1, Ratio2))
#%%
plt.plot(Combi_ScanParams, Combi_Ratio, '.', label="before sorting")

# Get the indices that would sort Combi_ScanParams
sort_indices = np.argsort(Combi_ScanParams)

# Reorder both arrays using those indices
Combi_ScanParams_sorted = Combi_ScanParams[sort_indices]
Combi_Ratio_sorted      = Combi_Ratio[sort_indices]

plt.plot(Combi_ScanParams_sorted, Combi_Ratio_sorted, '.', label="after sorting")
plt.title("Soritng data based on X axis. All points should overlap")
plt.legend()
plt.show()
#%%
MA = 20
MoveAvg_SP = tools.MovingAverage(MA, Combi_ScanParams_sorted)
MoveAvg_R = tools.MovingAverage(MA, Combi_Ratio_sorted)

#Compare set
fig, fit_results, ScanParams, Ratio = EDM.DurationRunSingle(Data["004"], fileLabel,\
                                        SigStart, SigEnd, BkgStart, BkgEnd,\
                                        plotFit=False, **GateArgs)

#plot
plt.plot(ScanParams, Ratio, '.', label="No MW")
plt.plot(MoveAvg_SP, MoveAvg_R, '.', color=colors[1], label="With MW, Move_avg=%g"%MA)

tspan = np.arange(0., 2000, 0.1)
fit, cov = curve_fit(tools.exp_decay, MoveAvg_SP, MoveAvg_R, p0=[1., 1000., 0.5])
err = np.sqrt(np.diag(cov))
print("Variables: ['amplitude', 'lifetime', 'shift']")
print("fit: ", fit)
print("err: ", err)
plt.plot(tspan, tools.exp_decay(tspan, *fit), color=colors[1], \
         label="Decay time (μs): %.4g +- %.3g"%(fit[1], err[1]))

plt.title("MW effect on pumping with Q(0) probe, July 24th 2026")
plt.xlabel("V0 slowing duration (μs)")
plt.ylabel("Population remaining in optical cycle")
plt.legend()

plt.show()


#%% Stacked plots
'''Plotting multiple decay curves on the same plot.

   Change types dictionary for legends.

'''

types = {'019':'With N2 MW', '020':'Without N2 MW'}

BR = b0 + b1

tspan = np.arange(0., 15000., 0.1)

sele = ['019', '020']
#%%
for i in range(0, len(sele)):
    Scan = Data[sele[i]]
    print('For file ' + re.split(r'[\\]', sele[i])[-1])
    Settings = EDM.GetScanSettings(Scan)
    fig, fit_results, ScanParams, Ratio = EDM.DurationRunSingle(Scan, sele[i],\
                                            SigStart, SigEnd, BkgStart, BkgEnd,\
                                            plotFit=False, **GateArgs)
    
    plt.plot(ScanParams, Ratio, '.', label=types[sele[i]], color=colors[i])
    plt.plot(tspan, tools.exp_decay(tspan, *fit_results['best fit']), color=colors[i])
    print("\n File " + sele[i] + ", " + types[sele[i]], ": ", fit_results)
    
    fit = fit_results['best fit']
    fiterr = fit_results['error']
    
    Scat = -1 / (fit[1] * np.log(BR))
    Scaterr = -fiterr[1] / (fit[1] * np.log(BR)) / (fit[1]**2 * np.log(BR))
    print("\n Scatterint rate (MHz): %.4g +- %.3g"%(Scat, Scaterr))
    
    print("\n")

plt.title("V0 Duration scan with P(2) repumps and N=2 MW")
plt.xlabel("V0 slowing duration (μs)")
plt.ylabel("Population remaining in optical cycle")
plt.legend(loc="upper right")
plt.show()    
    
