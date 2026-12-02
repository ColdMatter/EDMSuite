# -*- coding: utf-8 -*-
"""
Created on Wed Aug  6 14:15:48 2025

TOF collector analysis, with slowing ON-OFF shots (or B-field up/down)
For 4-shot patterns.
Assuming 2 detectors -- PMT & Photodiode (PD)
- Data saved as 4 "detectors". Each have their own ON-OFF shots
- Detector 1: PMT, YAG ON
- Detector 2: PMT, YAG OFF
- Detector 3: PD, YAG ON
- Detector 4: PD, YAG OFF
Single-file analysis

Edition after Nov 11 2026:
    - 2 detectors only.
    - No photodiode recording now. Detector 2 is recording YAG OFF, the end

See TOFcollectorONOFF_4shot_SL.py for the previous version with PD

@author: sl5119
"""

#%% Import libraries
import sys
import os
import re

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
month = "2026_11"
date = "10"
#blockdrive=datadrive+"\\BlockData\\"

drive = os.path.join(datadrive, month, date, "")# + subfolder
print(drive)

pattern="*TOF*.zip"
files = glob.glob(f'{drive}{pattern}', recursive=True)
print("Matching files: ", [os.path.basename(f) for f in files])
#%% Selection
sele = []#["005", "006", "007", "009"]

#%%
LoadPasses = True

if len(files) > 0:
    print("%g matching files found. Loading"%len(files))
    Data = {}
    fileLabels = []
    Lasers = []
    for i in range(0, len(files)):
        fileLabel = re.split(r'[_]', re.split(r'[\\]', files[i])[-1])[0]
        Laser = re.split(r'[.]', re.split(r'[_]', re.split(r'[\\]', files[i])[-1])[-2])[0]
       
        if len(sele) > 0:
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
SigStart = 35
SigEnd = 50

VariableGates = True
GateDelay = 1 #Gate start time after slowing
GateDuration = 15

#Use YAG-OFF shots for background subtraction

#BkgStart = 37
#BkgEnd = 40

showTOF = True
showDiff = True

#%% Get averaged TOFs over all shots
Figs = {}
FigDiffs = {}
AvgTOFOns = {}
AvgTOFOnerrs = {}
AvgTOFOffs = {}
AvgTOFOfferrs = {}
DiffTOFAll = {}
DiffTOFAvgs = {}
DiffTOFerrs = {}
SlowingTimes = {}

for i in range(0, len(fileLabels)):
    Scan = Data[fileLabels[i]]
    
    #% Print out all params
    Settings = EDM.GetScanSettings(Scan)
    ScanParams = EDM.GetScanParameterArray(Scan)
    print("for file " + fileLabels[i])
    print(Settings)
    
    slowT = Settings['slowing time']/1000 #in ms
    #BkgStartIndex = int(BkgStart * (Settings["sampleRate"]/1000))
    #BkgEndIndex = int(BkgEnd * (Settings["sampleRate"]/1000))
    
    TimeOn, DataOn, TimeOff, DataOff = EDM.GetTOFs(Scan)
    
    # Grouping by ON/OFF and detector
    SlowOnYAGOns = DataOn[0]
    SlowOnYAGOffs = DataOn[1]

    SlowOffYAGOns = DataOff[0]
    SlowOffYAGOffs = DataOff[1]

    # YAG On-Off subtractions
    PPS = Settings['pointsPerScan']
    SPP = Settings['shotsPerPoint']
    TS = PPS * SPP #total shots

    SlowOns = SlowOnYAGOns - SlowOnYAGOffs
    SlowOffs = SlowOffYAGOns - SlowOffYAGOffs
    
    SlowRatios = SlowOns/SlowOffs

    #
    SlowOnsAvg = np.average(SlowOns, axis=0)
    SlowOffsAvg = np.average(SlowOffs, axis=0)
    
    N = SlowOns.shape[0]
    Onerr = np.std(SlowOns, axis=0, ddof=1)/np.sqrt(TS)
    Offerr = np.std(SlowOffs, axis=0, ddof=1)/np.sqrt(TS)
    
    #Add gated TOF calculations here. We need:
        # - Averaged On_gated and Off_gated, with errors
        # - Ratio of On_gated / Off_gated, with errors
        # Make dictionaries for appending and saving these
    
    
    fig = plt.figure()
    plt.plot(TimeOff*1000, SlowOffsAvg, label='Slowing Off', color=colors[0])
    plt.fill_between(TimeOff*1000, SlowOffsAvg-Offerr, SlowOffsAvg+Offerr, 
                     color=colors[0], alpha=0.3)    
    plt.plot(TimeOn*1000, SlowOnsAvg, label='Slowing On', color=colors[1])
    plt.fill_between(TimeOn*1000, SlowOnsAvg-Onerr, SlowOnsAvg+Onerr, 
                     color=colors[1], alpha=0.3)
    plt.title("Averaged TOF with YAG On-Off subtraction"
              +"\n %gms slowing, %g shots total, \n on "%(slowT, TS)
          + date + " " + month + ", " + fileLabels[i])
    plt.xlabel("time (ms)")
    plt.ylabel("Signal (V)")
    plt.legend()
    if showTOF:
        plt.show()
    plt.close()
    
    figdiff = plt.figure()
    DiffShots = SlowOns-SlowOffs
    diff = np.mean(DiffShots, axis=0)
    differr = np.std(DiffShots, axis=0, ddof=1)/np.sqrt(TS)
    plt.plot(TimeOn*1000, diff)
    plt.fill_between(TimeOn*1000, diff+differr,\
                     diff-differr, \
                     alpha=0.3)
    plt.title("Averaged TOF difference with YAG On-Off subtraction"
              +"\n %gms slowing, %g shots total, \n on "%(slowT, TS)
          + date + " " + month + ", " + fileLabels[i])
    plt.xlabel("time (ms)")
    plt.ylabel("PMT signal (V)")
    #plt.xlim(65, 80)
    #plt.ylim(-0.1, 0.5)
    #plt.ylim(np.min(AvgTOFOffs[i])-0.01, np.max(AvgTOFOffs[i])+0.01)
    #plt.legend(loc="upper right", bbox_to_anchor=(1.3, 1.05))
    if showDiff:
        plt.show()
    plt.close()
    
    
    Figs[fileLabels[i]] = fig
    FigDiffs[fileLabels[i]] = figdiff
    AvgTOFOns[fileLabels[i]] = SlowOnsAvg
    AvgTOFOnerrs[fileLabels[i]] = Onerr
    AvgTOFOffs[fileLabels[i]] = SlowOffsAvg
    AvgTOFOfferrs[fileLabels[i]] = Offerr
    DiffTOFAll[fileLabels[i]] = DiffShots
    DiffTOFAvgs[fileLabels[i]] = diff
    DiffTOFerrs[fileLabels[i]] = differr
    SlowingTimes[fileLabels[i]] = slowT

