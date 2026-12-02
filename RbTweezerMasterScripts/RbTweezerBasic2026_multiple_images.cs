// Minimum PatternLength vs Number_of_images (current timings: tTweezerExposure = 5000, tDelay2 = 800, image 1 starts at 41012; 1 sample = 10 us)
// PatternLength >= 40313 + 5800*N
//   N =  1  ->  PatternLength >=  46113  (461 ms)
//   N =  2  ->  PatternLength >=  51913  (519 ms)
//   N =  5  ->  PatternLength >=  69313  (693 ms)
//   N = 10  ->  PatternLength >=  98313  (983 ms)
//   N = 15  ->  PatternLength >= 127313  (1.27 s)
//   N = 20  ->  PatternLength >= 156313  (1.56 s)

using DAQ.Analog;
using DAQ.Pattern;
using MOTMaster;
using System.Collections.Generic;


public class Patterns : MOTMasterScript
/*
 * This is a test script
 * */
{
    public Patterns()
    {
        Parameters = new Dictionary<string, object>();

        // General
        Parameters["PatternLength"] = 100000;
        Parameters["TCLBlockStart"] = 0;
        Parameters["tScanCount"] = 0;
        Parameters["BackgroundDrop"] = 0;
        Parameters["TweezerModulation"] = 0;
        Parameters["Number_of_images"] = 10; // all images share tTweezerExposure and the tImg... settings

        // Offset Lock
        Parameters["tRbOffsetVoltageRep"] = 1.675; // 1.8 V
        Parameters["tRbOffsetVoltageCool"] = 3.3; //3.2 V

        // MOT coils
        Parameters["tMOTccValue"] = 0.48; //0.48
        Parameters["tcMOTccValue"] = 0.0;
        Parameters["tMOTccSwitch"] = 5.5;

        // Shim Coils Default
        Parameters["tMOTShimXccValue"] = 1.07; // 8.8; //8.8; //  0.0
        Parameters["tMOTShimYccValue"] = 0.0; // 3.8;//3.8; // -2.0
        Parameters["tMOTShimZccValue"] = -0.47; // 0.3; //0.3; // -0.85

        // Shim Coils Molasses
        Parameters["tMolassesShimXccValue"] = 10.0000; // 8.8 // 10.0
        Parameters["tMolassesShimYccValue"] = 2.80; // 3.8 // 3.29
        Parameters["tMolassesShimZccValue"] = 0.408; // 0.3 // 0.52

        // tRb AOMs 
        // MOT Cooling and Repump - Loading
        Parameters["tMOTLoadCoolVCO"] = 4.0; //Cool at 2.4 - 2.6
        Parameters["tMOTLoadRepVCO"] = 1.84;
        Parameters["tMOTLoadCoolVVA"] = 1.00; // between 0 and 1 V
        Parameters["tMOTLoadRepVVA"] = 1.00;

        // MOT Cooling and Repump - Compression
        Parameters["tcMOTLoadCoolVCO"] = 4.0; //Cool at 2.4 - 2.6
        Parameters["tcMOTLoadRepVCO"] = 3.0;
        Parameters["tcMOTLoadCoolVVA"] = 1.00; // between 0 and 1 V
        Parameters["tcMOTLoadRepVVA"] = 1.00;

        // Molasses Cooling and Repump VCO & VVA
        Parameters["tMolCoolVCO1"] = 1.10;
        Parameters["tMolRepVCO1"] = 3.00;
        Parameters["tMolCoolVVA1"] = 1.0;
        Parameters["tMolRepVVA1"] = 0.8;

        Parameters["tMolCoolVCO2"] = 2.73;
        Parameters["tMolRepVCO2"] = 3.00;
        Parameters["tMolCoolVVA2"] = 0.69;
        Parameters["tMolRepVVA2"] = 1.0;

        // Imaging Cooling and Repump VCO & VVA
        Parameters["tImgCoolVCO"] = 3.0; // 3.6 - 4.0, resonance is 4.0
        Parameters["tImgRepVCO"] = 3.00; // 3.0
        Parameters["tImgCoolVVA"] = 1.5;
        Parameters["tImgRepVVA"] = 1.0;

        // Tweezer Control
        Parameters["tTweezerSetVCO"] = 9.0; // 10 -> 110 MHz
        Parameters["tTweezerLoadVCO"] = 9.0; // 
        Parameters["tTweezerImgVCO"] = 9.0; // 1 -> 100% power
        Parameters["tTweezerSetVVA0"] = 0.0;
        Parameters["tTweezerSetVVA1"] = 0.0;
        Parameters["tTweezerModulationVCF"] = 10.0;

        // Timing
        Parameters["tMOTLoadingStart"] = 10;
        Parameters["tMOTLoadingDuration"] = 30000;
        Parameters["tMOTCompressionDuration"] = 1;
        Parameters["tMolassesDuration"] = 10000;
        Parameters["tDelay1"] = 1000;
        Parameters["tDelay2"] = 800;
        Parameters["tMOTExposure"] = 1;
        Parameters["tTweezerExposure"] = 5000;

        Parameters["tTweezerModulationDuration"] = 2000;
        Parameters["tDropDuration"] = 800;
    }

    // Digital Pattern
    public override PatternBuilder32 GetDigitalPattern()
    {
        int MOTLoadingStart = (int)Parameters["tMOTLoadingStart"];
        int MOTCompressionStart = MOTLoadingStart + (int)Parameters["tMOTLoadingDuration"];
        int MolassesStart = MOTCompressionStart + (int)Parameters["tMOTCompressionDuration"] + 1;
        int Delay1Start = MolassesStart + (int)Parameters["tMolassesDuration"];
        int Img1Start = Delay1Start + (int)Parameters["tDelay1"];
        int Delay2Start = Img1Start + (int)Parameters["tTweezerExposure"];
        int End = (int)Parameters["PatternLength"] - 100;
        int[] ImgStarts = GetImageStarts(Img1Start, End);

        PatternBuilder32 p = new PatternBuilder32();

        // Analog Board trigger
        p.Pulse(0, 0, 10, "aoTrigger");
        p.AddEdge("tVerticalShutter", MOTLoadingStart, true);

        // D1 Light
        p.AddEdge("tD1AOMSwitch", MOTLoadingStart, true); // Turn off D1 light for sequence

        // Rb87 D2 Cooling and Repump Light - Loading Stage
        p.AddEdge("tCoolSwitch", MOTLoadingStart, true);
        p.AddEdge("tRepSwitch", MOTLoadingStart, true);

        p.AddEdge("tCoolSwitch", Delay1Start, false);
        p.AddEdge("tRepSwitch", Delay1Start - 100, false);

        // Tweezer
        p.AddEdge("tTweezerModSwitch", MOTLoadingStart, true); // Turn OFF tweezer modulation 

        if ((int)Parameters["TweezerModulation"] == 1)
        {
            p.AddEdge("tTweezerModSwitch", Delay2Start, false); // Turn ON tweezer modulation
            p.AddEdge("tTweezerModSwitch", Delay2Start + (int)Parameters["tTweezerModulationDuration"], true); // Turn OFF tweezer modulation
        }

        p.AddEdge("tTweezerSwitch", MOTLoadingStart, true); // Turn OFF tweezer light 
        p.AddEdge("tTweezerSwitch", MOTCompressionStart, false); // Turn ON tweezer light for loading

        if ((int)Parameters["BackgroundDrop"] == 1) 
        {
            p.AddEdge("tTweezerSwitch", Delay2Start, true); // Turn OFF tweezer switch after imaging to drop atoms
            p.AddEdge("tTweezerSwitch", Delay2Start + (int)Parameters["tDropDuration"], false); // Turn ON tweezer switch after background delay to img background
        }

        // Imaging
        for (int i = 0; i < ImgStarts.Length; i++)
        {
            p.Pulse(ImgStarts[i], 0, (int)Parameters["tTweezerExposure"], "tCoolSwitch");
            p.Pulse(ImgStarts[i], 0, (int)Parameters["tTweezerExposure"], "tRepSwitch");
            p.Pulse(ImgStarts[i], 0, (int)Parameters["tTweezerExposure"], "tHamCamTrig");  // Tweezer imaging trigger - one per image
        }
        p.Pulse(Img1Start, 0, (int)Parameters["tMOTExposure"], "tMOTCamTrig");              // MOT imaging trigger - first image only

        // END
        p.AddEdge("tCoolSwitch", End, true);
        p.AddEdge("tRepSwitch", End, true);
        p.AddEdge("tD1AOMSwitch", End, false); // Turn on D1 light

        return p;
    }

    // Analog Pattern

    public override AnalogPatternBuilder GetAnalogPattern()
    {
        int MOTLoadingStart = (int)Parameters["tMOTLoadingStart"];
        int MOTCompressionStart = MOTLoadingStart + (int)Parameters["tMOTLoadingDuration"];
        int MolassesStart = MOTCompressionStart + (int)Parameters["tMOTCompressionDuration"] + 1;
        int Delay1Start = MolassesStart + (int)Parameters["tMolassesDuration"];
        int Img1Start = Delay1Start + (int)Parameters["tDelay1"];
        int Delay2Start = Img1Start + (int)Parameters["tTweezerExposure"];
        int End = (int)Parameters["PatternLength"] - 100;
        int[] ImgStarts = GetImageStarts(Img1Start, End);
        int LastImgStart = ImgStarts[ImgStarts.Length - 1];

        AnalogPatternBuilder p = new AnalogPatternBuilder((int)Parameters["PatternLength"]);

        p.AddChannel("tMOTcc");
        p.AddChannel("tShimXcc");
        p.AddChannel("tShimYcc");
        p.AddChannel("tShimZcc");
        p.AddChannel("tRbCoolVCO");
        p.AddChannel("tRbRepVCO");
        p.AddChannel("tRbD1VCO");
        p.AddChannel("tRbD1VVA");
        p.AddChannel("tMOTccSwitch");
        p.AddChannel("tD1SidebandControl");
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

        //// MOT COIL CURRENT CONTROL ////
        // MOT Coils - Switch
        p.AddAnalogValue("tMOTccSwitch", MOTLoadingStart, 0.0); // MOT coils switch-on (RSD)
        p.AddAnalogValue("tMOTccSwitch", MolassesStart, (double)Parameters["tMOTccSwitch"]); // MOT coils switch-off (RSD)

        // MOT Coils - Current Control
        p.AddAnalogValue("tMOTcc", MOTLoadingStart, (double)Parameters["tMOTccValue"]); // MOT Mag field 
        p.AddLinearRamp("tMOTcc", MOTCompressionStart, (int)Parameters["tMOTCompressionDuration"], (double)Parameters["tcMOTccValue"]); // Ramp up magnetic field
        p.AddAnalogValue("tMOTcc", MOTCompressionStart + (int)Parameters["tMOTCompressionDuration"], 0.0);

        //// SHIM COIL CURRENT CONTROL ////
        // Shim Coils - MOT
        p.AddAnalogValue("tShimXcc", MOTLoadingStart, (double)Parameters["tMOTShimXccValue"]); // Default shim coils X
        p.AddAnalogValue("tShimYcc", MOTLoadingStart, (double)Parameters["tMOTShimYccValue"]); // Default shim coils Y
        p.AddAnalogValue("tShimZcc", MOTLoadingStart, (double)Parameters["tMOTShimZccValue"]); // Default shim coils Z

        // Shim Coils - Molasses
        p.AddAnalogValue("tShimXcc", MolassesStart, (double)Parameters["tMolassesShimXccValue"]); // Molasses shim coils X
        p.AddAnalogValue("tShimYcc", MolassesStart, (double)Parameters["tMolassesShimYccValue"]); // Molasses shim coils Y
        p.AddAnalogValue("tShimZcc", MolassesStart, (double)Parameters["tMolassesShimZccValue"]); // Molasses shim coils Z

        p.AddAnalogValue("tShimXcc", End, (double)Parameters["tMOTShimXccValue"]); // End shim coils X
        p.AddAnalogValue("tShimYcc", End, (double)Parameters["tMOTShimYccValue"]); // End shim coils Y
        p.AddAnalogValue("tShimZcc", End, (double)Parameters["tMOTShimZccValue"]); // End shim coils Z

        //// D2 LIGHT CONTROL ////
        // MOT Loading
        p.AddAnalogValue("tRbCoolVCO", MOTLoadingStart, (double)Parameters["tMOTLoadCoolVCO"]);
        p.AddAnalogValue("tRbRepVCO", MOTLoadingStart, (double)Parameters["tMOTLoadRepVCO"]);
        p.AddAnalogValue("tRbD2CoolVVA", MOTLoadingStart, (double)Parameters["tMOTLoadCoolVVA"]);
        p.AddAnalogValue("tRbD2RepVVA", MOTLoadingStart, (double)Parameters["tMOTLoadRepVVA"]);

        // MOT Compression
        p.AddLinearRamp("tRbCoolVCO", MOTCompressionStart, (int)Parameters["tMOTCompressionDuration"], (double)Parameters["tcMOTLoadCoolVCO"]);
        p.AddLinearRamp("tRbRepVCO", MOTCompressionStart, (int)Parameters["tMOTCompressionDuration"], (double)Parameters["tcMOTLoadRepVCO"]);
        p.AddLinearRamp("tRbD2CoolVVA", MOTCompressionStart, (int)Parameters["tMOTCompressionDuration"], (double)Parameters["tcMOTLoadCoolVVA"]);
        p.AddLinearRamp("tRbD2RepVVA", MOTCompressionStart, (int)Parameters["tMOTCompressionDuration"], (double)Parameters["tcMOTLoadRepVVA"]);

        // Molasses
        p.AddAnalogValue("tRbCoolVCO", MolassesStart -1, (double)Parameters["tMolCoolVCO1"]);
        p.AddAnalogValue("tRbRepVCO", MolassesStart - 1, (double)Parameters["tMolRepVCO1"]);
        p.AddAnalogValue("tRbD2CoolVVA", MolassesStart - 1, (double)Parameters["tMolCoolVVA1"]);
        p.AddAnalogValue("tRbD2RepVVA", MolassesStart - 1, (double)Parameters["tMolRepVVA1"]);

        p.AddLinearRamp("tRbCoolVCO", MolassesStart, (int)Parameters["tMolassesDuration"], (double)Parameters["tMolCoolVCO2"]);
        p.AddLinearRamp("tRbRepVCO", MolassesStart, (int)Parameters["tMolassesDuration"], (double)Parameters["tMolRepVCO2"]);
        p.AddLinearRamp("tRbD2CoolVVA", MolassesStart, (int)Parameters["tMolassesDuration"], (double)Parameters["tMolCoolVVA2"]);
        p.AddLinearRamp("tRbD2RepVVA", MolassesStart, (int)Parameters["tMolassesDuration"], (double)Parameters["tMolRepVVA2"]);

        //// IMAGING ////
        // Same settings for every image
        for (int i = 0; i < ImgStarts.Length; i++)
        {
            p.AddAnalogValue("tRbCoolVCO", ImgStarts[i], (double)Parameters["tImgCoolVCO"]);
            p.AddAnalogValue("tRbRepVCO", ImgStarts[i], (double)Parameters["tImgRepVCO"]);
            p.AddAnalogValue("tRbD2CoolVVA", ImgStarts[i], (double)Parameters["tImgCoolVVA"]);
            p.AddAnalogValue("tRbD2RepVVA", ImgStarts[i], (double)Parameters["tImgRepVVA"]);
        }

        //// TWEEZER CONROL ////
        // Tweezer Modulation
        p.AddAnalogValue("tTweezerModVCF", MOTLoadingStart, (double)Parameters["tTweezerModulationVCF"]);

        // Tweezer VCO and VVA
        p.AddAnalogValue("tTweezerVCO", MOTLoadingStart, (double)Parameters["tTweezerSetVCO"]);
        p.AddAnalogValue("tTweezerVCO", MOTCompressionStart, (double)Parameters["tTweezerLoadVCO"]);
        p.AddAnalogValue("tTweezerVCO", Img1Start, (double)Parameters["tTweezerImgVCO"]); // Shift tweezer power to imaging power for consistent AC Stark shift
        p.AddAnalogValue("tTweezerVCA", MOTLoadingStart, (double)Parameters["tTweezerSetVVA0"]);
        p.AddLinearRamp("tTweezerVCA", LastImgStart - 2500, 2500, (double)Parameters["tTweezerSetVVA1"]); // ramp ends as the final image starts
        p.AddAnalogValue("tTweezerVCA", End, (double)Parameters["tTweezerSetVVA0"]);

        //// D2 Light End ////
        p.AddAnalogValue("tRbCoolVCO", End, (double)Parameters["tMOTLoadCoolVCO"]);
        p.AddAnalogValue("tRbRepVCO", End, (double)Parameters["tMOTLoadRepVCO"]);
        p.AddAnalogValue("tRbD2CoolVVA", End, (double)Parameters["tMOTLoadCoolVVA"]);
        p.AddAnalogValue("tRbD2RepVVA", End, (double)Parameters["tMOTLoadRepVVA"]);

        return p;
    }

    // Image start times: each image starts tDelay2 after the previous one ends
    private int[] GetImageStarts(int img1Start, int end)
    {
        int n = (int)Parameters["Number_of_images"];
        if (n < 1)
            throw new System.ArgumentException("Number_of_images must be at least 1, got " + n);

        int[] starts = new int[n];
        starts[0] = img1Start;
        for (int i = 1; i < n; i++)
            starts[i] = starts[i - 1] + (int)Parameters["tTweezerExposure"] + (int)Parameters["tDelay2"];

        int lastImgEnd = starts[n - 1] + (int)Parameters["tTweezerExposure"];
        if (lastImgEnd >= end) // must end before the End edges, or tCoolSwitch/tRepSwitch get two edges at the same time
            throw new System.ArgumentException("Number_of_images = " + n + ": the last image ends at " + lastImgEnd
                + " but the sequence ends at " + end + " (PatternLength - 100). Increase PatternLength.");
        return starts;
    }

    /*
    public override AnalogStaticBuilder GetAnalogStatic()
    {
        AnalogStaticBuilder p = new AnalogStaticBuilder((int)Parameters["PatternLength"]);

        return p;
    }*/

}
