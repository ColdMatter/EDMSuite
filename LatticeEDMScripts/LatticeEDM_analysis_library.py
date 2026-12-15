#Modified from uedm_analysis_library.py

#% uedm_analysis_libary.py sets up the connection to the SharedCode library and 
# provides a set of analysis functions for data from the ultracold EDM experiment

# import pythonnet
# 1. First, import the CLR module (provided by pythonnet)
import clr
# 2. Tell the runtime to load the core Windows 'System' library
clr.AddReference('System')

import sys
import os
from System.IO import Path
import numpy as np
import git
from matplotlib import pyplot as plt
import pandas as pd
import matplotlib.dates as mdates
import time
import glob
from matplotlib.pyplot import cm
from scipy.special import erfcinv
import datetime

from tkinter import Tk     # from tkinter import Tk for Python 3.x
from tkinter.filedialog import askopenfilename,askopenfilenames

repo = git.Repo(os.path.dirname(os.path.abspath(__file__)), search_parent_directories=True)
RootFolder = repo.working_tree_dir

# Load some system assemblies that we'll need
clr.AddReference("System.Drawing")
clr.AddReference("System.Windows.Forms")
clr.AddReference("System.Xml")


# Import the SharedCode DLLs, assumes you are executing this function from within
# the EDMSuite Git repository
clr.AddReference(Path.GetFullPath(os.path.join(RootFolder, "SEDM4", "Libraries", "SharedCode.dll")))
sys.path.append(os.path.join(RootFolder, "LatticeEDMScripts"))
import tools as tools
import System
import Data
import zipfile

import copy
from scipy.optimize import curve_fit
import json
import platform


#%% Data locations
DataLocationsFile = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data_locations.json")

def get_datadrive(key="datadrive"):
    """
    Returns the data folder for this device (or another path stored under `key`).
    Looks in the LATTICEEDM_DATA environment variable (for key="datadrive" only),
    then data_locations.json under this hostname, then under sys.platform.
    """
    if key == "datadrive" and os.environ.get("LATTICEEDM_DATA"):
        return os.path.normpath(os.path.expanduser(os.environ["LATTICEEDM_DATA"]))
    with open(DataLocationsFile) as f:
        locations = json.load(f)
    hostname = platform.node().lower()
    machines = {name.lower(): paths for name, paths in locations.get("machines", {}).items()}
    for source in (machines.get(hostname, {}), locations.get("defaults", {}).get(sys.platform, {})):
        if key in source:
            path = os.path.normpath(os.path.expanduser(source[key]))
            if not os.path.isdir(path):
                print("Warning: %s for this device (%s) doesn't exist: %s" % (key, hostname, path))
            return path
    raise KeyError("No '%s' for hostname '%s' (platform %s) in %s - add it there"
                   % (key, hostname, sys.platform, DataLocationsFile))


#%% Functions related to Scan objects
def get_scan():
    """
    This code allows importing the file with a GUI window and also fetches relevant.
    """
    root = Tk()
    root.withdraw()
    root.call('wm', 'attributes', '.', '-topmost', True)
    file_paths = askopenfilenames(filetypes=[("Zip files", "*.zip")])
    # file_names = file_path.split("/")[-1]
    # file_dates = " ".join(file_path.split("/")[-3:-1])
    #file_scan_type = file_name.split("_")[1]
    #file_beams_used = file_name.split("_")[2]

    scans = []
    for file_path in file_paths:
        file_name = file_path.split("/")[-1]
        file_date = " ".join(file_path.split("/")[-3:-1])
        scans.append([file_path, file_name, file_date])

    return scans

def GetScanParameterArray(Scan):
    return np.array(Scan.ScanParameterArray)

def GetScanFreqArrayTHz(Scan):
    pointsPerScan = Scan.ScanSettings["out:pointsPerScan"]
    offset = Scan.ScanSettings["analog:offset"]
    f=[]
    
    for i in range(0, pointsPerScan):
        f.append(Scan.Points[i].Analogs[0])
        
    return np.array(f)+offset

def GetScanFreqArrayMHz(Scan):
    fTHz = GetScanFreqArrayTHz(Scan)
    
    f_ini = fTHz[0]
    f_relMHz = (fTHz - f_ini) * 1e6
    
    return f_ini, f_relMHz

def GetSetting(Scan, *keys):
    """Return the first of keys found in Scan.ScanSettings, or None.
    Some settings have been renamed in ScanMaster over time, so pass the
    current name first and older names after it."""
    for key in keys:
        value = Scan.ScanSettings[key]
        if value is not None:
            return value
    return None

def _us_to_ms(value):
    """Convert a pg time setting from us to ms; None (setting not saved) stays None."""
    return None if value is None else value / 1000

def _end_time(start, duration):
    """start + duration, or None if either is missing."""
    if start is None or duration is None:
        return None
    return start + duration

def GetScanSettings(Scan):
    """Extract scan settings. Key names checked against ScanMaster files
    from Oct 2026; older names are kept as fallbacks for older data.
    Settings that a given plugin doesn't save come back as None."""
    pointsPerScan = Scan.ScanSettings["out:pointsPerScan"]
    ScanStart = Scan.ScanSettings["out:start"]
    ScanEnd = Scan.ScanSettings["out:end"]
    channel = Scan.ScanSettings["out:channel"]
    param = Scan.ScanSettings["out:scannedParameter"] # TCL/WM output plugins
    pgParam = Scan.ScanSettings["out:parameter"] # PGOutputPlugin, e.g. v0Duration
    clockFreq = Scan.ScanSettings["pg:clockFrequency"]
    sampleRate = Scan.ScanSettings["shot:sampleRate"]
    shotsPerPoint = Scan.ScanSettings["out:shotsPerPoint"]
    V0time = GetSetting(Scan, "pg:v0Duration", "pg:DurationV0")
    V0start = Scan.ScanSettings["pg:v0Start"]
    detectors = Scan.ScanSettings["shot:channel"]
    V0offtime = Scan.ScanSettings["pg:offShotSlowingDuration"]

    repumpDelay = Scan.ScanSettings["pg:repumpDelay"]
    repumpDuration = Scan.ScanSettings["pg:repumpDuration"]
    shutterslowDelay = Scan.ScanSettings["pg:shutterslowdelay"]
    # Times below are None if the setting isn't in the file (e.g. older data)
    v1v2aomStart = _us_to_ms(Scan.ScanSettings["pg:v1v2aomStart"])
    v1v2aomDuration = _us_to_ms(Scan.ScanSettings["pg:v1v2aomDuration"])
    v1v2aomEnd = _end_time(v1v2aomStart, v1v2aomDuration)
    v3aomStart = _us_to_ms(Scan.ScanSettings["pg:v3aomStart"])
    v3aomDuration = _us_to_ms(Scan.ScanSettings["pg:v3aomDuration"])
    v3aomEnd = _end_time(v3aomStart, v3aomDuration)
    v1_1p5_shutterStart = _us_to_ms(Scan.ScanSettings["pg:v1_1p5_Delay"])
    v1_1p5_shutterDuration = _us_to_ms(Scan.ScanSettings["pg:v1_1p5_Duration"])
    v1_1p5_shutterEnd = _end_time(v1_1p5_shutterStart, v1_1p5_shutterDuration)

    IfOnShotStatePrep = Scan.ScanSettings["pg:statePrep_OnShots"]
    IfOffShotStatePrep = Scan.ScanSettings["pg:statePrep_OffShots"]
    StatePrepStart = _us_to_ms(Scan.ScanSettings["pg:v0chirpTriggerDelay"])
    StatePrepDuration = _us_to_ms(Scan.ScanSettings["pg:v0chirpTriggerDuration"])
    StatePrepEnd = _end_time(StatePrepStart, StatePrepDuration)

    VacShutterStart = _us_to_ms(Scan.ScanSettings["pg:vacShutterDelay"])
    VacShutterDuration = _us_to_ms(Scan.ScanSettings["pg:vacShutterDuration"])
    VacShutterEnd = _end_time(VacShutterStart, VacShutterDuration)

    Switch = Scan.ScanSettings["switch:switchActive"]

    bfieldDuration = Scan.ScanSettings["pg:bfieldDuration"]
    bfieldDelay = Scan.ScanSettings["pg:bfieldDelay"]
    v1toMOTdelay = Scan.ScanSettings["pg:v2OffDupoint"]

    F_offset = Scan.ScanSettings["out:offset"]

    # TOF gates set in ScanMaster (ms)
    gateSigStart = Scan.ScanSettings["shot:TOFgateSelectionStartInMs"]
    gateSigEnd = Scan.ScanSettings["shot:TOFgateSelectionEndInMs"]
    gateBkgStart = Scan.ScanSettings["shot:TOFgateBgStartInMs"]
    gateBkgEnd = Scan.ScanSettings["shot:TOFgateBgEndInMs"]

    patternPlugin = Scan.ScanSettings["pg:pluginName"]
    outputPlugin = Scan.ScanSettings["out:pluginName"]
    shotPlugin = Scan.ScanSettings["shot:pluginName"]

    Tconv = None if sampleRate is None else 1/sampleRate * 1000 #convert to ms

    Settings = {"pointsPerScan":pointsPerScan, "start":ScanStart, \
                             "end":ScanEnd, "channel":channel, "param":param, \
                            "pg param":pgParam, \
                            "clockFreq":clockFreq, "sampleRate":sampleRate, \
                            "Tconv":Tconv, "shotsPerPoint":shotsPerPoint, \
                            "detectors":detectors,
                            "Vacuum shutter start": VacShutterStart,
                            "Vacuum shutter end": VacShutterEnd, 
                            "slowing time":V0time, "slowing start":V0start, \
                            "off-shot slowing time": V0offtime, \
                            "Is state-prep ON for On shots": IfOnShotStatePrep,
                            "Is state-prep ON for Off shots": IfOffShotStatePrep,
                            "State-prep start": StatePrepStart,
                            "State-prep end": StatePrepEnd,
                            "repumpDelay":repumpDelay, "repumpDuration":repumpDuration,\
                            "V1 V2 slowing start": v1v2aomStart,
                            "V1 V2 slowing end": v1v2aomEnd,
                            "V3 slowing start": v3aomStart,
                            "V3 slowing end": v3aomEnd,
                            "4f shutter start": v1_1p5_shutterStart,
                            "4f shutter end": v1_1p5_shutterEnd,
                            "shutterslowDelay (legacy)":shutterslowDelay, "v1 to MOT (legacy)": v1toMOTdelay,\
                            "switch":Switch, "B field duration": bfieldDuration,\
                            "B field delay":bfieldDelay,
                            "Freq offset THz":F_offset,\
                            "gate SigStart":gateSigStart, "gate SigEnd":gateSigEnd,\
                            "gate BkgStart":gateBkgStart, "gate BkgEnd":gateBkgEnd,\
                            "pattern plugin":patternPlugin, "output plugin":outputPlugin,\
                            "shot plugin":shotPlugin}

    return Settings

def ReadAverageScanInZippedXML(Filename):
    ss = Data.Scans.ScanSerializer()
    Scan = ss.DeserializeScanFromZippedXML(Filename,"average.xml")
    # TODO: Adjust for zip-files with multiple passes
    return Scan

def ReadAllScansInZippedXML(Filename):
    ss = Data.Scans.ScanSerializer()
    scans_list = []
    
    # 1. Open the zip archive to inspect its contents
    with zipfile.ZipFile(Filename, 'r') as z:
        # Get a list of all file names inside the zip file
        all_files = z.namelist()
    
    # 2. Filter for files that end in .xml and are NOT "average.xml"
    xml_files = [f for f in all_files if f.lower().endswith('.xml') and f != "average.xml"]
    
    # 3. Loop through and deserialize each matching XML file
    for xml_filename in xml_files:
        try:
            # Pass the dynamically discovered XML name into your serializer
            scan = ss.DeserializeScanFromZippedXML(Filename, xml_filename)
            scans_list.append(scan)
        except Exception as e:
            print(f"Error reading {xml_filename}: {e}")
            
    return scans_list

def GetTOFs(Scan):
    """Returns the TOFs of a scan. The datasets are On/Off shots and for each 
    detector (TOFs in one shot)"""
    SampleRate = GetTOFSampleRate(Scan)
    NrScanPoints = len(Scan.Points)
    NrOnShotsPerPoint = len(Scan.Points[0].OnShots)
    NrOffShotsPerPoint = len(Scan.Points[0].OffShots)
    NrTOFs = NrOnShotsPerPoint*NrScanPoints
    NrDetectors = len(Scan.Points[0].OnShots[0].TOFs)
    
    print("#On shots per point: %g"%NrOnShotsPerPoint)
    print("#Off shots per point: %g"%NrOffShotsPerPoint)
    print("#Detectors: %g"%NrDetectors)
    
    TimeOn = np.array(Scan.Points[0].OnShots[0].TOFs[0].Times)/SampleRate
    DataOn = np.empty((NrDetectors, NrTOFs, TimeOn.shape[0]))*np.nan
    Index = 0
    for indPoint in range(NrScanPoints):
        for indOn in range(NrOnShotsPerPoint):
            for indDet in range(NrDetectors):
                Data = np.array(Scan.Points[indPoint].OnShots[indOn].TOFs[indDet].Data)
                DataOn[indDet, Index, :] = Data
            Index = Index+1

    if NrOffShotsPerPoint == 0:
        TimeOff = []
        DataOff = []
    else:
        Index = 0
        TimeOff = np.array(Scan.Points[0].OffShots[0].TOFs[0].Times)/SampleRate
        DataOff = np.empty((NrDetectors, NrTOFs, TimeOff.shape[0]))*np.nan
        for indPoint in range(NrScanPoints):
            for indOn in range(NrOffShotsPerPoint):
                for indDet in range(NrDetectors):
                    Data = np.array(Scan.Points[indPoint].OffShots[indOn].TOFs[indDet].Data)
                    DataOff[indDet, Index, :] = Data
                Index = Index+1

    return TimeOn, DataOn, TimeOff, DataOff

def GetTOFsSPP(Scan):
    """Returns the TOFs of a scan. The datasets are On/Off shots and for each 
    detector (TOFs in one shot). Grouped shots of the same scan points together."""
    SampleRate = GetTOFSampleRate(Scan)
    NrScanPoints = len(Scan.Points)
    NrOnShotsPerPoint = len(Scan.Points[0].OnShots)
    NrOffShotsPerPoint = len(Scan.Points[0].OffShots)
    NrTOFs = NrOnShotsPerPoint*NrScanPoints
    NrDetectors = len(Scan.Points[0].OnShots[0].TOFs)
    TimeOn = np.array(Scan.Points[0].OnShots[0].TOFs[0].Times)/SampleRate
    DataOn = np.empty((NrDetectors, NrScanPoints, TimeOn.shape[0], NrOnShotsPerPoint))*np.nan
    Index = 0
    for indPoint in range(NrScanPoints):
        for indOn in range(NrOnShotsPerPoint):
            for indDet in range(NrDetectors):
                Data = np.array(Scan.Points[indPoint].OnShots[indOn].TOFs[indDet].Data)
                DataOn[indDet, indPoint, :, indOn] = Data
            Index = Index+1

    if NrOffShotsPerPoint == 0:
        TimeOff = []
        DataOff = []
        print("This scan has no Off shots")
    else:
        Index = 0
        TimeOff = np.array(Scan.Points[0].OffShots[0].TOFs[0].Times)/SampleRate
        DataOff = np.empty((NrDetectors, NrScanPoints, TimeOn.shape[0], NrOnShotsPerPoint))*np.nan
        for indPoint in range(NrScanPoints):
            for indOn in range(NrOffShotsPerPoint):
                for indDet in range(NrDetectors):
                    Data = np.array(Scan.Points[indPoint].OffShots[indOn].TOFs[indDet].Data)
                    DataOff[indDet, indPoint, :, indOn] = Data
                Index = Index+1

    return TimeOn, DataOn, TimeOff, DataOff

