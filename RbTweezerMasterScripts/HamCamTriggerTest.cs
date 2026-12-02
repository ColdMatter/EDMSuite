using MOTMaster;
using System;
using System.Collections.Generic;

using DAQ.Pattern;
using DAQ.Analog;

// HamCam trigger test: Triggers pulses on tHamCamTrig and nothing else. Each pulse is
// ExposureTicks wide (the exposure, with the HamCam in level-trigger mode) and the next
// starts GapTicks after it ends, as MERGE.CaFTweezerHamCamBackground spaces its two.
// pytweezer's tools/hamcam_frame_drops.py runs it to look for dropped frames.
public class Patterns : MOTMasterScript
{
    public Patterns()
    {
        Parameters = new Dictionary<string, object>();
        Parameters["StartTicks"] = 1000;
        Parameters["Triggers"] = 2;
        Parameters["ExposureTicks"] = 4000;
        Parameters["GapTicks"] = 10000;
        Parameters["PatternLength"] = 30000; // StartTicks + Triggers * (ExposureTicks + GapTicks) + margin
    }

    public override PatternBuilder32 GetDigitalPattern()
    {
        PatternBuilder32 p = new PatternBuilder32();
        int exposure = (int)Parameters["ExposureTicks"];
        int period = exposure + (int)Parameters["GapTicks"];
        for (int i = 0; i < (int)Parameters["Triggers"]; i++)
        {
            p.Pulse(0, (int)Parameters["StartTicks"] + i * period, exposure, "tHamCamTrig");
        }
        return p;
    }

    // MOTMaster fails to release an analog task it never configured, so the pattern needs
    // one analog channel: this one is used only by the 2025 microwave scripts, which set it.
    public override AnalogPatternBuilder GetAnalogPattern()
    {
        AnalogPatternBuilder p = new AnalogPatternBuilder((int)Parameters["PatternLength"]);
        p.AddChannel("tMicrowaveModVCF");
        p.AddAnalogValue("tMicrowaveModVCF", 0, 0.0);
        return p;
    }
}