#%% Combine plot
compare = ["004", "008", "009", "010"]
comb = plt.figure()

keys = list(Figs.keys())

MA = 100

for i in compare: 
    for k in keys: 
        if k[:3] == i:

            plt.plot(TimeOn*1000, AvgTOFOns[k], label=k+"On")
            plt.fill_between(TimeOn*1000, AvgTOFOns[k]+AvgTOFOnerrs[k],\
                             AvgTOFOns[k]-AvgTOFOnerrs[k], \
                             alpha=0.3)
            plt.plot(TimeOff*1000, AvgTOFOffs[k],\
                     label=k+"Off")
            plt.fill_between(TimeOff*1000, AvgTOFOffs[k]+AvgTOFOfferrs[k],\
                             AvgTOFOffs[k]-AvgTOFOfferrs[k], \
                             alpha=0.3)
plt.title("Averaged TOF over %g shots, bkg sub, \n on "%\
          (Settings["pointsPerScan"] * Settings["shotsPerPoint"]) +\
              date + " " + month)
plt.xlabel("time (ms)")
plt.ylabel("PMT signal (V)")
#plt.xlim(65, 80)
plt.ylim(-0.01, 0.05)
#plt.ylim(np.min(AvgTOFOffs[i])-0.01, np.max(AvgTOFOffs[i])+0.01)
plt.legend(loc="upper right", bbox_to_anchor=(1.3, 1.05))
plt.show()
plt.close()

#%% Difference
compare = ["008", "009", "010", "011", "012"]

keys = list(Figs.keys())

MA = 1000
C = 0
for i in compare: 
    for k in keys: 
        if k[:3] == i:
            
            slowT = SlowingTimes[k]
            
            diffMA = tools.MovingAverageRows(MA, DiffTOFAll[k])
            diffMAavg = np.mean(diffMA, axis=0)
            diffMAerr = np.std(diffMA, axis=0, ddof=1)/np.sqrt(TS)
            MAtime = tools.MovingAverage(MA, TimeOn*1000)
            
            plt.plot(MAtime, diffMAavg, label="%gms"%slowT, color=colors[C])
            plt.fill_between(MAtime, diffMAavg-diffMAerr,
                             diffMAavg+diffMAerr, color=colors[C], alpha=0.3)
            C += 1
            
plt.title("Averaged TOF Slowing On-Off difference comparison, on "
            + date + " " + month +"\n, probing 15m/s molecules, with moving average of %g"%MA)
plt.xlabel("time (ms)")
plt.ylabel("PMT signal (V)")
plt.xlim(25, 80)
plt.ylim(-0.005, 0.015)
#plt.ylim(np.min(AvgTOFOffs[i])-0.01, np.max(AvgTOFOffs[i])+0.01)
plt.legend(loc="upper right", bbox_to_anchor=(1.3, 1.05))
plt.show()
plt.close()

#%% Gated TOF
"""Gated TOF (ms.V) of each scan point, YAG On-Off subtracted, slowing On and
Off, with EDM.GatedAvgCountsOnOff4Shot (errors over the shots of each point).
It needs the GetTOFsSPP layout [scan point, time sample, shot], so the TOFs
are read again here."""
showGated = False