def DownsampleTOFsInScan(Scan, DownSampleRate):
    """Returns the TOFs of a scan, but downsampled to reduce the memory usage.
    The datasets are On/Off shots and for each detector (TOFs in one shot)"""
    OriginalRate = GetTOFSampleRate(Scan)
    NrSamples = int(np.floor(OriginalRate/DownSampleRate))
    DownSampleRateReal = OriginalRate/NrSamples
    NrScanPoints = len(Scan.Points)
    NrOnShotsPerPoint = len(Scan.Points[0].OnShots)
    NrOffShotsPerPoint = len(Scan.Points[0].OffShots)
    NrTOFs = NrOnShotsPerPoint*NrScanPoints
    NrDetectors = len(Scan.Points[0].OnShots[0].TOFs)
    TimeOnOriginal = np.array(Scan.Points[0].OnShots[0].TOFs[0].Times)/OriginalRate
    TimeOn = TimeOnOriginal[int(NrSamples/2)::NrSamples]
    DataOn = np.empty((TimeOn.shape[0], NrTOFs, NrDetectors))*np.nan
    Index = 0
    for indScan in range(NrScanPoints):
        for indOn in range(NrOnShotsPerPoint):
            for indDet in range(NrDetectors):
                OriginalData = np.array(Scan.Points[indScan].OnShots[indOn].TOFs[indDet].Data)
                NrRows = int(np.shape(OriginalData)[0]/NrSamples)
                NrCols = NrSamples
                DownsampledData = OriginalData.reshape((NrRows,NrCols))
                DataOn[:,Index, indDet] = np.sum(DownsampledData, axis=1)
            Index = Index+1

    if NrOffShotsPerPoint == 0:
        TimeOff = []
        DataOff = []
    else:
        Index = 0
        TimeOffOriginal = np.array(Scan.Points[0].OffShots[0].TOFs[0].Times)/OriginalRate
        TimeOff = TimeOffOriginal[int(NrSamples/2)::NrSamples]
        DataOff = np.empty((TimeOff.shape[0], NrTOFs, NrDetectors))*np.nan
        for indScan in range(NrScanPoints):
            for indOn in range(NrOffShotsPerPoint):
                for indDet in range(NrDetectors):
                    OriginalData = np.array(Scan.Points[indScan].OffShots[indOn].TOFs[indDet].Data)
                    NrRows = int(np.shape(OriginalData)[0]/NrSamples)
                    NrCols = NrSamples
                    DownsampledData = OriginalData.reshape((NrRows,NrCols))
                    DataOff[:,Index, indDet] = np.sum(DownsampledData, axis=1)
                Index = Index+1

    return TimeOn, DataOn, TimeOff, DataOff

def GetScanParameterList(Scan):
    return list(Scan.ScanSettings.StringKeyList)

def GetTOFtimes(Scan):
    StartTime = Scan.GetSetting("shot","gateStartTime")/Scan.GetSetting("shot","sampleRate")
    Duration = Scan.GetSetting("shot","gateLength")/Scan.GetSetting("shot","sampleRate")
    EndTime = StartTime + Duration
    Scan.Points[0].OnShots[0].TOFs[0].Times


def GetTOFSampleRate(Scan):
    """GetTOFSampleRate(Scan) returns the sample rate used for the TOF spectrum.
    Scan is a Scan object from the SharedCode.dll, the sample rate is an integer
    with unit Hz.
    """
    return Scan.GetSetting("shot","sampleRate")

def GetShotTimestamps(Scan):
    NrShots = len(Scan.Points)
    TimeStamps = np.full((NrShots),np.nan)
    for i in range(NrShots):
        T = Scan.Points[i].OnShots[0].TimeStamp
        TimeStamps[i] = datetime.datetime.strptime(T.ToString("dd/MM/yyyy HH:mm:ss.ffffff+00:00"), '%d/%m/%Y %H:%M:%S.%f%z').timestamp()
    return TimeStamps
#%% Functions for the TOF
def BgSubTOF(Data,Time,StartBg,StopBg):
    Indi= (Time*1000>StartBg) & (Time*1000 < StopBg)
    BgMean=np.mean(Data[Indi,:,:,:],axis=0)
    return (Data-BgMean)

def GetCounts(Data,Time,Start,Stop):
    Indi = (Time*1000>Start) & (Time*1000 <Stop)
    IndiArray = np.where(Indi)[0]
    Counts = np.sum(Data[Indi,:,:], axis=0)
    TimeWindow = Time[IndiArray[-1]]-Time[IndiArray[0]]
    return Counts, TimeWindow

def GetCountsSPP(Data,Time,Start,Stop):
    Indi = (Time*1000>Start) & (Time*1000 <Stop)
    IndiArray = np.where(Indi)[0]
    RawCounts = np.sum(Data[Indi,:,:,:], axis=0)
    
    MeanCounts = np.mean(RawCounts,axis=1)
    StderrCounts = np.std(RawCounts,axis=1)/np.sqrt(RawCounts.shape[1])
    TimeWindow = Time[IndiArray[-1]]-Time[IndiArray[0]]
    return MeanCounts, StderrCounts, TimeWindow

def GetGatedAvgCounts(Scan, TOFData,Time,Start,Stop):
    "Make things simpler by just looking at one detector. "
    Indi = (Time*1000>Start) & (Time*1000 <Stop)
    IndiArray = np.where(Indi)[0]
    RawCounts = np.sum(TOFData[:,Indi,:], axis=1)
    
    Settings = GetScanSettings(Scan)
    Tconv = Settings["Tconv"]
    
    MeanCounts = np.mean(RawCounts,axis=1) * Tconv # convert to ms.V
    StderrCounts = np.std(RawCounts,axis=1)/np.sqrt(RawCounts.shape[1]) \
        * Tconv # convert to ms.V, same as MeanCounts
    TimeWindow = Time[IndiArray[-1]]-Time[IndiArray[0]]
    return MeanCounts, StderrCounts, TimeWindow

def GetGatedAvgCounts4Shot(Scan, TOFData,Time,Start,Stop):
    "This is for processed data in 4-shot patterns. TOFData is already "
    "background subtracted through YAG On-Off. "
    "It takes into account that there can be more than 1 shot per point."
    Indi = (Time*1000>Start) & (Time*1000 <Stop)
    RawCounts = np.sum(TOFData[:,Indi], axis=1)
    
    Settings = GetScanSettings(Scan)
    SPP = Settings["shotsPerPoint"]
    averages = RawCounts.reshape(-1, SPP).mean(axis=1)

    return averages

def GatedAvgCountsBkgSub(Scan,TOFData,Time,SigStart,SigStop,BkgStart,BkgStop):
    "Background-subtracted gated counts (ms.V) at each scan point and their "
    "standard errors. The background is subtracted shot by shot, then the "
    "shots are averaged, so the error includes the background noise and its "
    "correlation with the signal gate. The means are the same as "
    "GatedAvgCountsOnOff. TOFData is [scan point, time sample, shot]."
    # 2026-11-11: added so the error bars below are the spread of the
    # background-subtracted shots, not the signal gate's error alone.
    Tconv = GetScanSettings(Scan)["Tconv"]
    Gated = GatedShots(TOFData, Time, SigStart, SigStop, BkgStart, BkgStop, Tconv)
    return MeanAndSEM(Gated, axis=1)

def GatedAvgCountsOnOff(Scan,TOFDataOn,TOFDataOff,TimeOn,TimeOff,\
                SigStart,SigStop,BkgStart,BkgStop,return_err=False):
    "Get gated counts against scanned parameter, with background subtraction"
    "return_err=True also returns the standard errors, background subtracted "
    "shot by shot (see GatedAvgCountsBkgSub): On, Off, OnErr, OffErr."
    OnMeanCounts, OnStderrCounts, OnTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOn,TimeOn,SigStart,SigStop)
    OnBkgMeanCounts, OnBkgStderrCounts, OnBkgTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOn,TimeOn,BkgStart,BkgStop)
    OnBkgSub = OnMeanCounts - OnBkgMeanCounts * OnTimeWindow/OnBkgTimeWindow

    OffMeanCounts, OffStderrCounts, OffTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOff,TimeOff,SigStart,SigStop)
    OffBkgMeanCounts, OffBkgStderrCounts, OffBkgTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOff,TimeOff,BkgStart,BkgStop)
    OffBkgSub = OffMeanCounts - OffBkgMeanCounts * OffTimeWindow/OffBkgTimeWindow

    # 2026-11-11: optional errors. Off by default so existing scripts still
    # get two values back.
    if return_err:
        _, OnErr = GatedAvgCountsBkgSub(Scan,TOFDataOn,TimeOn,\
                                        SigStart,SigStop,BkgStart,BkgStop)
        _, OffErr = GatedAvgCountsBkgSub(Scan,TOFDataOff,TimeOff,\
                                         SigStart,SigStop,BkgStart,BkgStop)
        return OnBkgSub, OffBkgSub, OnErr, OffErr

    return OnBkgSub, OffBkgSub

def GatedAvgCountsOnOff4Shot(Scan,TOFDataOn,TOFDataOff,TimeOn,TimeOff,\
                SigStart,SigStop):
    "Get gated counts against scanned parameter, for 4-shot patterns. "
    "TOFDataOn and TOFDataOff must already be background subtracted through "
    "YAG On-Off, e.g. DataOn[0]-DataOn[1] from GetTOFsSPP, so no background "
    "gate is used. Arrays are [scan point, time sample, shot]. "
    "Returns the means and their standard errors, all in ms.V."
    OnMeanCounts, OnStderrCounts, OnTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOn,TimeOn,SigStart,SigStop)

    OffMeanCounts, OffStderrCounts, OffTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOff,TimeOff,SigStart,SigStop)

    return OnMeanCounts, OffMeanCounts, OnStderrCounts, OffStderrCounts

# 2026-11-17: variable gates for V0 duration scans, where the end of the
# slowing pulse moves with the scan point
V0_DURATION_PARAMS = ("v0Duration", "DurationV0")

def VariableGateWindows(Settings, ScanParams, GateDelay, GateDuration):
    """Signal gate (ms) of each point of a V0 duration scan, starting GateDelay
    (ms) after that point's slowing pulse ends and lasting GateDuration (ms):
    SigStart = v0Start + v0Duration + GateDelay. Settings from GetScanSettings,
    ScanParams (the scanned v0Duration, us) from GetScanParameterArray.
    Returns (SigStarts, SigEnds) arrays."""
    pgParam = Settings["pg param"]
    if pgParam is None:
        print("VariableGateWindows: scanned parameter not saved in this scan - "
              "assuming it is the V0 duration")
    elif pgParam not in V0_DURATION_PARAMS:
        raise ValueError("Variable gates need a V0 duration scan, but this scan "
                         "scans %s" % pgParam)
    if Settings["slowing start"] is None:
        raise ValueError("No pg:v0Start saved in this scan - can't place the variable gates")
    SigStarts = (Settings["slowing start"] + np.asarray(ScanParams, dtype=float))/1000 \
        + GateDelay
    return SigStarts, SigStarts + GateDuration

def GatedOnOffPerPoint(Scan,TOFDataOn,TOFDataOff,TimeOn,TimeOff,\
                       SigStarts,SigEnds,BkgStart=None,BkgEnd=None):
    """Gated counts (ms.V) of the On and Off shots at each scan point, with a
    signal gate of its own for each point (SigStarts[i], SigEnds[i], ms) - the
    On and Off shots of a point share its gate. The background gate is the
    same for every point (none if BkgStart is None). With the same gate at
    every point the means are those of GatedAvgCountsOnOff.
    TOFData is [scan point, time sample, shot].
    Returns On, Off, OnErr, OffErr, Ratio, RatioErr; the ratio error is from
    the paired On/Off shots (PairedRatioWithError)."""
    Tconv = GetScanSettings(Scan)["Tconv"]
    SigStarts = np.asarray(SigStarts, dtype=float)
    SigEnds = np.asarray(SigEnds, dtype=float)
    NrPoints = TOFDataOn.shape[0]
    if len(SigStarts) != NrPoints or len(SigEnds) != NrPoints:
        raise ValueError("%d scan points but %d/%d gates"
                         % (NrPoints, len(SigStarts), len(SigEnds)))
    TOFEnd = min(TimeOn[-1], TimeOff[-1])*1000
    if np.max(SigEnds) > TOFEnd:
        raise ValueError("Signal gate runs to %g ms, past the end of the TOF (%g ms)"
                         % (np.max(SigEnds), TOFEnd))
    if BkgStart is not None:
        Overlap = (SigStarts < BkgEnd) & (SigEnds > BkgStart)
        if np.any(Overlap):
            raise ValueError("Signal gate overlaps the background gate (%g-%g ms) at "
                             "scan point(s) %s" % (BkgStart, BkgEnd, np.where(Overlap)[0]))

    Result = {k: np.empty(NrPoints) for k in ["on", "off", "on err", "off err",
                                               "ratio", "ratio err", "diff",
                                               "diff err"]}
    for p in range(NrPoints):
        On = GatedShots(TOFDataOn[p:p+1], TimeOn, SigStarts[p], SigEnds[p],
                        BkgStart, BkgEnd, Tconv)[0]   # [shot]
        Off = GatedShots(TOFDataOff[p:p+1], TimeOff, SigStarts[p], SigEnds[p],
                         BkgStart, BkgEnd, Tconv)[0]
        Result["on"][p], Result["on err"][p] = MeanAndSEM(On)
        Result["off"][p], Result["off err"][p] = MeanAndSEM(Off)
        Result["ratio"][p], Result["ratio err"][p] = PairedRatioWithError(On, Off)
        Result["diff"][p], Result["diff err"][p] = PairedDiffWithError(On, Off)
    return Result["on"], Result["off"], Result["on err"], Result["off err"], \
        Result["ratio"], Result["ratio err"], Result["diff"], Result["diff err"]

def PlotGatedAvgCounts(Scan,TOFData,Time,SigStart,SigStop,BkgStart,BkgStop,\
                       error=False, display=True, extraTitle="",WMlock=False):
    "Plot gated counts against scanned parameter, with background subtraction"
    MeanCounts, StderrCounts, TimeWindow = GetGatedAvgCounts(Scan,TOFData,\
                                                        Time,SigStart,SigStop)
    BkgMeanCounts, BkgStderrCounts, BkgTimeWindow = GetGatedAvgCounts(Scan,\
                                                TOFData,Time,BkgStart,BkgStop)
    BkgSub = MeanCounts - BkgMeanCounts * TimeWindow/BkgTimeWindow
    
    #Scan params for plotting
    ScannedParam = np.array(Scan.ScanParameterArray)
    Settings = GetScanSettings(Scan)
    
    title = "Gated TOF over " + Settings["param"] + " with " +\
        str(Settings["shotsPerPoint"]) + " shots per point \n from " + \
        str(SigStart) + "ms to " + str(SigStop) + "ms gate" + extraTitle
    if Settings["param"] == 'setpoint':
        Xunit = " (V)"
    else:
        Xunit = ""
    
    if WMlock:
        xlabel = "Frequency (GHz)"
    else:
        xlabel = str(Settings["channel"]) + " " + Settings["param"] + Xunit
    ylabel = "Gated LIF (ms.V)"
    
    fig = plt.figure()
    plt.plot(ScannedParam, BkgSub, '.')
    if error==True:
        # 2026-11-11: error of the background-subtracted shots, was the
        # signal gate's error alone
        _, BkgSubErr = GatedAvgCountsBkgSub(Scan,TOFData,Time,SigStart,SigStop,\
                                            BkgStart,BkgStop)
        plt.errorbar(ScannedParam, BkgSub, yerr = BkgSubErr, fmt=" ")
    plt.title(title)
    plt.xlabel(xlabel)
    plt.ylabel(ylabel)
    if display:
        plt.show()
    
    plt.close()
    
    return fig

def PlotGatedAvgCountsWM(Scan,TOFData,Time,SigStart,SigStop,BkgStart,BkgStop,\
                       error=False, display=True, extraTitle=""):
    "Plot gated counts against scanned parameter, with background subtraction"
    MeanCounts, StderrCounts, TimeWindow = GetGatedAvgCounts(Scan,TOFData,\
                                                        Time,SigStart,SigStop)
    BkgMeanCounts, BkgStderrCounts, BkgTimeWindow = GetGatedAvgCounts(Scan,\
                                                TOFData,Time,BkgStart,BkgStop)
    BkgSub = MeanCounts - BkgMeanCounts * TimeWindow/BkgTimeWindow
    
    #Scan params for plotting
    f_iniTHz, f_relMHz = GetScanFreqArrayMHz(Scan)
    Settings = GetScanSettings(Scan)
    
    title = "Gated TOF over " + Settings["param"] + " with " +\
        str(Settings["shotsPerPoint"]) + " shots per point \n from " + \
        str(SigStart) + "ms to " + str(SigStop) + "ms gate" + extraTitle
    
    xlabel = "Relative frequency from %.8g THz"%f_iniTHz
    ylabel = "Gated LIF (ms.V)"
    
    fig = plt.figure()
    plt.plot(f_relMHz, BkgSub, '.')
    if error==True:
        # 2026-11-11: error of the background-subtracted shots, was the
        # signal gate's error alone
        _, BkgSubErr = GatedAvgCountsBkgSub(Scan,TOFData,Time,SigStart,SigStop,\
                                            BkgStart,BkgStop)
        plt.errorbar(f_relMHz, BkgSub, yerr = BkgSubErr, fmt=" ")
    plt.title(title)
    plt.xlabel(xlabel)
    plt.ylabel(ylabel)
    if display:
        plt.show()
    
    plt.close()
    
    return fig

