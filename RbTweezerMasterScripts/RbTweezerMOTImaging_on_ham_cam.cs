using DAQ.Analog;
using DAQ.Pattern;
using MOTMaster;
using System;
using System.Collections.Generic;


public class Patterns : MOTMasterScript
/*
 * MOT imaging on the Hamamatsu camera - one image per shot.
 * Load the MOT, then trigger the Ham cam straight after loading. The camera exposes for as long as
 * its trigger is high, so the exposure time is HamCamExposure_ms. The MOT (light + coils at their
 * loading values) is held for the whole exposure, then the coils switch off.
 * Times in samples (1 sample = 10 us) unless the name ends in _ms.
 * */
{
    public Patterns()
    {
        Parameters = new Dictionary<string, object>();

        // General
        Parameters["PatternLength"] = 80000;

        // Ham cam exposure (= trigger duration)
        Parameters["HamCamExposure_ms"] = 400.0;

        // Offset Lock
        Parameters["tRbOffsetVoltageRep"] = 1.675; // 1.8 V
        Parameters["tRbOffsetVoltageCool"] = 3.3; //3.2 V

        // MOT coils
        Parameters["tMOTccValue"] = 0.48; //0.48
        Parameters["tMOTccSwitch"] = 5.5;

        // Shim Coils
        Parameters["tMOTShimXccValue"] = 1.07; // 8.8; //8.8; //  0.0
        Parameters["tMOTShimYccValue"] = 0.0; // 3.8;//3.8; // -2.0
        Parameters["tMOTShimZccValue"] = -0.47; // 0.3; //0.3; // -0.85

        // MOT Cooling and Repump - Loading (held during the exposure)
        Parameters["tMOTLoadCoolVCO"] = 4.0; //Cool at 2.4 - 2.6
        Parameters["tMOTLoadRepVCO"] = 1.84;
        Parameters["tMOTLoadCoolVVA"] = 1.00; // between 0 and 1 V
        Parameters["tMOTLoadRepVVA"] = 1.00;

        // Tweezer Control (tweezer light is off during the shot)
        Parameters["tTweezerSetVCO"] = 9.0; // 10 -> 110 MHz
        Parameters["tTweezerSetVVA0"] = 0.0;
        Parameters["tTweezerModulationVCF"] = 10.0;

        // Timing
        Parameters["tMOTLoadingStart"] = 10;
        Parameters["tMOTLoadingDuration"] = 30000;
    }

    // Digital Pattern
    public override PatternBuilder32 GetDigitalPattern()
    {
        int MOTLoadingStart = (int)Parameters["tMOTLoadingStart"];
        int ImgStart = MOTLoadingStart + (int)Parameters["tMOTLoadingDuration"];
        int ImgEnd = ImgStart + HamCamExposureSamples();

        PatternBuilder32 p = new PatternBuilder32();

        // Analog Board trigger
        p.Pulse(0, 0, 10, "aoTrigger");
        p.AddEdge("tVerticalShutter", MOTLoadingStart, true);

        // D1 Light
        p.AddEdge("tD1AOMSwitch", MOTLoadingStart, true); // Turn off D1 light for sequence
        p.AddEdge("tD1AOMSwitch", ImgEnd, false); // Turn on D1 light

        // Rb87 D2 Cooling and Repump Light - on for loading and imaging
        p.AddEdge("tCoolSwitch", MOTLoadingStart, true);
        p.AddEdge("tRepSwitch", MOTLoadingStart, true);

        // Tweezer
        p.AddEdge("tTweezerModSwitch", MOTLoadingStart, true); // Turn OFF tweezer modulation
        p.AddEdge("tTweezerSwitch", MOTLoadingStart, true); // Turn OFF tweezer light
        p.AddEdge("tTweezerSwitch", ImgEnd, false); // Turn ON tweezer light again after the image

        // MOT image on the Ham cam - exposure = trigger duration
        p.Pulse(ImgStart, 0, ImgEnd - ImgStart, "tHamCamTrig");

        return p;
    }

    // Analog Pattern

    public override AnalogPatternBuilder GetAnalogPattern()
    {
        int MOTLoadingStart = (int)Parameters["tMOTLoadingStart"];
        int ImgStart = MOTLoadingStart + (int)Parameters["tMOTLoadingDuration"];
        int ImgEnd = ImgStart + HamCamExposureSamples();

        AnalogPatternBuilder p = new AnalogPatternBuilder((int)Parameters["PatternLength"]);

        p.AddChannel("tMOTcc");
        p.AddChannel("tShimXcc");
        p.AddChannel("tShimYcc");
        p.AddChannel("tShimZcc");
        p.AddChannel("tRbCoolVCO");
        p.AddChannel("tRbRepVCO");
        p.AddChannel("tRbD1VCO");           // held at 0 V, as in RbTweezerBasic2026_2
        p.AddChannel("tRbD1VVA");           // held at 0 V, as in RbTweezerBasic2026_2
        p.AddChannel("tMOTccSwitch");
        p.AddChannel("tD1SidebandControl"); // held at 0 V, as in RbTweezerBasic2026_2
        p.AddChannel("tRbD2CoolVVA");
        p.AddChannel("tRbD2RepVVA");
        p.AddChannel("tRbD2RepOffset");
        p.AddChannel("tRbD2CoolOffset");
        p.AddChannel("tTweezerVCO");
        p.AddChannel("tTweezerVCA");
        p.AddChannel("tTweezerModVCF");

        // General
        p.AddAnalogValue("tRbD2RepOffset", MOTLoadingStart, (double)Parameters["tRbOffsetVoltageRep"]); // Offset Lock
        p.AddAnalogValue("tRbD2CoolOffset", MOTLoadingStart, (double)Parameters["tRbOffsetVoltageCool"]); // Offset Lock

        //// MOT COILS - on for loading and imaging ////
        p.AddAnalogValue("tMOTccSwitch", MOTLoadingStart, 0.0); // MOT coils switch-on (RSD)
        p.AddAnalogValue("tMOTccSwitch", ImgEnd, (double)Parameters["tMOTccSwitch"]); // MOT coils switch-off (RSD)
        p.AddAnalogValue("tMOTcc", MOTLoadingStart, (double)Parameters["tMOTccValue"]); // MOT Mag field
        p.AddAnalogValue("tMOTcc", ImgEnd, 0.0);

        //// SHIM COILS ////
        p.AddAnalogValue("tShimXcc", MOTLoadingStart, (double)Parameters["tMOTShimXccValue"]);
        p.AddAnalogValue("tShimYcc", MOTLoadingStart, (double)Parameters["tMOTShimYccValue"]);
        p.AddAnalogValue("tShimZcc", MOTLoadingStart, (double)Parameters["tMOTShimZccValue"]);

        //// D2 LIGHT - loading values, held during the exposure ////
        p.AddAnalogValue("tRbCoolVCO", MOTLoadingStart, (double)Parameters["tMOTLoadCoolVCO"]);
        p.AddAnalogValue("tRbRepVCO", MOTLoadingStart, (double)Parameters["tMOTLoadRepVCO"]);
        p.AddAnalogValue("tRbD2CoolVVA", MOTLoadingStart, (double)Parameters["tMOTLoadCoolVVA"]);
        p.AddAnalogValue("tRbD2RepVVA", MOTLoadingStart, (double)Parameters["tMOTLoadRepVVA"]);

        //// TWEEZER CONTROL ////
        p.AddAnalogValue("tTweezerModVCF", MOTLoadingStart, (double)Parameters["tTweezerModulationVCF"]);
        p.AddAnalogValue("tTweezerVCO", MOTLoadingStart, (double)Parameters["tTweezerSetVCO"]);
        p.AddAnalogValue("tTweezerVCA", MOTLoadingStart, (double)Parameters["tTweezerSetVVA0"]);

        return p;
    }

    // HamCamExposure_ms converted to samples (1 sample = 10 us)
    private int HamCamExposureSamples()
    {
        double exposureMs = Convert.ToDouble(Parameters["HamCamExposure_ms"]);
        int samples = (int)Math.Round(exposureMs * 100);
        if (samples < 1)
            throw new ArgumentException("HamCamExposure_ms must be at least 0.01 ms, got " + exposureMs);

        int imgEnd = (int)Parameters["tMOTLoadingStart"] + (int)Parameters["tMOTLoadingDuration"] + samples;
        int end = (int)Parameters["PatternLength"] - 100;
        if (imgEnd >= end)
            throw new ArgumentException("HamCamExposure_ms = " + exposureMs + ": the image ends at " + imgEnd
                + " but the sequence ends at " + end + " (PatternLength - 100). Increase PatternLength.");
        return samples;
    }

}