OnGated = {}
OnGatederr = {}
OffGated = {}
OffGatederr = {}
Ratios = {}
Ratioerrs = {}
GatedDiffs = {}
GatedDifferrs = {}
slow = []

compare = ["008", "009", "010", "011", "012"]

keys = list(Figs.keys())

for i in compare:
    for k in keys:
        if k[:3] == i:
            Scan = Data[k]
            TimeOnSPP, DataOnSPP, TimeOffSPP, DataOffSPP = EDM.GetTOFsSPP(Scan)

            # YAG On - YAG Off, shot by shot
            SlowOnsSPP = DataOnSPP[0] - DataOnSPP[1]
            SlowOffsSPP = DataOffSPP[0] - DataOffSPP[1]
            
            if VariableGates:
                Settings = EDM.GetScanSettings(Scan)
                slowT = Settings['slowing time']/1000 #in ms
                slowStart = Settings ['slowing start']/1000 #in ms
                
                SigStart = slowStart + slowT + GateDelay
                SigEnd = SigStart + GateDuration
                
                print("Using variable gate for "+k+":")
                print("Slowing started at %gms, with duration %gms"%(slowStart, slowT))
                #print("Signal gate starts at $gms, "%SigStart +"finishes at %gms"%SigEnd)
            
            onGated, offGated, onGatederr, offGatederr = \
                EDM.GatedAvgCountsOnOff4Shot(Scan, SlowOnsSPP, SlowOffsSPP,
                                    TimeOnSPP, TimeOffSPP, SigStart, SigEnd)

            # On/Off ratio of each point, averaged over the points
            R = onGated/offGated
            Ravg = np.mean(R)
            Rerr = np.std(R, ddof=1)/np.sqrt(len(R)) if len(R) > 1 else np.nan

            OnGated[k] = onGated
            OnGatederr[k] = onGatederr
            OffGated[k] = offGated
            OffGatederr[k] = offGatederr
            Ratios[k] = Ravg
            Ratioerrs[k] = Rerr
            slow.append(SlowingTimes[k])

            # Gated slowing On-Off difference (ms.V): gate each cycle's
            # difference, then average over all shots, so the error keeps
            # the On/Off pairing (same cycle)
            Tconv = EDM.GetScanSettings(Scan)["Tconv"]
            DiffShotsGated = EDM.GatedShots(SlowOnsSPP - SlowOffsSPP, TimeOnSPP,
                                            SigStart, SigEnd, Tconv=Tconv)  # [point, shot]
            GatedDiffs[k], GatedDifferrs[k] = EDM.MeanAndSEM(DiffShotsGated.ravel(), ddof=1)

            print(k + ": gated On/Off ratio = %.4g +- %.2g"%(Ravg, Rerr))
            print(k + ": gated On-Off difference = %.4g +- %.2g ms.V"%(GatedDiffs[k], GatedDifferrs[k]))

            points = np.arange(len(onGated))
            
            if showGated:
                plt.errorbar(points, onGated, yerr=onGatederr, fmt='.', label="Slowing On")
                plt.errorbar(points, offGated, yerr=offGatederr, fmt='.', label="Slowing Off")
                plt.title("Gated TOF of each scan point, %g-%gms gate, YAG On-Off subtracted"
                          %(SigStart, SigEnd)
                          + "\n %gms slowing, On/Off = %.4g +- %.2g, "
                          %(SlowingTimes[k], Ravg, Rerr) + date + " " + month + ", " + k)
                plt.xlabel("Scan point (in the order taken)")
                plt.ylabel("Gated LIF (ms.V)")
                plt.legend()
                plt.show()
                plt.close()

labels = list(Ratios.keys())
slowTs = np.array([SlowingTimes[k] for k in labels])
R = np.array([Ratios[k] for k in labels])
Rerr = np.array([Ratioerrs[k] for k in labels])

plt.errorbar(slowTs, R, yerr=Rerr, fmt='.', capsize = 5)
plt.xlabel("Slowing time (ms)")
plt.ylabel("Gated On/Off ratio")
plt.title("Gated On/Off ratio, %g-%gms gate, on "%(SigStart, SigEnd) + date + " " + month)
plt.show()
plt.close()

D = np.array([GatedDiffs[k] for k in labels])
Derr = np.array([GatedDifferrs[k] for k in labels])

plt.errorbar(slowTs, D, yerr=Derr, fmt='.', capsize = 5)
plt.axhline(0, color="0.5", linewidth=0.8)
plt.xlabel("Slowing time (ms)")
plt.ylabel("Gated On-Off difference (ms.V)")
if VariableGates:
    plt.title("Gated slowing On-Off difference, variable gates of duration %gms \n"%GateDuration 
              +"starting at %gms after slowing ends, on "%GateDelay
              + date + " " + month)
else:
    plt.title("Gated slowing On-Off difference, %g-%gms gate, on "%(SigStart, SigEnd)
          + date + " " + month)
plt.show()
plt.close()