def PlotGatedAvgCountsOnOff(Scan,TOFDataOn,TOFDataOff,TimeOn,TimeOff,\
                SigStart,SigStop,BkgStart,BkgStop,error=False, display=True,\
                    extraTitle=""):
    "Plot gated counts against scanned parameter, with background subtraction"
    OnMeanCounts, OnStderrCounts, OnTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOn,TimeOn,SigStart,SigStop)
    OnBkgMeanCounts, OnBkgStderrCounts, OnBkgTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOn,TimeOn,BkgStart,BkgStop)
    OnBkgSub = OnMeanCounts - OnBkgMeanCounts * OnTimeWindow/OnBkgTimeWindow

    OffMeanCounts, OffStderrCounts, OffTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOff,TimeOff,SigStart,SigStop)
    OffBkgMeanCounts, OffBkgStderrCounts, OffBkgTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOff,TimeOff,BkgStart,BkgStop)
    OffBkgSub = OffMeanCounts - OffBkgMeanCounts * OffTimeWindow/OffBkgTimeWindow
    
    #Scan params for plotting
    ScannedParam = np.array(Scan.ScanParameterArray)
    Settings = GetScanSettings(Scan)
    
    if isinstance(Settings["param"], str):
        title = "Gated TOF over " + Settings["param"] + " with " +\
            str(Settings["shotsPerPoint"]) + " shots per point \n from " +\
            str(SigStart) + "ms to " + str(SigStop) + "ms gate" + extraTitle
    else:
        title = "Gated TOF over " +\
            str(Settings["shotsPerPoint"]) + " shots per point \n from " +\
            str(SigStart) + "ms to " + str(SigStop) + "ms gate" + extraTitle
    if Settings["param"] == 'setpoint':
        Xunit = " (V)"
    else:
        Xunit = ""
    if isinstance(Settings["param"], str):
        if isinstance(Settings["channel"], str):
            xlabel = Settings["channel"] + " " + Settings["param"] + Xunit
    else:
        xlabel = "V0 slowing duration (us)"
        
    ylabel = "Gated LIF (ms.V)"
    
    fig = plt.figure()
    plt.plot(ScannedParam, OnBkgSub, '.', label="On")
    plt.plot(ScannedParam, OffBkgSub, '.', label="Off")
    if error==True:
        # 2026-11-11: errors of the background-subtracted shots, were the
        # signal gate's errors alone
        _, OnBkgSubErr = GatedAvgCountsBkgSub(Scan,TOFDataOn,TimeOn,\
                                    SigStart,SigStop,BkgStart,BkgStop)
        _, OffBkgSubErr = GatedAvgCountsBkgSub(Scan,TOFDataOff,TimeOff,\
                                    SigStart,SigStop,BkgStart,BkgStop)
        plt.errorbar(ScannedParam, OnBkgSub, yerr = OnBkgSubErr, fmt=" ")
        plt.errorbar(ScannedParam, OffBkgSub, yerr = OffBkgSubErr, fmt=" ")
    plt.title(title)
    plt.xlabel(xlabel)
    plt.ylabel(ylabel)
    plt.legend()
    if display:
        plt.show()
    
    plt.close()
    
    return fig

def PlotGatedAvgCountsOnOffWM(Scan,TOFDataOn,TOFDataOff,TimeOn,TimeOff,\
                SigStart,SigStop,BkgStart,BkgStop,error=False, display=True,\
                    extraTitle=""):
    "Plot gated counts against scanned parameter, with background subtraction"
    OnMeanCounts, OnStderrCounts, OnTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOn,TimeOn,SigStart,SigStop)
    OnBkgMeanCounts, OnBkgStderrCounts, OnBkgTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOn,TimeOn,BkgStart,BkgStop)
    OnBkgSub = OnMeanCounts - OnBkgMeanCounts * OnTimeWindow/OnBkgTimeWindow

    OffMeanCounts, OffStderrCounts, OffTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOff,TimeOff,SigStart,SigStop)
    OffBkgMeanCounts, OffBkgStderrCounts, OffBkgTimeWindow = GetGatedAvgCounts(Scan,\
                                        TOFDataOff,TimeOff,BkgStart,BkgStop)
    OffBkgSub = OffMeanCounts - OffBkgMeanCounts * OffTimeWindow/OffBkgTimeWindow
    
    #Scan params for plotting
    f_iniTHz, f_relMHz = GetScanFreqArrayMHz(Scan)
    Settings = GetScanSettings(Scan)
    
    title = "Gated TOF over " + Settings["param"] + " with " +\
        str(Settings["shotsPerPoint"]) + " shots per point \n from " +\
            str(SigStart) + "ms to " + str(SigStop) + "ms gate" + extraTitle
    
    xlabel = "Relative frequency from %.8g THz"%f_iniTHz
    ylabel = "Gated LIF (ms.V)"
    
    fig = plt.figure()
    plt.plot(f_relMHz, OnBkgSub, '.', label="On")
    plt.plot(f_relMHz, OffBkgSub, '.', label="Off")
    if error==True:
        # 2026-11-11: errors of the background-subtracted shots, were the
        # signal gate's errors alone
        _, OnBkgSubErr = GatedAvgCountsBkgSub(Scan,TOFDataOn,TimeOn,\
                                    SigStart,SigStop,BkgStart,BkgStop)
        _, OffBkgSubErr = GatedAvgCountsBkgSub(Scan,TOFDataOff,TimeOff,\
                                    SigStart,SigStop,BkgStart,BkgStop)
        plt.errorbar(f_relMHz, OnBkgSub, yerr = OnBkgSubErr, fmt=" ")
        plt.errorbar(f_relMHz, OffBkgSub, yerr = OffBkgSubErr, fmt=" ")
    plt.title(title)
    plt.xlabel(xlabel)
    plt.ylabel(ylabel)
    plt.legend()
    if display:
        plt.show()
    
    plt.close()
    
    return fig

#%% Functions for getting frequency information

def TCL_WM_Calibration(Scan, step=0.01, plot=False, Toprint=True):
    ScanParams = GetScanParameterArray(Scan)
    Settings = GetScanSettings(Scan)
    f_iniTHz, f_relMHz = GetScanFreqArrayMHz(Scan)
    
    fit, cov = curve_fit(tools.Line, ScanParams, f_relMHz, p0=[-150., 0.])

    xspan = np.arange(np.min(ScanParams), np.max(ScanParams), step=step)
    
    err = np.sqrt(np.diag(cov))
    fit_results = {"Variables":["slope", "shift"],
                   "best fit":fit, "error":err}
    
    if Toprint:
        print(fit_results)
    
    
    if plot:
        if Settings["param"] == 'setpoint':
             Xunit = " (V)"
        else:
             Xunit = ""
        if Settings["channel"] != None:
            xlabel = Settings["channel"] + " " + Settings["param"] + Xunit
        else:
            xlabel = "Wavemeter lock setpoint (GHz)"
        ylabel = "Relative frequency from %.8g THz"%f_iniTHz
        
        plt.plot(ScanParams, f_relMHz, '.')
        plt.plot(xspan, tools.Line(xspan, *fit))
        plt.title("TCL-WM calibration: %.4g MHz/V"%fit[0])
        plt.xlabel(xlabel)
        plt.ylabel(ylabel)
        plt.show()
    
    return fit_results

def ResonanceFreq(Scan, SigStart, SigEnd, BkgStart, BkgEnd,\
                  showTOF=False, showPlot=True, fileLabel="", location="",\
                      shot_for_TOF=0, freqTHz=542, WMlock=False):
    #This is Basic LIF analysis in a function
    Settings = GetScanSettings(Scan)
    ScanParams = GetScanParameterArray(Scan)
    print(Settings)

    BkgStartIndex = int(BkgStart * (Settings["sampleRate"]/1000))
    BkgEndIndex = int(BkgEnd * (Settings["sampleRate"]/1000))

    f_iniTHz, f_relMHz = GetScanFreqArrayMHz(Scan)
    
    if int(f_iniTHz) == freqTHz:
        TCL_WM_cali = TCL_WM_Calibration(Scan, plot=False, Toprint=False)
        HasWM = True
        TCLconv = TCL_WM_cali['best fit'][0]
        TCLconverr = TCL_WM_cali['error'][0]
        print("TCL calibration = %.4g +- %.2g MHz"%(TCLconv, TCLconverr))
        if WMlock == True:
            HasWM = True
        else:
            if np.abs(TCLconv) > 1000:
                HasWM = False
                print("WM data unusable")
    else:
        TCLconv = 0
        TCLconverr = 0
        HasWM = False
        print("Wrong fibre in WM.")
    
    TimeOnSPP, DataOnSPP, TimeOffSPP, DataOffSPP = GetTOFsSPP(Scan)

#% Bkg-sub TOF
    BkgOn = np.average(DataOnSPP[0][0][BkgStartIndex:BkgEndIndex])
    #BkgOff = np.average(DataOffSPP[0][0][BkgStartIndex:BkgEndIndex]
    
    if showTOF:
        plt.plot(TimeOnSPP*1000, np.average(DataOnSPP[0][shot_for_TOF], axis=1)\
                 -BkgOn, label="On")
        #plt.plot(TimeOffSPP*1000, np.average(DataOffSPP[0][shot_for_TOF], axis=1)\
        #         -BkgOff, label="Off")
        plt.vlines([SigStart, SigEnd, BkgStart, BkgEnd],\
                   ymin=np.min(DataOnSPP[0][shot_for_TOF])-BkgOn, \
                   ymax=np.max(DataOnSPP[0][shot_for_TOF])-BkgOn,\
                       linestyles="dashed", colors="black")
        plt.title("TOF of scan point %g, averaged for all shots,\n \
                  background subtracted "%shot_for_TOF + fileLabel + location)
        plt.xlabel("time (ms)")
        plt.ylabel("PMT signal (V)")
        plt.ylim(np.min(DataOnSPP[0][shot_for_TOF])-BkgOn-0.3, \
                 np.max(DataOnSPP[0][shot_for_TOF])-BkgOn+0.3)
        plt.legend()
        plt.show()
    
    MeanCounts, StderrCounts, TimeWindow = GetGatedAvgCounts(Scan,DataOnSPP[0],\
                                                        TimeOnSPP,SigStart,SigEnd)
    
    BkgMeanCounts, BkgStderrCounts, BkgTimeWindow = GetGatedAvgCounts(Scan,\
                                            DataOnSPP[0],TimeOnSPP,BkgStart,BkgEnd)
    BkgSub = MeanCounts - BkgMeanCounts * TimeWindow/BkgTimeWindow
    
    #% Plot gated TOF
    GatedTOF = PlotGatedAvgCounts(Scan,DataOnSPP[0],TimeOnSPP,SigStart,\
                                 SigEnd,BkgStart,BkgEnd, display=False, \
                                     extraTitle=fileLabel+location)
    #% Fitting
    peakOn = ScanParams[np.where(BkgSub == np.max(BkgSub))[0][0]]
    FittedGatedTOF, fit_results = tools.FitGaussian(GatedTOF, ScanParams,\
                                BkgSub, p0=[peakOn, 0.5, 0.5, 1.], Toprint=False,
        bounds=([-np.inf, 0, -np.inf, -np.inf], [np.inf, 100., np.inf, np.inf]),\
        plot=showPlot)
    if HasWM:
        peakOn = f_relMHz[np.where(BkgSub == np.max(BkgSub))[0][0]]
        FittedGatedTOFWM, fit_resultsWM = tools.FitGaussian(0, f_relMHz, \
                                        BkgSub, p0=[peakOn, 10., 1., 1.],
                        xlabel="Relative frequency (MHz) from %.8g THz"%f_iniTHz,\
                        ylabel="Gated LIF (ms.V)", \
                        title="Gated TOF over " + Settings["param"] + " with " +\
                            str(Settings["shotsPerPoint"]) + " shots per point \n from " +\
                            str(SigStart) + "ms to " + str(SigEnd) + "ms gate, file " +\
                                fileLabel+location, Toprint=False, plot=showPlot,\
          bounds=([-np.inf, 0, -np.inf, -np.inf], [np.inf, 100., np.inf, np.inf]))
        
        print("Resonance frequency of gate %g ms to %g ms is: %.11g THz +- %.2g MHz"%\
              (SigStart, SigEnd, fit_resultsWM['best fit'][0]*1e-6+f_iniTHz, \
               fit_resultsWM['error'][0]))
        print("Corresponding setpoint is: %.3g +- %.2g V"%\
              (fit_results['best fit'][0], fit_results['error'][0]))
            
        summary = [fit_resultsWM['best fit'][0], fit_resultsWM['error'][0],\
                   fit_results['best fit'][0], fit_results['error'][0],\
                       TCLconv, TCLconverr]
            
    else: 
        FittedGatedTOFWM = 0
        fit_resultsWM = 0
        print("Resonance frequency of gate %g ms to %g ms is at setpoint %.3g +- %.2g V"%\
              (SigStart, SigEnd, fit_results['best fit'][0], fit_results['error'][0]))
        
        summary = [0., 0.,\
                   fit_results['best fit'][0], fit_results['error'][0],\
                       TCLconv, TCLconverr]
            
    
    
    return FittedGatedTOF, fit_results, FittedGatedTOFWM, fit_resultsWM, HasWM, summary
    

def GetSignalwithBackgroundSubtraction(Data,Time,StartSig,StopSig,StartBg,StopBg):
    [Background, BgTimeWindow] = GetCounts(Data,Time,StartBg,StopBg)
    [SignalAndBg, SignalTimeWindow] = GetCounts(Data,Time,StartSig,StopSig)
    BackgroundScaled = Background*SignalTimeWindow/BgTimeWindow
    Signal = SignalAndBg - BackgroundScaled
    return [Signal, BackgroundScaled]

def GetSignalwithBackgroundSubtractionSPP(Data,Time,StartSig,StopSig,StartBg,StopBg):
    [MeanBackground, StderrBackground, BgTimeWindow] = GetCountsSPP(Data,Time,StartBg,StopBg)
    [MeanSignalAndBg, StderrSignalAndBg, SignalTimeWindow] = GetCountsSPP(Data,Time,StartSig,StopSig)
    BackgroundScaled = MeanBackground*SignalTimeWindow/BgTimeWindow
    MeanSignal = MeanSignalAndBg - BackgroundScaled
    # 2026-11-11: error from the shot-by-shot background-subtracted signal.
    # Was the signal and background errors in quadrature, which leaves out
    # their correlation (shared baseline drift).
    SigIndi = (Time*1000>StartSig) & (Time*1000 <StopSig)
    BgIndi = (Time*1000>StartBg) & (Time*1000 <StopBg)
    SignalShots = np.sum(Data[SigIndi,:,:,:], axis=0) \
        - np.sum(Data[BgIndi,:,:,:], axis=0)*SignalTimeWindow/BgTimeWindow
    StderrSignal = np.std(SignalShots,axis=1)/np.sqrt(SignalShots.shape[1])
    return [MeanSignal, StderrSignal, BackgroundScaled]

def DownsampleTOF(Data, Time, NrSamples):
    NrRows = int(len(Data)/NrSamples)
    NrCols = NrSamples
    DownsampledDataRect = Data.reshape((NrRows,NrCols))                
    DownsampledData = np.sum(DownsampledDataRect, axis=1)
    DownsampledTime = Time[int(NrSamples/2)::NrSamples]
    return DownsampledTime, DownsampledData

#%% Functions for Duration scans

