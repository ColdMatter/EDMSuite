using MOTMaster;
using MOTMaster.SnippetLibrary;

using System;
using System.Collections.Generic;

using DAQ.Pattern;
using DAQ.Analog;

// The CaF imaging light of CaFTweezer.cs's loaded image in the tweezer chamber, imaged on the HamCam, with nothing
// else: no flash lamp, Q-switch, flow or slowing, no transport, the coils held off, the CaF chamber MOT shutters
// closed and the tweezer light off until the exposure ends. Run linked, as CaFTweezer is (the HamCam trigger and tweezer switch are on the Rb PC).
// Times are in 10 us ticks from where the Q-switch would be (TCLBlockStart after the start of the pattern).
public class Patterns : MOTMasterScript
{
    public Patterns()
    {
        Parameters = new Dictionary<string, object>();
        LoadGlobalParameters();
        Parameters["PatternLength"] = 150000;

        Parameters["tImage"] = 100000; // exposure start; MOT2ShutterPreTime can be at most this + TCLBlockStart
        Parameters["ShutterLeadTime"] = 27300; // TweezerChamberMOTShutter open before the exposure, ~as in CaFTweezer
        Parameters["MOT2ShutterPreTime"] = 4000; // TweezerChamberMOT2Shutter told to block this long before the exposure, as in CaFTweezer
        Parameters["tImageExpo"] = 4000;

        Parameters["tLambdaCoolingF1minus"] = 97.28;
        Parameters["tLambdaCoolingF1plus"] = 171.00;
        Parameters["tLambdaImagingGlobalOffset"] = -3.2;
        Parameters["tLambdaImagingRelativeOffset"] = -0.3; // added to F1+ only, MHz
        Parameters["tLambdaImaging1Amp"] = 0.24;
        Parameters["tLambdaImaging2Amp"] = 0.1;
    }

    public override Dictionary<string, List<List<double>>> GetDDSPattern()
    {
        Dictionary<string, List<List<double>>> p = new Dictionary<string, List<List<double>>>();
        int imageStart = (int)Parameters["tImage"];
        int imageEnd = imageStart + (int)Parameters["tImageExpo"];

        AddImagingTones(p, "LightOff", 0, false);
        AddImagingTones(p, "tImage", imageStart, true);
        AddImagingTones(p, "LightOffAfter", imageEnd, false);
        return p;
    }

    // CaFTweezer's tImage tones, or with on false its light-off amplitudes.
    private void AddImagingTones(Dictionary<string, List<List<double>>> p, string name, int time, bool on)
    {
        double f1Minus = (double)Parameters["tLambdaCoolingF1minus"] + (double)Parameters["tLambdaImagingGlobalOffset"];
        double f1Plus = (double)Parameters["tLambdaCoolingF1plus"] + (double)Parameters["tLambdaImagingGlobalOffset"]
            + (double)Parameters["tLambdaImagingRelativeOffset"];
        double amp1 = on ? (double)Parameters["tLambdaImaging1Amp"] : (double)Parameters["LightoffDDS1"];
        double amp4 = on ? (double)Parameters["tLambdaImaging2Amp"] : (double)Parameters["LightoffDDS1"];
        addDDSPattern(p, name, time,
            f1Minus, (double)Parameters["MOTFreqDDS2"], (double)Parameters["MOTFreqDDS3"], f1Plus,
            amp1, (double)Parameters["LightoffDDS2"], (double)Parameters["LightoffDDS3"], amp4);
    }

    public void addDDSPattern(Dictionary<string, List<List<double>>> p, String name, int time, double freq1, double freq2, double freq3, double freq4, double amp1, double amp2, double amp3, double amp4)
    {
        var patternEvent = new List<List<double>>
        {
            new List<double> { time / 100.0 },
            new List<double> { freq1, freq2, freq3, freq4 },
            new List<double> { amp1, amp2, amp3, amp4 },
            new List<double> { 0.0, 0.0, 0.0, 0.0 },
            new List<double> { 0.0, 0.0, 0.0, 0.0 }
        };
        p.Add(name, patternEvent);
    }

    public override PatternBuilder32 GetDigitalPattern()
    {
        PatternBuilder32 p = new PatternBuilder32();
        int patternStartBeforeQ = (int)Parameters["TCLBlockStart"];
        int imageStart = (int)Parameters["tImage"];
        int expo = (int)Parameters["tImageExpo"];
        int imageEnd = imageStart + expo;

        p.Pulse(0, 0, 100, "tScopeTest"); // Needed to sync digital boards
        // As LoadMoleculeMOTNoSlowingEdge, which this script does not use: start the slave card (Dev1, with
        // TweezerChamberMOTShutter) and the analog card.
        p.Pulse(0, 0, 10, "slavePatternCardTrigger");
        p.Pulse(patternStartBeforeQ, 0, 10, "aoPatternTrigger");
        p.Pulse(patternStartBeforeQ, 0, (int)Parameters["QSwitchPulseDuration"], "DDS_Analog_Trg"); // starts the DDS and analog cards

        p.Pulse(patternStartBeforeQ, imageStart, expo, "tHamCamTrig");

        p.AddEdge("TweezerChamberMOTShutter", patternStartBeforeQ + imageStart - (int)Parameters["ShutterLeadTime"], true); // OPEN
        p.AddEdge("TweezerChamberMOTShutter", patternStartBeforeQ + imageEnd, false);

        p.AddEdge("TweezerChamberMOT2Shutter", patternStartBeforeQ + imageStart - (int)Parameters["MOT2ShutterPreTime"], true); // BLOCKED
        p.AddEdge("TweezerChamberMOT2Shutter", patternStartBeforeQ + imageEnd, false);

        // CaF chamber MOT shutters CLOSED (high), as CaFTweezer holds them during transport, so only the
        // tweezer chamber is lit; reopened after the exposure, as they are between shots.
        foreach (string shutter in new[] { "MOT1Shutter", "MOT2Shutter", "MOT3Shutter" })
        {
            p.AddEdge(shutter, patternStartBeforeQ, true);
            p.AddEdge(shutter, patternStartBeforeQ + imageEnd, false);
        }

        p.AddEdge("tTweezerSwitch", patternStartBeforeQ, true); // tweezer light OFF
        p.AddEdge("tTweezerSwitch", patternStartBeforeQ + imageEnd, false); // back ON for whatever runs next

        return p;
    }

    public override AnalogPatternBuilder GetAnalogPattern()
    {
        AnalogPatternBuilder p = new AnalogPatternBuilder((int)Parameters["PatternLength"]);

        p.AddChannel("MOTCoilsCurrent");
        p.AddChannel("transferCoils");
        p.AddChannel("tMOTcc");
        p.AddChannel("tMOTccSwitch");

        p.AddAnalogValue("MOTCoilsCurrent", 0, (double)Parameters["MOTCoilsOffValue"]);
        p.AddAnalogValue("transferCoils", 0, -0.1);
        p.AddAnalogValue("tMOTcc", 0, 0.0);
        p.AddAnalogValue("tMOTccSwitch", 0, (double)Parameters["tMOTccSwitch"]); // RSD off

        return p;
    }
}