def DurationRunSingle(Scan, fileLabel, SigStart, SigEnd, BkgStart, BkgEnd, ToPrint=True,\
                plotRaw=False, plotOnOff=False, plotDiff=False, plotFit=True,\
                    Onlabel='Slowing On', Offlabel='Slowing Off',\
                    GateDelay=None, GateDuration=None):
    """GateDelay, GateDuration (ms): variable gates - the signal gate of each
    point starts GateDelay after its slowing pulse ends and lasts GateDuration
    (VariableGateWindows), for On and Off shots alike; SigStart and SigEnd
    are then ignored. Leave both None for the fixed SigStart-SigEnd gate."""
    # 2026-11-17: GateDelay/GateDuration added; without them nothing changes
    Settings = GetScanSettings(Scan)
    ScanParams = GetScanParameterArray(Scan)
    print(Settings)

    TimeOnSPP, DataOnSPP, TimeOffSPP, DataOffSPP = GetTOFsSPP(Scan)

    VariableGates = GateDelay is not None or GateDuration is not None
    if VariableGates:
        if GateDelay is None or GateDuration is None:
            raise ValueError("Variable gates need both GateDelay and GateDuration")
        SigStarts, SigEnds = VariableGateWindows(Settings, ScanParams,
                                                 GateDelay, GateDuration)
        print("Variable gates: %g-%g ms (first point) to %g-%g ms (last point)"
              % (SigStarts[0], SigEnds[0], SigStarts[-1], SigEnds[-1]))
        OnBkgSub, OffBkgSub, Onerr, Offerr, Ratio, Ratioerr, Diff, Differr = \
            GatedOnOffPerPoint(Scan,\
                            DataOnSPP[0],DataOffSPP[0],TimeOnSPP,TimeOffSPP,\
                            SigStarts,SigEnds,BkgStart,BkgEnd)
        gateText = "variable gate, " + str(GateDelay) + "ms after slowing ends, " +\
            str(GateDuration) + "ms long \n file " + fileLabel
    else:
        OnBkgSub, OffBkgSub = GatedAvgCountsOnOff(Scan,\
                                DataOnSPP[0],DataOffSPP[0],TimeOnSPP,TimeOffSPP,\
                        SigStart,SigEnd,BkgStart,BkgEnd)
        Ratio = OnBkgSub/OffBkgSub
        gateText = "from " + str(SigStart) + "ms to " + str(SigEnd) + "ms gate"

    
    
    if plotOnOff:
        #plt.plot(ScanParams, OnBkgSub, '.', label=Onlabel)
        plt.errorbar(ScanParams, OnBkgSub, Onerr, fmt = ".", capsize=5, label=Onlabel)
        #plt.plot(ScanParams, OffBkgSub, '.', label=Offlabel)
        plt.errorbar(ScanParams, OffBkgSub, Offerr, fmt = ".", capsize=5, label=Offlabel)
        plt.xlabel("V0 slowing duration (us)")
        plt.ylabel("Gated LIF (ms.V)")
        plt.title("Gated TOF over " +\
           str(Settings["shotsPerPoint"]) + " shots per point \n " + gateText)
        #plt.xlim(0, 9800)
        #plt.ylim(0, 1.5)
        plt.legend(loc='upper right')
        plt.show()

    if plotDiff:
        #plt.plot(ScanParams, OnBkgSub-OffBkgSub, '.')
        plt.errorbar(ScanParams, Diff, Differr, fmt = ".", capsize=5)
        plt.xlabel("V0 slowing duration (us)")
        plt.ylabel("Difference in LIF (ms.V)")
        plt.title("Gated TOF difference (On-Off) over " +\
           str(Settings["shotsPerPoint"]) + " shots per point \n " + gateText)
        #plt.xlim(0, 9800)
        #plt.ylim(0, 1.5)
        plt.show()

    if plotRaw:
        #plt.plot(ScanParams, Ratio, '.')
        plt.errorbar(ScanParams, Ratio, Ratioerr, fmt = ".", capsize=5)
        plt.xlabel("V0 slowing duration (us)")
        plt.ylabel("ratio")
        plt.title("Gated TOF ratio (On/Off) over " +\
           str(Settings["shotsPerPoint"]) + " shots per point \n " + gateText)
        #plt.xlim(0, 9800)
        plt.ylim(0, 1.5)
        plt.show()

    title = "Gated TOF ratio (On/Off) over " +\
       str(Settings["shotsPerPoint"]) + " shots per point \n " + gateText +\
       " " + fileLabel

    
    if plotFit:
        fig, fit_results = tools.Fitexp_decay(0, ScanParams, Ratio,\
                        p0=[1., Settings["end"]/3, 0.], xstep=Settings["end"]*1e-3, \
                plot=plotFit, display=plotFit, Toprint=ToPrint,\
                title=title, xlabel="V0 slowing duration (us)", ylabel="ratio")

    if plotOnOff:
        if plotFit:
            return fig, fit_results, ScanParams, Ratio, Ratioerr, OnBkgSub, \
                Onerr, OffBkgSub, Offerr
        else:
            return ScanParams, Ratio, Ratioerr, OnBkgSub, \
                Onerr, OffBkgSub, Offerr
        
    if plotDiff:
        if plotFit:
            return fig, fit_results, ScanParams, Ratio, Ratioerr, Diff, Differr
        else:
            return ScanParams, Ratio, Ratioerr, Diff, Differr

    else:
        if plotFit:
            return fig, fit_results, ScanParams, Ratio, Ratioerr
        else:
            return ScanParams, Ratio, Ratioerr

def Pump_inRunSingle(Scan, fileLabel, SigStart, SigEnd, BkgStart, BkgEnd, \
                     xlabel, ToPrint=True,\
                plotRaw=False, plotOnOff=False, plotDiff=False, plotFit=True,\
                    Onlabel='Slowing On', Offlabel='Slowing Off'):
    Settings = GetScanSettings(Scan)
    ScanParams = GetScanParameterArray(Scan)
    print(Settings)
    
    TimeOnSPP, DataOnSPP, TimeOffSPP, DataOffSPP = GetTOFsSPP(Scan)

    OnBkgSub, OffBkgSub = GatedAvgCountsOnOff(Scan,\
                            DataOnSPP[0],DataOffSPP[0],TimeOnSPP,TimeOffSPP,\
                    SigStart,SigEnd,BkgStart,BkgEnd)

    Ratio = OnBkgSub/OffBkgSub
    
    if plotOnOff:
        plt.plot(ScanParams, OnBkgSub, '.', label=Onlabel)
        plt.plot(ScanParams, OffBkgSub, '.', label=Offlabel)
        plt.xlabel("V0 slowing duration (us)")
        plt.ylabel("Gated LIF (ms.V)")
        plt.title("Gated TOF over " +\
           str(Settings["shotsPerPoint"]) + " shots per point \n from " +\
           str(SigStart) + "ms to " + str(SigEnd) + "ms gate")
        #plt.xlim(0, 9800)
        #plt.ylim(0, 1.5)
        plt.legend(loc='upper right')
        plt.show()
        
    if plotDiff:
        plt.plot(ScanParams, OnBkgSub-OffBkgSub, '.')
        plt.xlabel("V0 slowing duration (us)")
        plt.ylabel("Difference in LIF (ms.V)")
        plt.title("Gated TOF difference (On-Off) over " +\
           str(Settings["shotsPerPoint"]) + " shots per point \n from " +\
           str(SigStart) + "ms to " + str(SigEnd) + "ms gate")
        #plt.xlim(0, 9800)
        #plt.ylim(0, 1.5)
        plt.show()
    
    if plotRaw:
        plt.plot(ScanParams, Ratio, '.')
        plt.xlabel("V0 slowing duration (us)")
        plt.ylabel("ratio")
        plt.title("Gated TOF ratio (On/Off) over " +\
           str(Settings["shotsPerPoint"]) + " shots per point \n from " +\
           str(SigStart) + "ms to " + str(SigEnd) + "ms gate")
        #plt.xlim(0, 9800)
        plt.ylim(0, 1.5)
        plt.show()
    
    title = "Gated TOF ratio (On/Off) over " +\
       str(Settings["shotsPerPoint"]) + " shots per point \n from " +\
       str(SigStart) + "ms to " + str(SigEnd) + "ms gate " + fileLabel
       
    fig, fit_results = tools.Fitinverse_exp_decay(0, ScanParams, Ratio,\
                        p0=[0.3, Settings["end"]/4, 0.4], xstep=Settings["end"]*1e-3, \
                plot=plotFit, display=plotFit, Toprint=ToPrint,\
                title=title, xlabel=xlabel, ylabel="ratio")
    
    return fig, fit_results, ScanParams, Ratio

#%% Functions for slowing
def ExpectedVelocity(distance, gateCenter):
    """
    Calculate expected velocity of molecules from Doppler effect

    Parameters
    ----------
    distance : float
        Distance from source to detector, in meters.
    gateCenter : float
        Center of signal gate, in ms.

    Returns
    -------
    Expected velocity, in m/s

    """
    return distance/gateCenter * 1000

def VelocityfromSetpoint(meanSetpoint, meanSetpointerr, refSetpoint, refSetpointerr, \
                         TCLconv, TCLconverr, wavelength, angle):
    #in m/s
    angle_rad = angle * np.pi / 180
    v = (meanSetpoint - refSetpoint) * TCLconv  * (-1) / np.cos(angle_rad) *wavelength * 1e-3
    
    fac = TCLconv * (-1)  / np.cos(angle_rad) *wavelength * 1e-3
    fac2 = (meanSetpoint - refSetpoint) * (-1) / np.cos(angle_rad) *wavelength * 1e-3
    err = np.sqrt((fac*meanSetpointerr)**2 + (-fac*meanSetpointerr)**2 +\
                  (fac2*TCLconverr)**2)
    
    return v, err

def VelocityfromFreq(meanFreq, meanFreqerr, refFreq, refFreqerr, \
                         f_iniTHz, wavelength, angle):
    #in m/s
    angle_rad = angle * np.pi / 180
    v = (meanFreq*1e-3+f_iniTHz - refFreq) * (-1) / np.cos(angle_rad) *wavelength #freqs are in THz
    
    fac = 1 / np.cos(angle_rad) *wavelength * 1e-3
    err = np.sqrt((fac*meanFreqerr)**2 + (-fac*meanFreqerr)**2)
    
    return v, err

def VelocityOnOff(FitResultsOn, FitResultsOff, refSetpoint, refSetpointerr, v_exp,\
                  TCLconv, TCLconverr, wavelength, angle, slowing_time, gateCenter, gateLength,\
                      file='', display=True):
    meanSPOn = []
    meanSPOnerr = []
    meanSPOff = []
    meanSPOfferr = []
    for i in range(0, len(FitResultsOn)):
        meanSPOn.append(FitResultsOn[i]["best fit"][0])
        meanSPOnerr.append(FitResultsOn[i]["error"][0])
        meanSPOff.append(FitResultsOff[i]["best fit"][0])
        meanSPOfferr.append(FitResultsOff[i]["error"][0])

    meanSPOn = np.array(meanSPOn)
    meanSPOnerr = np.array(meanSPOnerr)
    meanSPOff = np.array(meanSPOff)
    meanSPOfferr = np.array(meanSPOfferr)

    meanVOn, meanVOnerr = VelocityfromSetpoint(meanSPOn, meanSPOnerr,\
                        refSetpoint, refSetpointerr,\
                            TCLconv, TCLconverr, wavelength, angle)
        
    meanVOff, meanVOfferr = VelocityfromSetpoint(meanSPOff, meanSPOfferr,\
                        refSetpoint, refSetpointerr,\
                            TCLconv, TCLconverr, wavelength, angle)
    
    fig = plt.figure()
    plt.plot(gateCenter, meanVOn, '.', label="On", markersize=15)
    plt.errorbar(gateCenter, meanVOn, yerr=meanVOnerr, fmt=' ', capsize=3)
    plt.plot(gateCenter, meanVOff, '.', label="Off", markersize=15)
    plt.errorbar(gateCenter, meanVOff, yerr=meanVOfferr, fmt=' ', capsize=3)
    plt.plot(gateCenter, v_exp, label="Expected unslowed")
    plt.title("Velocity changes of molecules in different gates, \
              \n %g ms slowing, %g ms gate"%(slowing_time, gateLength) +\
                  ", " + file)
    plt.xlabel("Gate center (ms)")
    plt.ylabel("Velocity (m/s)")
    plt.legend()
    if display:
        plt.show(fig)
        
    plt.close()
    
    return fig, meanVOn, meanVOnerr, meanVOff, meanVOfferr

def VelocityOnOffWM(FitResultsOn, FitResultsOff, refFreq, refFreqerr, v_exp,\
                  f_iniTHz, wavelength, slowing_time, gateCenter, gateLength,\
                      file=''):
    meanSPOn = []
    meanSPOnerr = []
    meanSPOff = []
    meanSPOfferr = []
    for i in range(0, len(FitResultsOn)):
        meanSPOn.append(FitResultsOn[i]["best fit"][0])
        meanSPOnerr.append(FitResultsOn[i]["error"][0])
        meanSPOff.append(FitResultsOff[i]["best fit"][0])
        meanSPOfferr.append(FitResultsOff[i]["error"][0])

    meanSPOn = np.array(meanSPOn)
    meanSPOnerr = np.array(meanSPOnerr)
    meanSPOff = np.array(meanSPOff)
    meanSPOfferr = np.array(meanSPOfferr)

    meanVOn, meanVOnerr = VelocityfromFreq(meanSPOn, meanSPOnerr,\
                        refFreq, refFreqerr,\
                            f_iniTHz, wavelength)
        
    meanVOff, meanVOfferr = VelocityfromFreq(meanSPOff, meanSPOfferr,\
                        refFreq, refFreqerr,\
                            f_iniTHz, wavelength)
    
    fig = plt.figure()
    plt.plot(gateCenter, meanVOn, '.', label="On", markersize=15)
    plt.errorbar(gateCenter, meanVOn, yerr=meanVOnerr, fmt=' ', capsize=3)
    plt.plot(gateCenter, meanVOff, '.', label="Off", markersize=15)
    plt.errorbar(gateCenter, meanVOff, yerr=meanVOfferr, fmt=' ', capsize=3)
    plt.plot(gateCenter, v_exp, label="Expected unslowed")
    plt.title("Velocity changes of molecules in different gates, \
              \n %g ms slowing, %g ms gate"%(slowing_time, gateLength) +\
                  ", " + file)
    plt.xlabel("Gate center (ms)")
    plt.ylabel("Velocity (m/s)")
    plt.legend()
    plt.show(fig)
    plt.close()
    
    return fig, meanVOn, meanVOnerr, meanVOff, meanVOfferr

def FitGatedTOFOn(Scan, SigStart, SigEnd, BkgStart, BkgEnd, distance,\
                      detector=0, display=True, showTOF=False, TOFshot=20):
    '''This seems to be an old version of function ResonanceFreq above'''
    Settings = GetScanSettings(Scan)
    ScanParams = GetScanParameterArray(Scan)
    
    BkgStartIndex = int(BkgStart * (Settings["sampleRate"]/1000))
    BkgEndIndex = int(BkgEnd * (Settings["sampleRate"]/1000))

    f_iniTHz, f_relMHz = GetScanFreqArrayMHz(Scan)
    if int(f_iniTHz) == 542:
        #TCL_WM_cali = TCL_WM_Calibration(Data, plot=True)
        HasWM = True
    else:
        HasWM = False
        print("Wrong fibre in WM.")
    
    #v_exp = ExpectedVelocity(distance, np.mean(SigStart, SigEnd))
    
    TimeOnSPP, DataOnSPP, TimeOffSPP, DataOffSPP = GetTOFsSPP(Scan)
    BkgOn = np.average(DataOnSPP[detector][0][BkgStartIndex:BkgEndIndex])
    
    if showTOF:
        plt.plot(TimeOnSPP*1000, np.average(DataOnSPP[detector][TOFshot], axis=1)\
                 -BkgOn, label="On")
        #plt.plot(TimeOffSPP*1000, np.average(DataOffSPP[0][TOFshow], axis=1)\
        #         -BkgOff, label="Off")
        plt.vlines([SigStart, SigEnd, BkgStart, BkgEnd],\
                   ymin=np.min(DataOnSPP[detector][TOFshot])-BkgOn, \
                   ymax=np.max(DataOnSPP[detector][TOFshot])-BkgOn,\
                       linestyles="dashed", colors="black")
        plt.title("TOF of the 20th scan point, averaged for all shots,\n \
                  background subtracted")
        plt.xlabel("time (ms)")
        plt.ylabel("PMT signal (V)")
        plt.ylim(-0.3, np.max(DataOnSPP[detector][TOFshot])+0.5)
        plt.legend()
        plt.show()
    
    MeanCounts, StderrCounts, TimeWindow = GetGatedAvgCounts(Scan,DataOnSPP[detector],\
                                                        TimeOnSPP,SigStart,SigEnd)

    BkgMeanCounts, BkgStderrCounts, BkgTimeWindow = GetGatedAvgCounts(Scan,\
                                            DataOnSPP[detector],TimeOnSPP,BkgStart,BkgEnd)
    BkgSub = MeanCounts - BkgMeanCounts * TimeWindow/BkgTimeWindow

    #% Plot gated TOF
    GatedTOF = PlotGatedAvgCounts(Scan,DataOnSPP[detector],TimeOnSPP,SigStart,\
                                      SigEnd,BkgStart,BkgEnd,display=False)
    #% Fitting

    FittedGatedTOFSP, fit_resultsSP = tools.FitGaussian(GatedTOF, ScanParams,\
       BkgSub, p0=[np.mean(ScanParams), 0.5, np.max(DataOnSPP[detector][TOFshot]), 0.])
    
    mean_setpoint = fit_resultsSP['best fit'][0]
    mean_setpoint_err = fit_resultsSP['error'][0]
    print("Fit mean setpoint = %.3g +- %.2g V"%\
           (mean_setpoint, mean_setpoint_err))    
    
    if HasWM:
        GatedTOFWM = PlotGatedAvgCountsWM(Scan,DataOnSPP[detector],TimeOnSPP,SigStart,\
                                          SigEnd,BkgStart,BkgEnd,display=False)
        FittedGatedTOFWM, fit_resultsWM = tools.FitGaussian(GatedTOFWM, f_relMHz,\
           BkgSub, p0=[np.mean(f_relMHz), 10., np.max(DataOnSPP[detector][TOFshot]), 0.])
            
        mean_freq = fit_resultsWM['best fit'][0]*1e-6 + f_iniTHz
        mean_freq_err = fit_resultsWM['error'][0]
        print("fit mean frequency = %.10g THz +- %.2g MHz"%\
               (mean_freq, mean_freq_err))
    else:
        mean_freq = 0
        mean_freq_err = 0
        FittedGatedTOFWM = 0
        print("Probe/V0 not in WM for this file")
    
    return mean_setpoint, mean_setpoint_err, FittedGatedTOFSP,\
        mean_freq, mean_freq_err, FittedGatedTOFWM

def FitGatedTOFperGate(Scan, dataON, timeON, dataOFF, timeOFF,\
                       gatesStart, gatesEnd, gateC, BkgStart, BkgEnd,\
                       HasWM, distance, display=True, plot=True, file=""):
    Settings = GetScanSettings(Scan)
    ScanParams = GetScanParameterArray(Scan)
    slowing_time = Settings["slowing time"]/1000
    f_iniTHz, f_relMHz = GetScanFreqArrayMHz(Scan)
    if int(f_iniTHz) == 542:
        #TCL_WM_cali = TCL_WM_Calibration(Data, plot=True)
        HasWM = True
    else:
        HasWM = False
        print("Wrong fibre in WM."  + file)
    
    v_exp = ExpectedVelocity(distance, gateC)
    
    FitResultsOn = []
    FitResultsOff = []
    FittedGatedTOFs = []
    
    FitResultsOnWM = []
    FitResultsOffWM = []
    FittedGatedTOFsWM = []
    
    for i in range(0, len(gatesStart)):
        OnMeanCounts, OnStderrCounts, OnTimeWindow =\
            GetGatedAvgCounts(Scan,dataON,timeON,gatesStart[i],gatesEnd[i])
    
        OnBkgMeanCounts, OnBkgStderrCounts, OnBkgTimeWindow =\
            GetGatedAvgCounts(Scan,dataON,timeON,BkgStart,BkgEnd)
        OnBkgSub = OnMeanCounts - OnBkgMeanCounts * OnTimeWindow/OnBkgTimeWindow
    
        OffMeanCounts, OffStderrCounts, OffTimeWindow =\
            GetGatedAvgCounts(Scan,dataOFF,timeOFF,gatesStart[i],gatesEnd[i])
    
        OffBkgMeanCounts, OffBkgStderrCounts, OffBkgTimeWindow =\
            GetGatedAvgCounts(Scan,dataOFF,timeOFF,BkgStart,BkgEnd)
        OffBkgSub = OffMeanCounts - OffBkgMeanCounts * OffTimeWindow/OffBkgTimeWindow
        
        #print("A quick look with Gaussian fit:")
        if HasWM:
            GatedOnOFFTOF = PlotGatedAvgCountsOnOffWM(Scan,dataON,dataOFF,\
                     timeON,timeOFF,gatesStart[i],gatesEnd[i],BkgStart,BkgEnd,error=False,\
                         display=False,\
        extraTitle="of slowing duration %g ms, \n with expected mean velocity %.4g m/s"%\
            (slowing_time, v_exp[i]) + " file" + file)
            peakOff = f_relMHz[np.where(OffBkgSub == np.max(OffBkgSub))[0][0]]
            peakOn = f_relMHz[np.where(OnBkgSub == np.max(OnBkgSub))[0][0]]
                
            FittedGatedTOFWM, fit_resultsOffWM = tools.FitGaussian(GatedOnOFFTOF, f_relMHz,\
                                OffBkgSub, p0=[peakOff, 20., 3., 0.],\
                                    plot=plot, Toprint=False, display=display)
            FittedGatedTOF2WM, fit_resultsOnWM = tools.FitGaussian(FittedGatedTOFWM, f_relMHz,\
                                OnBkgSub, p0=[peakOn, 20., 3., 0.],\
                                    plot=plot, Toprint=False, display=display)
            vFOff = f_iniTHz+fit_resultsOffWM["best fit"][0]/1e6
            vFOfferr = fit_resultsOffWM["error"][0]
            vFOn = f_iniTHz+fit_resultsOnWM["best fit"][0]/1e6
            vFOnerr = fit_resultsOnWM["error"][0]
            vFdiff = (vFOn - vFOff) * 1e6
            vFdifferr = np.sqrt(vFOnerr**2 + vFOfferr**2)
            print("Slowed frequency = %.10g THz +- %.2g MHz"%(vFOn,vFOnerr))
            print("Unslowed frequency = %.10g THz +- %.2g MHz"%(vFOff,vFOfferr))
            print("Change in frequncy (On-Off) = %.3g MHz +- %.2g MHz"%(vFdiff, vFdifferr))
            
            FitResultsOnWM.append(fit_resultsOnWM)
            FitResultsOffWM.append(fit_resultsOffWM)
            FittedGatedTOFsWM.append(FittedGatedTOF2WM)
            
            peakOffSP = ScanParams[np.where(OffBkgSub == np.max(OffBkgSub))[0][0]]
            peakOnSP = ScanParams[np.where(OnBkgSub == np.max(OnBkgSub))[0][0]]
            
            GatedOnOFFTOF = PlotGatedAvgCountsOnOff(Scan,dataON,dataOFF,\
                     timeON,timeOFF,gatesStart[i],gatesEnd[i],BkgStart,BkgEnd,error=False,\
                         display=False,\
                         extraTitle="of slowing duration %g ms, \n with expected "%slowing_time +\
                             "Off-shot mean velocity %.4g m/s"%v_exp[i])
            FittedGatedTOF, fit_resultsOff = tools.FitGaussian(GatedOnOFFTOF, ScanParams,\
                            OffBkgSub, p0=[peakOffSP, 0.3, 0.3, 0.],\
                                plot=plot, Toprint=False, display=display)
            FittedGatedTOF2, fit_resultsOn = tools.FitGaussian(FittedGatedTOF, ScanParams,\
                            OnBkgSub, p0=[peakOnSP, 0.3, 0.3, 0.],\
                                plot=plot, Toprint=False, display=display)
            vFOff = fit_resultsOff["best fit"][0]
            vFOfferr = fit_resultsOff["error"][0]
            vFOn = fit_resultsOn["best fit"][0]
            vFOnerr = fit_resultsOn["error"][0]
            vFdiff = vFOn - vFOff
            vFdifferr = np.sqrt(vFOnerr**2 + vFOfferr**2)
            print("Slowed frequency setpoint = %.3g V +- %.2g V"%(vFOn,vFOnerr))
            print("Unslowed frequency setpoint = %.3g V +- %.2g V"%(vFOff,vFOfferr))
            print("Change in frequncy setpoint (On-Off) = %.3g V +- %.2g V"%(vFdiff, vFdifferr))
        
            FitResultsOn.append(fit_resultsOn)
            FitResultsOff.append(fit_resultsOff)
            FittedGatedTOFs.append(FittedGatedTOF2)    
        
        else:
            peakOffSP = ScanParams[np.where(OffBkgSub == np.max(OffBkgSub))[0][0]]
            peakOnSP = ScanParams[np.where(OnBkgSub == np.max(OnBkgSub))[0][0]]
            
            GatedOnOFFTOF = PlotGatedAvgCountsOnOff(Scan,dataON,dataOFF,\
                     timeON,timeOFF,gatesStart[i],gatesEnd[i],BkgStart,BkgEnd,error=False,\
                         display=False,\
                         extraTitle="of slowing duration %g ms, \n with expected "%slowing_time +\
                             "Off-shot mean velocity %.4g m/s"%v_exp[i])
            FittedGatedTOF, fit_resultsOff = tools.FitGaussian(GatedOnOFFTOF, ScanParams,\
                            OffBkgSub, p0=[peakOffSP, 0.3, 0.3, 0.],\
                                plot=plot, Toprint=False, display=display)
            FittedGatedTOF2, fit_resultsOn = tools.FitGaussian(FittedGatedTOF, ScanParams,\
                            OnBkgSub, p0=[peakOnSP, 0.3, 0.3, 0.],\
                                plot=plot, Toprint=False, display=display)
            vFOff = fit_resultsOff["best fit"][0]
            vFOfferr = fit_resultsOff["error"][0]
            vFOn = fit_resultsOn["best fit"][0]
            vFOnerr = fit_resultsOn["error"][0]
            vFdiff = vFOn - vFOff
            vFdifferr = np.sqrt(vFOnerr**2 + vFOfferr**2)
            print("Slowed frequency setpoint = %.3g V +- %.2g V"%(vFOn,vFOnerr))
            print("Unslowed frequency setpoint = %.3g V +- %.2g V"%(vFOff,vFOfferr))
            print("Change in frequncy setpoint (On-Off) = %.3g V +- %.2g V"%(vFdiff, vFdifferr))
        
            FitResultsOn.append(fit_resultsOn)
            FitResultsOff.append(fit_resultsOff)
            FittedGatedTOFs.append(FittedGatedTOF2)
            
            FitResultsOnWM.append(0)
            FitResultsOffWM.append(0)
            FittedGatedTOFsWM.append(0)
        
        if display:
            plt.show(FittedGatedTOF2)
        
    return FitResultsOn, FitResultsOff, FittedGatedTOFs, \
        FitResultsOnWM, FitResultsOffWM, FittedGatedTOFsWM

def Slowing(Scan, fileLabel, SigStart, SigEnd, BkgStart, BkgEnd,\
            gatesStart, gatesEnd, gateC, gateLength, distance,\
            RestSP, RestSPerr, v_exp, wavelength, RefExist,\
            RefTCLconv, RefTCLconverr,\
            showTOF=False, TOFshot=20, detector=0, showFitTOF=False, \
                plotFitTOF=False, showVelocity=True):
    
    TimeOnSPP, DataOnSPP, TimeOffSPP, DataOffSPP = GetTOFsSPP(Scan)
    
    Settings = GetScanSettings(Scan)
    #ScanParams = GetScanParameterArray(Scan)
    slowing_time = Settings["slowing time"]/1000
    print("Slowing duration is " + str(slowing_time) + " ms")
    
    f_iniTHz, f_relMHz = GetScanFreqArrayMHz(Scan)
    if int(f_iniTHz) == 542:
        TCL_WM_cali = TCL_WM_Calibration(Scan, plot=False)
        HasWM = True
        TCLconv = TCL_WM_cali['best fit'][0]
        TCLconverr = TCL_WM_cali['error'][0]
        print("TCL calibration = %.4g +- %.2g MHz"%(TCLconv, TCLconverr))
    else:
        HasWM = False
        print("Wrong fibre in WM for file " + fileLabel)
    
    BkgStartIndex = int(BkgStart * (Settings["sampleRate"]/1000))
    BkgEndIndex = int(BkgEnd * (Settings["sampleRate"]/1000))
    
    BkgOn = np.average(DataOnSPP[detector][0][BkgStartIndex:BkgEndIndex])
    BkgOff = np.average(DataOffSPP[detector][0][BkgStartIndex:BkgEndIndex])

    if showTOF:
        plt.plot(TimeOnSPP*1000, np.average(DataOnSPP[detector][TOFshot],\
                                            axis=1)-BkgOn, label="On")
        plt.plot(TimeOffSPP*1000, np.average(DataOffSPP[detector][TOFshot],\
                                             axis=1)-BkgOff, label="Off")
        plt.vlines([SigStart, SigEnd, BkgStart, BkgEnd],\
                   ymin=np.min(DataOnSPP[detector][TOFshot])-BkgOn, \
                   ymax=np.max(DataOffSPP[detector][TOFshot])-BkgOff,\
                       linestyles="dashed", colors="black")
        plt.title("TOF of the 20th scan point, averaged for all shots,\n \
                  background subtracted")
        plt.xlabel("time (ms)")
        plt.ylabel("PMT signal (V)")
        plt.ylim(-0.3, np.max(DataOnSPP[detector][TOFshot])+0.5)
        plt.legend()
        plt.show()
    
    FitResultsOn, FitResultsOff, FittedGatedTOFs,\
        FitResultsOnWM, FitResultsOffWM, FittedGatedTOFsWM = FitGatedTOFperGate(Scan,\
                                                DataOnSPP[detector], TimeOnSPP,\
                                                DataOffSPP[detector], TimeOffSPP,\
                           gatesStart, gatesEnd, gateC, BkgStart, BkgEnd,\
                           HasWM, distance, display=showFitTOF, plot=plotFitTOF,\
                               file=fileLabel)
    
    #Use setpoint to calculate velocities for now to be consistent.
    if RefExist:
        if HasWM:
            velocityFig, meanVOn, meanVOnerr, meanVOff, meanVOfferr = \
                VelocityOnOff(FitResultsOn, FitResultsOff, RestSP, RestSPerr, v_exp,\
                    TCLconv, TCLconverr, wavelength, slowing_time, gateC, gateLength,\
                        file=fileLabel, display=showVelocity)
        else:
            velocityFig, meanVOn, meanVOnerr, meanVOff, meanVOfferr = \
                VelocityOnOff(FitResultsOn, FitResultsOff, RestSP, RestSPerr, v_exp,\
                    RefTCLconv, RefTCLconverr, wavelength, slowing_time, gateC, gateLength,\
                        file=fileLabel, display=showVelocity)
            #Use probe scan's TCL conversion if fiber is wrong in WM
        
        return velocityFig, meanVOn, meanVOnerr, meanVOff, meanVOfferr, \
            FittedGatedTOFs, FittedGatedTOFsWM, slowing_time
    
    else:
        return 0, 0, 0, 0, 0, FittedGatedTOFs, FittedGatedTOFsWM, slowing_time

#%% Functions for Blocks
def ReadBlockInZippedXML(Filename):
    ss = Data.EDM.BlockSerializer()
    Block = ss.DeserializeBlockFromZippedXML(Filename,"block.xml")
    # TODO: Adjust for zip-files with multiple passes
    return Block

def ExtractMagneticFields(Block, TOFnumber, Gain):
    NrShots = len(Block.Points)
    TOFlength = len(Block.Points[0].Shot.TOFs[TOFnumber].Data)
    Data = np.full((NrShots, TOFlength), np.nan)
    Names = GetDetectorNames(Block)
    Factor = 1
    Offset = 0
    if Names[TOFnumber][0:6] == 'quSpin':
        if Gain ==3:
            Factor = 1/8.1*1000 # Converts to pT
        elif Gain==1:
            Factor = 1/2.7*1000
        elif Gain == 0.33:
            Factor = 1/0.9*1000
        else:
            Factor = 1
    elif Names[TOFnumber][0:6] == 'bartin':
        Factor = 10000000 # 1V = 10uT
    elif Names[TOFnumber][0:6] == 'MiniFl':
        Offset = 2.5
        Factor = 50e6 # (OUT+ - 2.5)*50 to convert from V to uT
    for PointNumber in range(NrShots):
        Data[PointNumber,:] = (np.array(Block.Points[PointNumber].Shot.TOFs[TOFnumber].Data)-Offset)*Factor
    return Data

def ExtractAverageMagneticFields(Block, TOFnumber, Gain):
    NrShots = len(Block.Points)
    Data = np.full((NrShots), np.nan)
    DataStd = np.full((NrShots), np.nan)
    DataNr = np.full((NrShots), np.nan)
    Names = GetDetectorNames(Block)
    Factor = 1
    Offset = 0
    if Names[TOFnumber][0:6] == 'quSpin':
        if Gain ==3:
            Factor = 1/8.1*1000 # Converts to pT
        elif Gain==1:
            Factor = 1/2.7*1000
        elif Gain == 0.33:
            Factor = 1/0.9*1000
        else:
            Factor = 1
    elif Names[TOFnumber][0:6] == 'bartin':
        Factor = 10000000 # 1V = 10uT
    elif Names[TOFnumber][0:6] == 'MiniFl':
        Offset = 2.5
        Factor = 50e6 # (OUT+ - 2.5)*50 to convert from V to uT
    for PointNumber in range(NrShots):
        Dataset = (np.array(Block.Points[PointNumber].Shot.TOFs[TOFnumber].Data)-Offset)*Factor
        Data[PointNumber] = np.mean(Dataset)
        DataStd[PointNumber] = np.std(Dataset)
        DataNr[PointNumber] = len(Dataset)
    return Data, DataStd, DataNr

def ExtractAverageMagneticFieldSegments(Block, TOFnumber, Gain, NrSegments):
    NrShots = len(Block.Points)
    Data = np.full((NrShots,NrSegments), np.nan)
    DataStd = np.full((NrShots,NrSegments), np.nan)
    DataNr = np.full((NrShots,NrSegments), np.nan)
    Names = GetDetectorNames(Block)
    Factor = 1
    Offset = 0
    if Names[TOFnumber][0:6] == 'quSpin':
        if Gain ==3:
            Factor = 1/8.1*1000 # Converts to pT
        elif Gain==1:
            Factor = 1/2.7*1000
        elif Gain == 0.33:
            Factor = 1/0.9*1000
        else:
            Factor = 1
    elif Names[TOFnumber][0:6] == 'bartin':
        Factor = 10000000 # 1V = 10uT
    elif Names[TOFnumber][0:6] == 'MiniFl':
        Offset = 2.5
        Factor = 50e6 # (OUT+ - 2.5)*50 to convert from V to uT
    for PointNumber in range(NrShots):
        Dataset = (np.array(Block.Points[PointNumber].Shot.TOFs[TOFnumber].Data)-Offset)*Factor
        for Seg in range(NrSegments):
            Datalength = len(Dataset)
            Seglength = int(Datalength/NrSegments)
            Data[PointNumber,Seg] = np.mean(Dataset[Seglength*Seg:Seglength*(Seg+1)])
            DataStd[PointNumber,Seg] = np.std(Dataset[Seglength*Seg:Seglength*(Seg+1)])
            DataNr[PointNumber,Seg] = len(Dataset[Seglength*Seg:Seglength*(Seg+1)])
    return Data, DataStd, DataNr

def ExtractAverageMagneticFieldTimeseries(Block, TOFnumber, Gain):
    Datalength = len(Block.Points[0].Shot.TOFs[TOFnumber].Data)
    Data = np.full((Datalength,4), np.nan)
    DataStd = np.full((Datalength,4), np.nan)
    DataNr = np.full((Datalength,4), np.nan)
    Labels = ['E- switch before', 'E- no switch', 'E+ no switch', 'E+ switch before']
    Names = GetDetectorNames(Block)
    
    Factor = 1
    Offset = 0
    if Names[TOFnumber][0:6] == 'quSpin':
        if Gain ==3:
            Factor = 1/8.1*1000 # Converts to pT
        elif Gain==1:
            Factor = 1/2.7*1000
        elif Gain == 0.33:
            Factor = 1/0.9*1000
        else:
            Factor = 1
    elif Names[TOFnumber][0:6] == 'bartin':
        Factor = 10000000 # 1V = 10uT
    elif Names[TOFnumber][0:6] == 'MiniFl':
        Offset = 2.5
        Factor = 50e6 # (OUT+ - 2.5)*50 to convert from V to uT

    # Get the Efield pattern
    EfieldPattern = ExtractEfieldWaveformFromBlock(Block, 1)
    Switches = np.diff(EfieldPattern)
    Switches = np.insert(Switches,0,0)
    States = Switches + EfieldPattern
    Values = [-3, -1, 1, 3]
    for i in range(4):
        Indi = np.where(States == Values[i])[0]
        Dataset = np.full((len(Indi),Datalength), np.nan)
        for j in range(len(Indi)):
            Dataset[j,:] = (np.array(Block.Points[int(Indi[j])].Shot.TOFs[TOFnumber].Data)-Offset)*Factor
        for k in range(Datalength):
            Data[k,i] = np.mean(Dataset[:,k])
            DataStd[k,i] = np.std(Dataset[:,k])
            DataNr[k,i] = len(Dataset[:,k])
    return Data, DataStd, DataNr, Labels


def ExtractAverageMagneticFieldsAnd50HzPhase(Block, TOFnumber, Gain):
    NrShots = len(Block.Points)
    Data = np.full((NrShots), np.nan)
    DataStd = np.full((NrShots), np.nan)
    DataNr = np.full((NrShots), np.nan)
    Phases = np.full((NrShots), np.nan)
    Names = GetDetectorNames(Block)
    Factor = 1
    Offset = 0
    if Names[TOFnumber][0:6] == 'quSpin':
        if Gain ==3:
            Factor = 1/8.1*1000 # Converts to pT
        elif Gain==1:
            Factor = 1/2.7*1000
        elif Gain == 0.33:
            Factor = 1/0.9*1000
        else:
            Factor = 1
    elif Names[TOFnumber][0:6] == 'bartin':
        Factor = 10000000 # 1V = 10uT
    elif Names[TOFnumber][0:6] == 'MiniFl':
        Offset = 2.5
        Factor = 50e6 # (OUT+ - 2.5)*50 to convert from V to uT
    for PointNumber in range(NrShots):
        Dataset = (np.array(Block.Points[PointNumber].Shot.TOFs[TOFnumber].Data)-Offset)*Factor
        Time = np.array(Block.Points[PointNumber].Shot.TOFs[TOFnumber].Times)
        Data[PointNumber] = np.mean(Dataset)
        DataStd[PointNumber] = np.std(Dataset)
        DataNr[PointNumber] = len(Dataset)
        Phases[PointNumber] = Dataset*np.sin(2*np.pi*50*Time)
    return Data, DataStd, DataNr


def ExtractEfieldWaveform(Block, Emagnitude):
    NrBits = len(Block.Config.GetModulationByName('E').Waveform.Code)
    BitString = ''
    for ind in range(NrBits):
        if Block.Config.GetModulationByName('E').Waveform.Code[ind]:
            BitString = BitString + '1'
        else:
            BitString = BitString + '0'
    NrShots = len(Block.Points)
    Shots = [x for x in range(NrShots)]
    EfieldBinary = int(BitString,2)
    Pattern = [None]*len(Shots)
    for i in range(len(Shots)):
        BitMultiplication = Shots[i]&EfieldBinary
        State = format(BitMultiplication,'08b')
        Pattern[i] = 1-2*np.mod(State.count('1'),2)
    if Block.Config.GetModulationByName('E').Waveform.Inverted:
        EfieldPattern = np.array(Pattern)*Emagnitude*(-1)
    else:
        EfieldPattern = np.array(Pattern)*Emagnitude
    return EfieldPattern

def ExtractEfieldWaveformFromBlock(Block, Emagnitude):
    Bits = Block.Config.GetModulationByName('E').Waveform.Bits
    EfieldPattern = np.full((len(Bits)),np.nan)
    for i in range(len(Bits)):
        if Bits[i] == True:
            EfieldPattern[i] = Emagnitude
        else:
            EfieldPattern[i] = -Emagnitude
    return EfieldPattern

def ExtractBfieldWaveformFromBlock(Block):
    Bits = Block.Config.GetModulationByName('B').Waveform.Bits
    Bmagnitude = Block.Config.GetModulationByName('B').PhysicalStep
    BfieldPattern = np.full((len(Bits)),np.nan)
    for i in range(len(Bits)):
        if Bits[i] == True:
            BfieldPattern[i] = Bmagnitude
        else:
            BfieldPattern[i] = -Bmagnitude
    return BfieldPattern

def ExtractdBfieldWaveformFromBlock(Block):
    Bits = Block.Config.GetModulationByName('DB').Waveform.Bits
    dBmagnitude = Block.Config.GetModulationByName('DB').PhysicalStep
    BfieldPattern = np.full((len(Bits)),np.nan)
    for i in range(len(Bits)):
        if Bits[i] == True:
            BfieldPattern[i] = dBmagnitude
        else:
            BfieldPattern[i] = -dBmagnitude
    return BfieldPattern


def GetDetectorNames(Block):
    DetectorNamesList = []
    for name in Block.detectors:
        DetectorNamesList.append(name)
    return DetectorNamesList

def ExtractTOFsfromBlock(Block, TOFnumber):
    NrShots = len(Block.Points)
    TOFlength = len(Block.Points[0].Shot.TOFs[TOFnumber].Data)
    Data = np.full((NrShots, TOFlength), np.nan)
    Factor = 225
    for PointNumber in range(NrShots):
        Data[PointNumber,:] = np.array(Block.Points[PointNumber].Shot.TOFs[TOFnumber].Data)*Factor
    return Data

def GetTOFsFromBlock(Block, TOFnumber):
    """Returns the TOFs of a block. The datasets are On/Off shots and for each 
    detector (TOFs in one shot)"""
    SampleRate = Block.Config.Settings["clockFrequency"]
    NrShots = len(Block.Points)
    TOFlength = len(Block.Points[0].Shot.TOFs[0].Data)
    Time = np.array(Block.Points[0].Shot.TOFs[0].Times)/SampleRate
    Data = np.empty((TOFlength, NrShots, 1))*np.nan
    for indPoint in range(NrShots):
        DataTemp = np.array(Block.Points[indPoint].Shot.TOFs[TOFnumber].Data)
        Data[:,indPoint,0] = DataTemp
    return Time, Data

def GetShotTimestampsFromBlock(Block):
    NrShots = len(Block.Points)
    TimeStamps = np.full((NrShots),np.nan)
    for i in range(NrShots):
        T = Block.Points[i].Shot.TimeStamp
        TimeStamps[i] = datetime.datetime.strptime(T.ToString("dd/MM/yyyy HH:mm:ss.ffffff+00:00"), '%d/%m/%Y %H:%M:%S.%f%z').timestamp()
    return TimeStamps

def GetBlockConfigurationList(Block):
    return list(Block.Config.Settings.StringKeyList)

def GetAppliedBiasCurrent(Block):
    """Extract the total current applied per point in the block from the applied 
    bias current and the B and dB step. Value is returned in .
    """
    NrShots = len(Block.Points)
    Itotal = np.full((NrShots),np.nan)

    # Read the bias current always applied
    # Ibias = Block.Config.Settings["bBiasV"]
    Ibias = Block.Config.GetModulationByName('B').PhysicalCentre
    B = ExtractBfieldWaveformFromBlock(Block)
    dB = ExtractdBfieldWaveformFromBlock(Block)
    Itotal = Ibias - B + np.sign(B)*dB
    return Itotal

def GetBSwitchState(Block):
    BitsB = Block.Config.GetModulationByName('B').Waveform.Bits
    BitsdB = Block.Config.GetModulationByName('DB').Waveform.Bits
    SwitchState = np.full((len(BitsB)),np.nan)
    for i in range(len(BitsB)):
        if (BitsB[i] == False) & (BitsdB[i] == False):
            SwitchState[i] = 0
        elif (BitsB[i] == False) & (BitsdB[i] == True):
            SwitchState[i] = 1
        elif (BitsB[i] == True) & (BitsdB[i] == False):
            SwitchState[i] = 2
        elif (BitsB[i] == True) & (BitsdB[i] == True):
            SwitchState[i] = 3
    return SwitchState

def GetSettleTime(Block):
    SettleTime = Block.Config.Settings["eRampUpDelay"]
    return SettleTime
    

#%% Function for analysis

def ScaledMAD(x):
    """
    Calculate the scaled median absolute deviation (MAD), should correspond to the 
    standard deviation for a dataset without outliers

    Parameters
    ----------
    x : array of floats
        Array of which the scaled MAD should be determined.

    Returns
    -------
    float
        The scaled MAD of the array x.

    """
    c = -1/(np.sqrt(2)*erfcinv(3/2))
    return c*np.median(np.abs(x-np.median(x)))

def DetectOutliersOfDistributionMAD(x, MADlevel):
    Median = np.median(x)
    Sigma = ScaledMAD(x)
    Indi = np.abs(x-Median) > MADlevel*Sigma
    return Indi

def MovingAverage(data,N):
    ma = np.full((len(data)), np.nan)
    for ind in range(len(data)):
        if (ind < N/2-1) | (ind > len(data)-N/2):
            continue
        else:
            datacut = data[ind-int(N/2):ind+int(N/2)]
            ma[ind] = np.mean(datacut[~np.isnan(datacut)])
    return ma


#%% Shared processing functions (used by the analysis GUI, also usable in scripts)
'''These work on numpy arrays read out of a Scan once with ExtractScanArrays,
   make no plots and return their results, so the analysis GUI (analysis_gui/)
   and scripts can plot the same numbers however they like. They follow the
   calculations of the *_SL.py analysis scripts, which are left unchanged.
   TOF arrays are [scan point, time sample, shot] for one detector, or
   [detector, scan point, time sample, shot] as GetTOFsSPP returns them.'''
from scipy.stats import binned_statistic

def ExtractScanArrays(Scan):
    """Reads everything the shared processing functions need out of a Scan,
    as numpy arrays (the .NET Scan is slow to read, so do it once per scan).
    "wm THz" is analog input 0 plus the analog offset at each scan point
    (as GetScanFreqArrayTHz), or None if no analog inputs were recorded."""
    Settings = GetScanSettings(Scan)
    TimeOn, DataOn, TimeOff, DataOff = GetTOFsSPP(Scan)
    NrPoints = len(Scan.Points)
    if len(Scan.Points[0].Analogs) > 0:
        offset = Scan.ScanSettings["analog:offset"]
        WM = np.array([Scan.Points[i].Analogs[0] for i in range(NrPoints)])
        WM = WM + (0 if offset is None else offset)
    else:
        WM = None
    HasOff = not isinstance(DataOff, list)  # GetTOFsSPP returns [] without Off shots
    return {"settings": Settings,
            "scan params": GetScanParameterArray(Scan),
            "wm THz": WM,
            "time on": np.asarray(TimeOn), "on": DataOn,
            "time off": np.asarray(TimeOff) if HasOff else None,
            "off": DataOff if HasOff else None}

def ScanTconv(Arrays):
    """Sample period in ms, to turn summed TOF samples into ms.V"""
    Tconv = Arrays["settings"]["Tconv"]
    if Tconv is None:
        raise ValueError("No shot:sampleRate saved in this scan - can't convert TOFs to ms.V")
    return Tconv

def DetectorTOFs(Arrays, shot, detector=0):
    """TOFs [point, time, shot] of one detector, for shot = "on" or "off"."""
    if Arrays[shot] is None:
        raise ValueError("This scan has no Off shots")
    NrDetectors = Arrays[shot].shape[0]
    if detector >= NrDetectors:
        raise ValueError("Detector %d asked for, but this scan has %d detector(s)"
                         % (detector, NrDetectors))
    return Arrays[shot][detector]

def GateMask(Time, Start, Stop):
    """Samples of a TOF inside the gate (Start, Stop), in ms, and the gate
    length in s measured from the first to the last sample in it, as
    GetGatedAvgCounts does."""
    Indi = (Time*1000 > Start) & (Time*1000 < Stop)
    IndiArray = np.where(Indi)[0]
    if len(IndiArray) == 0:
        raise ValueError("No TOF samples between %g ms and %g ms (the TOF runs from %g to %g ms)"
                         % (Start, Stop, Time[0]*1000, Time[-1]*1000))
    return Indi, Time[IndiArray[-1]] - Time[IndiArray[0]]

def GatedShots(TOFData, Time, SigStart, SigEnd, BkgStart=None, BkgEnd=None, Tconv=1.):
    """Gated TOF of every shot, [point, shot]: the sum over the signal gate
    minus the sum over the background gate scaled by the ratio of the gate
    lengths (as GatedAvgCountsOnOff), times Tconv. TOFData is [point, time, shot].
    No background subtraction if BkgStart is None."""
    Indi, Window = GateMask(Time, SigStart, SigEnd)
    Gated = np.sum(TOFData[:, Indi, :], axis=1)
    if BkgStart is not None:
        BkgIndi, BkgWindow = GateMask(Time, BkgStart, BkgEnd)
        Gated = Gated - np.sum(TOFData[:, BkgIndi, :], axis=1) * Window/BkgWindow
    return Gated * Tconv

def MeanAndSEM(Values, axis=0, ddof=0):
    """Mean and standard error of the mean along axis. The SEM is 0 when
    there is only one value."""
    Values = np.asarray(Values, dtype=float)
    n = Values.shape[axis]
    Mean = np.mean(Values, axis=axis)
    if n < 2:
        return Mean, np.zeros_like(Mean)
    return Mean, np.std(Values, axis=axis, ddof=ddof)/np.sqrt(n)

def RatioWithError(Num, NumErr, Den, DenErr):
    """Num/Den with the relative errors added in quadrature"""
    Ratio = Num/Den
    return Ratio, np.abs(Ratio)*np.sqrt((NumErr/Num)**2 + (DenErr/Den)**2)

def DiffWithError(Num, NumErr, Den, DenErr):
    """Num/Den with the relative errors added in quadrature"""
    Diff = Num-Den
    return Diff, np.abs(Diff)*np.sqrt((NumErr/Num)**2 + (DenErr/Den)**2)

def PairedRatioWithError(NumShots, DenShots, axis=0, ddof=0):
    """mean(NumShots)/mean(DenShots) along axis, with its standard error from
    the shots taken in pairs (shot i of each from the same cycle), so the
    correlation between them is included:
    err = std(Num_i - Ratio*Den_i)/sqrt(n)/|mean(Den)| (first order).
    Falls back to RatioWithError (independent) if the shapes differ."""
    NumShots = np.asarray(NumShots, dtype=float)
    DenShots = np.asarray(DenShots, dtype=float)
    Num, NumErr = MeanAndSEM(NumShots, axis=axis, ddof=ddof)
    Den, DenErr = MeanAndSEM(DenShots, axis=axis, ddof=ddof)
    if NumShots.shape != DenShots.shape:
        return RatioWithError(Num, NumErr, Den, DenErr)
    Ratio = Num/Den
    _, ResidErr = MeanAndSEM(NumShots - np.expand_dims(Ratio, axis)*DenShots,
                             axis=axis, ddof=ddof)
    return Ratio, ResidErr/np.abs(Den)

def PairedDiffWithError(NumShots, DenShots, axis=0, ddof=0):
    """mean(NumShots)-mean(DenShots) along axis, with its standard error from
    the shots taken in pairs (shot i of each from the same cycle), so the
    correlation between them is included:
    err = std(Num_i - Ratio*Den_i)/sqrt(n)/|mean(Den)| (first order).
    Falls back to RatioWithError (independent) if the shapes differ."""
    NumShots = np.asarray(NumShots, dtype=float)
    DenShots = np.asarray(DenShots, dtype=float)
    Num, NumErr = MeanAndSEM(NumShots, axis=axis, ddof=ddof)
    Den, DenErr = MeanAndSEM(DenShots, axis=axis, ddof=ddof)
    if NumShots.shape != DenShots.shape:
        return DiffWithError(Num, NumErr, Den, DenErr)
    Diff = Num-Den
    _, ResidErr = MeanAndSEM(NumShots - np.expand_dims(Diff, axis)*DenShots,
                             axis=axis, ddof=ddof)
    return Diff, ResidErr/np.abs(Den)

def GatedOnOff(Arrays, SigStart, SigEnd, BkgStart, BkgEnd, detector=0):
    """Background-subtracted gated TOFs (ms.V) of the On and Off shots at each
    scan point, averaged over the shots of the point, with their standard
    errors. The means are the same as GatedAvgCountsOnOff."""
    Tconv = ScanTconv(Arrays)
    Result = {}
    Shots = {}
    for shot in ["on", "off"]:
        Gated = GatedShots(DetectorTOFs(Arrays, shot, detector), Arrays["time " + shot],
                           SigStart, SigEnd, BkgStart, BkgEnd, Tconv)
        Shots[shot] = Gated
        Result[shot], Result[shot + " err"] = MeanAndSEM(Gated, axis=1)
    # 2026-11-11: ratio error from the paired On/Off shots (same cycle), was
    # the On and Off errors in quadrature as if independent
    Result["ratio"], Result["ratio err"] = PairedRatioWithError(Shots["on"], Shots["off"], axis=1)
    return Result

def FitModel(Model, x, y, p0, Variables, sigma=None, absolute_sigma=False):
    """curve_fit that returns a failed fit instead of raising:
    {"Variables", "best fit", "error", "ok", "message"}, NaNs if it failed."""
    try:
        fit, cov = curve_fit(Model, x, y, p0=p0, sigma=sigma, absolute_sigma=absolute_sigma)
        err = np.sqrt(np.diag(cov))
        ok = bool(np.all(np.isfinite(err)))
        message = "" if ok else "fit errors could not be estimated"
    except (RuntimeError, ValueError, TypeError) as e:
        fit = np.full(len(p0), np.nan)
        err = np.full(len(p0), np.nan)
        ok = False
        message = str(e)
    return {"Variables": Variables, "best fit": np.asarray(fit), "error": np.asarray(err),
            "ok": ok, "message": message}

def FourShotGatedOnOff(Arrays, SigStart, SigEnd, YAGOnDetector=0, YAGOffDetector=1):
    """As GatedOnOff, for a 4-shot scan: the background of each shot is its
    YAG Off shot in the same gate (YAG On and Off saved as detectors
    YAGOnDetector and YAGOffDetector), instead of a background gate. Gated
    TOFs in ms.V, averaged over the shots of each point, with standard errors,
    and the On/Off ratio."""
    Tconv = ScanTconv(Arrays)
    Result = {}
    for shot in ["on", "off"]:
        TOFs = DetectorTOFs(Arrays, shot, YAGOnDetector) - DetectorTOFs(Arrays, shot, YAGOffDetector)
        Gated = GatedShots(TOFs, Arrays["time " + shot], SigStart, SigEnd, Tconv=Tconv)
        Result[shot], Result[shot + " err"] = MeanAndSEM(Gated, axis=1)
    Result["ratio"], Result["ratio err"] = RatioWithError(Result["on"], Result["on err"],
                                                          Result["off"], Result["off err"])
    return Result

def FitDecay(x, y, p0, sigma=None, absolute_sigma=False):
    """Exponential decay fit (tools.exp_decay: amplitude, lifetime, offset).
    "ok" is False if the fit failed or the lifetime error isn't smaller than
    the lifetime, the bad-fit test of Duration_batch_SL.py."""
    Fit = FitModel(tools.exp_decay, x, y, p0, ["amplitude", "lifetime", "offset"],
                   sigma=sigma, absolute_sigma=absolute_sigma)
    Fit["ok"] = Fit["ok"] and Fit["error"][1] < abs(Fit["best fit"][1])
    return Fit

def AverageDecayGroup(Ratios, x, p0, Weighted=True):
    """Point-by-point mean of the On/Off ratio curves of a group of Duration
    scans (same scan points) and an exponential decay fit, as the "Selectively
    average and fit" cell of Duration_batch_SL.py: the standard error is
    np.std/sqrt(n), and with more than one curve it is the fit's sigma
    (absolute if Weighted)."""
    Ratios = np.asarray(Ratios, dtype=float)
    Avg, SEM = MeanAndSEM(Ratios, axis=0)
    sigma = None
    if len(Ratios) > 1 and np.all(SEM > 0):
        sigma = SEM
    Fit = FitDecay(x, Avg, p0, sigma=sigma, absolute_sigma=Weighted and sigma is not None)
    Fit["weighted"] = sigma is not None and Weighted
    return Avg, SEM, Fit

def ScatteringRate(tau, tauerr, BR):
    """Photon scattering rate (1/time unit of tau, so MHz for tau in us) from the
    lifetime of the population in the cycle, with branching ratio BR back into it"""
    Scat = -1 / (tau * np.log(BR))
    Scaterr = tauerr / (tau**2 * abs(np.log(BR)))
    return Scat, Scaterr

def SetpointScanAxis(Arrays, fTHz, Mode="auto", TCLcal=None, TCLcalerr=None, ManualTCL=False):
    """How the x axis of a setpoint scan is read, following setpointScan_batch_SL.py.
    Returns a dict with "mode":
      "WM":       the wavemeter reading of the scanned laser (THz)
      "WM lock":  the scan parameter, in GHz from the lock offset "offset" (THz)
      "setpoint": the TCL setpoint (V), with "TCLconv" in MHz/V
    Mode "auto" decides as the script: if the WM channel is at fTHz, fit the
    TCL-WM calibration; a slope under 800 means the WM doesn't follow the scan
    (then WM lock if the scan saved a frequency offset, otherwise setpoint).
    Without the WM at fTHz: WM lock with an offset, otherwise setpoint with the
    manual calibration TCLcal. Mode "WM", "WM lock" or "setpoint" forces it.
    ManualTCL: always use TCLcal for setpoints, even with a WM calibration."""
    Settings = Arrays["settings"]
    WM = Arrays["wm THz"]
    Offset = Settings["Freq offset THz"]
    Axis = {"mode": None, "offset": Offset, "cal": None, "note": "",
            "TCLconv": TCLcal, "TCLconverr": TCLcalerr, "WM channel THz": None}

    WMatF = WM is not None and int(WM[0]) == fTHz
    if WM is not None:
        Axis["WM channel THz"] = WM[0]
    if WMatF:
        # TCL-WM calibration as TCL_WM_Calibration: MHz from the first point vs scan parameter
        Axis["cal"] = FitModel(tools.Line, Arrays["scan params"], (WM - WM[0])*1e6,
                               [-150., 0.], ["slope", "shift"])
        if not ManualTCL:
            Axis["TCLconv"] = Axis["cal"]["best fit"][0]
            Axis["TCLconverr"] = Axis["cal"]["error"][0]

    if Mode == "auto":
        if WMatF and Axis["cal"]["best fit"][0] >= 800:
            Axis["mode"] = "WM"
        elif Offset is not None:
            Axis["mode"] = "WM lock"
        else:
            Axis["mode"] = "setpoint"
        if WMatF and Axis["mode"] != "WM":
            Axis["note"] = ("WM at %.7g THz, TCL-WM slope %.4g < 800: WM not following the scan"
                            % (WM[0], Axis["cal"]["best fit"][0]))
        elif WM is not None and not WMatF:
            Axis["note"] = "WM channel at %.7g THz, not %g THz" % (WM[0], fTHz)
    elif Mode == "WM":
        if WM is None:
            raise ValueError("X axis forced to WM, but this scan has no WM reading")
        Axis["mode"] = "WM"
    elif Mode == "WM lock":
        if Offset is None:
            raise ValueError("X axis forced to WM lock, but this scan has no frequency offset (out:offset)")
        Axis["mode"] = "WM lock"
    elif Mode == "setpoint":
        Axis["mode"] = "setpoint"
    else:
        raise ValueError("Unknown x axis mode " + str(Mode))
    return Axis

def GatedOnOnly(Arrays, SigStart, SigEnd, BkgStart, BkgEnd, detector=0):
    """As GatedOnOff, but from the On shots alone, for scans with no Off shots
    (or Off shots to leave out): "on" and "on err" as GatedOnOff, "off" and
    "off err" NaN, and "ratio"/"ratio err" the gated On signal itself (ms.V)
    so it takes the place of the On/Off ratio in the setpoint analysis."""
    Gated = GatedShots(DetectorTOFs(Arrays, "on", detector), Arrays["time on"],
                       SigStart, SigEnd, BkgStart, BkgEnd, ScanTconv(Arrays))
    Result = {}
    Result["on"], Result["on err"] = MeanAndSEM(Gated, axis=1)
    Result["off"] = np.full_like(Result["on"], np.nan)
    Result["off err"] = np.full_like(Result["on"], np.nan)
    Result["ratio"], Result["ratio err"] = Result["on"].copy(), Result["on err"].copy()
    return Result

def SetpointScanCurves(Arrays, Axis, SigStart, SigEnd, BkgStart, BkgEnd, detector=0, IgnoreOff=False):
    """Gated On/Off TOFs of a setpoint scan and their ratio, sorted by the scan
    parameter (up-down scans run alternate passes in decreasing order).
    "X" is the WM reading (THz) in WM mode and the scan parameter otherwise,
    as X_f_THz in setpointScan_batch_SL.py.
    IgnoreOff: use the On shots only (GatedOnOnly), so "ratio" is the gated
    On signal - for scans with no Off shots (nothing switched off)."""
    if IgnoreOff:
        Gated = GatedOnOnly(Arrays, SigStart, SigEnd, BkgStart, BkgEnd, detector)
    else:
        if Arrays["off"] is None:
            raise ValueError("This scan has no Off shots - use IgnoreOff=True ('Ignore Off shots' "
                             "in the GUI) to analyse the On shots alone")
        Gated = GatedOnOff(Arrays, SigStart, SigEnd, BkgStart, BkgEnd, detector)
    ScanParams = Arrays["scan params"]
    order = np.argsort(ScanParams, kind='stable')
    Curves = {key: np.asarray(Gated[key])[order] for key in Gated}
    Curves["setpoint"] = ScanParams[order]
    if Axis["mode"] == "WM":
        Curves["X"] = Arrays["wm THz"][order]
    else:
        Curves["X"] = ScanParams[order]
    return Curves

def SetpointToFreqTHz(X, Axis, SET=None, SETfreq=None):
    """Absolute laser frequency (THz) of x values of SetpointScanCurves:
    the WM reading, the WM lock offset + scan parameter (GHz), or for setpoints
    SETfreq at SET (V) and the TCL calibration (MHz/V). None if unknown."""
    X = np.asarray(X, dtype=float)
    if Axis["mode"] == "WM":
        return X
    elif Axis["mode"] == "WM lock":
        return Axis["offset"] + X*1e-3
    elif SET is None or SETfreq is None or Axis["TCLconv"] is None:
        return None
    return SETfreq + (X - SET)*Axis["TCLconv"]*1e-6

def FreqToVelocity(FreqTHz, RestFreq, wavelength):
    """Velocity (m/s) addressed by a counter-propagating slowing beam: red
    detuning from RestFreq (THz) means molecules moving towards the beam.
    wavelength in m."""
    return -(np.asarray(FreqTHz) - RestFreq)*1e12*wavelength

def BinXY(X, Y, step):
    """Mean of Y in bins of X of width step, with the SEM and number of points
    of each bin; empty bins dropped. Bins with a single point (or no spread)
    get the mean SEM of the others, as setpointScan_batch_SL.py.
    The bins are centred on min(X) + k*step, so passes taken at the same scan
    points with step = the scan step put each scan point in its own bin."""
    X = np.asarray(X, dtype=float)
    Y = np.asarray(Y, dtype=float)
    edges = np.arange(np.min(X) - step/2, np.max(X) + step, step)
    if len(edges) < 2:
        edges = np.array([np.min(X) - step/2, np.min(X) + step/2])
    means, _, _ = binned_statistic(X, Y, statistic='mean', bins=edges)
    counts, _, _ = binned_statistic(X, Y, statistic='count', bins=edges)
    stds, _, _ = binned_statistic(X, Y, statistic=lambda v: np.std(v, ddof=1) if len(v) > 1 else np.nan,
                                  bins=edges)
    centres = (edges[:-1] + edges[1:])/2
    valid = ~np.isnan(means)
    BinnedX, BinnedY, BinnedN = centres[valid], means[valid], counts[valid].astype(int)
    BinnedYerr = stds[valid]/np.sqrt(BinnedN)
    no_sem = ~(np.isfinite(BinnedYerr) & (BinnedYerr > 0))
    if np.any(no_sem) and np.any(~no_sem):
        BinnedYerr[no_sem] = np.mean(BinnedYerr[~no_sem])
    return BinnedX, BinnedY, BinnedYerr, BinnedN

def GaussianPeakFit(X, Y, Yerr=None):
    """Gaussian (tools.Gaussian: mean, std, amplitude, offset) fitted to a peak
    or dip, whichever deviates most from the median, as the Fitting cell of
    setpointScan_batch_SL.py. Weighted by Yerr (absolute) if given. Adds the
    FWHM with its error and the reduced chi^2 (weighted fits only)."""
    X = np.asarray(X, dtype=float)
    Y = np.asarray(Y, dtype=float)
    baseline = np.median(Y)
    iPeak = np.argmax(np.abs(Y - baseline))
    p0 = [X[iPeak], (np.max(X) - np.min(X))/10, Y[iPeak] - baseline, baseline]
    Fit = FitModel(tools.Gaussian, X, Y, p0, ["mean", "std", "amplitude", "offset"],
                   sigma=Yerr, absolute_sigma=Yerr is not None)
    FWHMfac = 2*np.sqrt(2*np.log(2))
    Fit["FWHM"] = abs(Fit["best fit"][1])*FWHMfac
    Fit["FWHM err"] = Fit["error"][1]*FWHMfac
    Fit["reduced chi2"] = np.nan
    if Yerr is not None and Fit["ok"] and len(Y) > 4:
        Fit["reduced chi2"] = np.sum(((Y - tools.Gaussian(X, *Fit["best fit"]))/Yerr)**2)/(len(Y) - 4)
    return Fit

def FourShotGated(Arrays, SigStart, SigEnd, YAGOnDetector=0, YAGOffDetector=1):
    """Gated TOFs of a 4-shot scan at each scan point, slowing On and Off:
    the YAG Off shot is subtracted from the YAG On shot (saved as detectors 0
    and 1), integrated over the gate in ms.V (sum of the samples times the
    sample period in ms, ScanTconv) and averaged over the shots of the point.
    GetGatedAvgCounts4Shot gives the plain sum (V x samples), i.e. this
    divided by ScanTconv."""
    Tconv = ScanTconv(Arrays)
    Result = {}
    for shot in ["on", "off"]:
        TOFs = DetectorTOFs(Arrays, shot, YAGOnDetector) - DetectorTOFs(Arrays, shot, YAGOffDetector)
        Gated = GatedShots(TOFs, Arrays["time " + shot], SigStart, SigEnd, Tconv=Tconv)
        Result[shot], Result[shot + " err"] = MeanAndSEM(Gated, axis=1)
    return Result

def GatedOnOffDifference(Arrays, SigStart, SigEnd, BkgStart=None, BkgEnd=None, detector=0,
                         FourShot=False, YAGOnDetector=0, YAGOffDetector=1):
    """Gated On-Off difference (ms.V) over all the shots of a scan, with its
    standard error (ddof=1), as the Gated TOF cell of
    TOFcollectorONOFF_4shot_batch_SL.py: the On-Off difference of each cycle is
    gated, then averaged over every shot, so the error keeps the On/Off pairing.
    FourShot: the YAG Off detector is subtracted from the YAG On one (no
    background gate); otherwise detector with the background gate.
    Returns (mean, sem, number of shots)."""
    Tconv = ScanTconv(Arrays)
    Gated = {}
    for shot in ["on", "off"]:
        if FourShot:
            TOFs = DetectorTOFs(Arrays, shot, YAGOnDetector) - DetectorTOFs(Arrays, shot, YAGOffDetector)
            Gated[shot] = GatedShots(TOFs, Arrays["time " + shot], SigStart, SigEnd, Tconv=Tconv)
        else:
            Gated[shot] = GatedShots(DetectorTOFs(Arrays, shot, detector), Arrays["time " + shot],
                                     SigStart, SigEnd, BkgStart, BkgEnd, Tconv)
    if Gated["on"].shape != Gated["off"].shape:
        raise ValueError("On and Off shots don't pair up (%s vs %s)"
                         % (Gated["on"].shape, Gated["off"].shape))
    Diff = (Gated["on"] - Gated["off"]).ravel()
    Mean, SEM = MeanAndSEM(Diff, ddof=1)
    return Mean, SEM, len(Diff)

def FourShotPointTOFs(Arrays, shot, YAGOnDetector=0, YAGOffDetector=1):
    """YAG On - YAG Off TOFs of a 4-shot scan averaged over the shots of each
    point, [point, time]"""
    TOFs = DetectorTOFs(Arrays, shot, YAGOnDetector) - DetectorTOFs(Arrays, shot, YAGOffDetector)
    return np.mean(TOFs, axis=2)

def SlowingXAxis(Arrays, UseSetpoint, fTHz, Resonance, angle,
                 CalTCLconv=None, CalRestSP=None, wavelength=552.):
    """x axis of a 4-shot slowing scan, as setpointScanONOFF_4shot_batch_SL.py:
    velocity (m/s) from the WM reading when the WM is on the probe (fTHz) and
    UseSetpoint is False; otherwise velocity from the setpoint if both CalTCLconv
    (MHz/V) and CalRestSP (V) are given; otherwise the setpoint (V).
    Resonance: rest frame probe frequency (THz); angle of the probe to the
    slowing beam (degrees); wavelength in nm. Returns x, "in volts",
    "from setpoint" (velocity converted with CalTCLconv) and a note."""
    ScanParams = Arrays["scan params"]
    WM = Arrays["wm THz"]
    if not UseSetpoint and WM is not None and int(WM[0]) == fTHz:
        x = tools.VelocityfromFshift((WM - Resonance)*1e6, Resonance, angle)
        return {"x": x, "in volts": False, "from setpoint": False, "source": "WM"}
    if UseSetpoint:
        note = "setpoint (WM ignored)"
    elif WM is None:
        note = "setpoint (no WM reading)"
    else:
        note = "setpoint (WM channel at %.7g THz, not %g THz)" % (WM[0], fTHz)
    if CalTCLconv is not None and CalRestSP is not None:
        x, _ = VelocityfromSetpoint(ScanParams, 0, CalRestSP, 0, CalTCLconv, 0, wavelength, angle)
        return {"x": x, "in volts": False, "from setpoint": True,
                "source": note + ", converted to velocity"}
    return {"x": ScanParams, "in volts": True, "from setpoint": False, "source": note}

def SlowingAxisInfo(InVolts):
    """Unit, name, axis label and initial FWHM guess of a slowing x axis"""
    if InVolts:
        return "V", "setpoint", "TCL setpoint (V)", 0.03 # V
    else:
        return "m/s", "velocity", "Velocity (m/s)", 20. # m/s

def FitSlowingOnOff(x, OnMeanCounts, OffMeanCounts, InVolts, FromSetpoint=False,
                    OnErr=None, OffErr=None, Weighted=False, ManualP0=None,
                    CalTCLconv=None, CalTCLconverr=None, angle=45., wavelength=552.):
    """FitSlowing of setpointScanONOFF_4shot_batch_SL.py without the plot: fits
    the slowing On and Off gated TOFs with Gaussians (tools.Gaussian_FWHM),
    normalises both to the amplitude of the Off fit, fits again and gets the
    peak shift (On-Off). Weighted: weight the fits by OnErr/OffErr (falls back
    to unweighted if any error is zero). ManualP0 = {"On": [...], "Off": [...]}
    ([amplitude, centre, FWHM, offset]) is tried if the automatic guess fails.
    CalTCLconv/CalTCLconverr: TCL calibration (MHz/V); with x from setpoints
    (FromSetpoint) its error is added to the shift, and with x in volts the
    shift is converted to m/s. Returns a dict, or None if the fits failed."""
    xunit, xname, xlabel, width0 = SlowingAxisInfo(InVolts)
    x = np.asarray(x, dtype=float)
    OnMeanCounts = np.asarray(OnMeanCounts, dtype=float)
    OffMeanCounts = np.asarray(OffMeanCounts, dtype=float)

    peakOn = x[np.argmax(OnMeanCounts)]
    peakOff = x[np.argmax(OffMeanCounts)]

    Weighted = Weighted and OnErr is not None and OffErr is not None
    if Weighted and (np.any(np.asarray(OnErr) <= 0) or np.any(np.asarray(OffErr) <= 0)):
        print("some errors are zero - fitted unweighted")
        Weighted = False

    def FitAll(p0On, p0Off, p0OnNorm, p0OffNorm):
        fitOn, covOn = curve_fit(tools.Gaussian_FWHM, x, OnMeanCounts, p0=p0On,
                                 sigma=OnErr if Weighted else None, absolute_sigma=Weighted)
        fitOff, covOff = curve_fit(tools.Gaussian_FWHM, x, OffMeanCounts, p0=p0Off,
                                   sigma=OffErr if Weighted else None, absolute_sigma=Weighted)
        # Normalise to amplitude of Off fit & correct shift to 0
        NormOff = (OffMeanCounts - fitOff[3])/fitOff[0]
        NormOn = (OnMeanCounts - fitOn[3])/fitOff[0]
        fitOnNorm, covOnNorm = curve_fit(tools.Gaussian_FWHM, x, NormOn, p0=p0OnNorm(fitOff),
                                         sigma=np.abs(OnErr/fitOff[0]) if Weighted else None,
                                         absolute_sigma=Weighted)
        fitOffNorm, covOffNorm = curve_fit(tools.Gaussian_FWHM, x, NormOff, p0=p0OffNorm(fitOff),
                                           sigma=np.abs(OffErr/fitOff[0]) if Weighted else None,
                                           absolute_sigma=Weighted)
        return (fitOff, NormOn, NormOff, fitOnNorm, np.sqrt(np.diag(covOnNorm)),
                fitOffNorm, np.sqrt(np.diag(covOffNorm)),
                (fitOn, np.sqrt(np.diag(covOn)), np.sqrt(np.diag(covOff))))

    try:
        fitOff, NormOn, NormOff, fitOnNorm, errOnNorm, fitOffNorm, errOffNorm, raw =\
            FitAll([200., peakOn, width0, 100.], [200., peakOff, width0, 100.],
                   lambda fitOff: [0.2, peakOn, width0, 0.],
                   lambda fitOff: [0.2, peakOff, width0, 0.])
    except RuntimeError as e:   # fit did not converge
        print("fit failed - " + str(e))
        if ManualP0 is None:
            return None
        print("retrying with the manual initial guess")
        p0On, p0Off = ManualP0["On"], ManualP0["Off"]
        try:
            fitOff, NormOn, NormOff, fitOnNorm, errOnNorm, fitOffNorm, errOffNorm, raw =\
                FitAll(p0On, p0Off,
                       lambda fitOff: [p0On[0]/fitOff[0], p0On[1], p0On[2], 0.],
                       lambda fitOff: [p0Off[0]/fitOff[0], p0Off[1], p0Off[2], 0.])
        except RuntimeError as e:
            print("fit with the manual initial guess failed too - " + str(e))
            return None

    peakShift = fitOnNorm[1] - fitOffNorm[1]
    # Fit errors of the two peak centres in quadrature
    peakShifterr = np.sqrt(errOnNorm[1]**2 + errOffNorm[1]**2)
    if FromSetpoint and CalTCLconv is not None:
        # The TCL calibration scales the whole shift
        peakShifterr = np.sqrt(peakShifterr**2 + (peakShift * CalTCLconverr / CalTCLconv)**2)

    # A shift only needs the TCL conversion, not the zero-velocity setpoint
    shiftUnit = xunit
    if InVolts and CalTCLconv is not None:
        fac = -1 / np.cos(angle*np.pi/180) * wavelength * 1e-3 # (m/s)/MHz, same as VelocityfromSetpoint
        peakShiftV, peakShiftVerr = peakShift, peakShifterr
        peakShift = peakShiftV * CalTCLconv * fac
        peakShifterr = np.sqrt((peakShiftVerr * CalTCLconv * fac)**2 +
                               (peakShiftV * CalTCLconverr * fac)**2)
        shiftUnit = "m/s"

    Variables = ["amplitude", "mean", "FWHM", "offset"]
    return {"fit ON": {"Variables": Variables, "best fit": fitOnNorm, "error": errOnNorm},
            "fit OFF": {"Variables": Variables, "best fit": fitOffNorm, "error": errOffNorm},
            # the first fits, to the gated TOFs before normalising
            "raw fit ON": {"Variables": Variables, "best fit": raw[0], "error": raw[1]},
            "raw fit OFF": {"Variables": Variables, "best fit": fitOff, "error": raw[2]},
            "peak shift": [peakShift, peakShifterr],
            "x": x, "x unit": xunit, "shift unit": shiftUnit, "weighted": Weighted,
            "norm On": NormOn, "norm Off": NormOff,
            "norm On err": None if OnErr is None else np.abs(OnErr/fitOff[0]),
            "norm Off err": None if OffErr is None else np.abs(OffErr/fitOff[0])}

def AverageSlowingScans(Scans):
    """Point-by-point average of the gated TOFs of several 4-shot scans, each a
    dict with "On", "Off", "x", "setpoint" and "x unit", as the Summary cell of
    setpointScanONOFF_4shot_batch_SL.py: every scan sorted by setpoint (up-down
    scans reverse every other pass), standard errors (ddof=1) only with more
    than one scan. Raises ValueError if the scans can't be averaged."""
    if len(set(s["x unit"] for s in Scans)) > 1:
        raise ValueError("the scans mix velocity and setpoint x axes")
    Sorted = []
    for s in Scans:
        order = np.argsort(s["setpoint"])
        Sorted.append({key: np.asarray(s[key])[order] for key in ["On", "Off", "x", "setpoint"]})
    sp0 = Sorted[0]["setpoint"]
    if any(len(s["setpoint"]) != len(sp0) or not np.allclose(s["setpoint"], sp0) for s in Sorted):
        raise ValueError("the scans were not taken over the same setpoints")
    Result = {"setpoint": sp0, "x unit": Scans[0]["x unit"], "n": len(Scans)}
    for key in ["On", "Off", "x"]:
        Result[key] = np.mean([s[key] for s in Sorted], axis=0)
    for key in ["On", "Off"]:
        if len(Scans) > 1:
            Result[key + " err"] = np.std([s[key] for s in Sorted], axis=0, ddof=1)/np.sqrt(len(Scans))
        else:
            Result[key + " err"] = None
    return Result

def FitShiftVsTime(X, Y, Yerr, FixOrigin=True, Weighted=True):
    """Line fit of peak shift against slowing duration, as the Summary cell of
    setpointScanONOFF_4shot_batch_SL.py. FixOrigin: through 0, only the slope
    is fitted. Weighted by Yerr if all are > 0. Returns {"best fit": [slope,
    intercept], "error", "ok", ...}, or None if there aren't enough points."""
    X, Y, Yerr = np.asarray(X, float), np.asarray(Y, float), np.abs(np.asarray(Yerr, float))
    EnoughPoints = np.any(X != 0) if FixOrigin else len(np.unique(X)) > 1
    if not EnoughPoints:
        return None
    sigma = Yerr if (Weighted and np.all(Yerr > 0)) else None
    if FixOrigin:
        Fit = FitModel(lambda x, a: a*x, X, Y, [-1.], ["slope"], sigma=sigma,
                       absolute_sigma=sigma is not None)
        Fit["best fit"] = np.array([Fit["best fit"][0], 0.])
        Fit["error"] = np.array([Fit["error"][0], 0.])
        Fit["Variables"] = ["slope", "intercept"]
    else:
        Fit = FitModel(tools.Line, X, Y, [-1., 0.], ["slope", "intercept"], sigma=sigma,
                       absolute_sigma=sigma is not None)
    Fit["weighted"] = sigma is not None
    return Fit

def TOFTraces(Arrays, shot, detector=0, BkgStart=None, BkgEnd=None, FourShot=False):
    """Every TOF of the On or Off shots as [shot number, time], in the order
    taken (scan point by scan point). FourShot: the YAG Off detector (1) is
    subtracted from the YAG On one (0) instead of using detector. With
    BkgStart/BkgEnd (ms), each TOF has its mean over that window subtracted."""
    if FourShot:
        TOFs = DetectorTOFs(Arrays, shot, 0) - DetectorTOFs(Arrays, shot, 1)
    else:
        TOFs = DetectorTOFs(Arrays, shot, detector)
    Traces = np.transpose(TOFs, (0, 2, 1)).reshape(-1, TOFs.shape[1])
    if BkgStart is not None:
        BkgIndi, _ = GateMask(Arrays["time " + shot], BkgStart, BkgEnd)
        Traces = Traces - np.mean(Traces[:, BkgIndi], axis=1, keepdims=True)
    return Traces

def ChunkMeans(Traces, ChunkLength):
    """Mean and SEM of consecutive chunks of ChunkLength TOFs ([shot, time]);
    a last, shorter chunk is kept. Returns a list of (first, last+1, mean, sem)."""
    Chunks = []
    for Start in range(0, len(Traces), ChunkLength):
        Part = Traces[Start:Start + ChunkLength]
        Mean, SEM = MeanAndSEM(Part, axis=0, ddof=1)
        Chunks.append((Start, Start + len(Part), Mean, SEM))
    return Chunks

