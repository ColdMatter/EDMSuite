using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Data;
using System.Drawing;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using System.Windows.Forms.DataVisualization.Charting;

namespace WavemeterLock
{
    public partial class LockControlPanel : UserControl
    {

        public string name;
        public string analogChannel;
        private int channelNumber = 0;
        public Controller controller;
        public double scale = 8;
        public double maxpoints = 20000;
        public bool lockBlocked = false;

        public LockControlPanel(string name, string AnalogChannel, int wavemeterChannel, Controller controller)
        {
            this.name = name;
            this.controller = controller;
            analogChannel = AnalogChannel;
            channelNumber = wavemeterChannel;
            InitializeComponent();
            controller.panelList.Add(name, this);
            lockChannelNum.Text = Convert.ToString(channelNumber);
            PGain.Text = controller.lasers[name].PGain.ToString();
            IGain.Text = controller.lasers[name].IGain.ToString();

        }


        private void LockControlPanel_Load(object sender, EventArgs e)
        {
            UpdateRenderedObject<Chart>(errorScatterGraph, (Chart obj) => { obj.ChartAreas[0].AxisX.Minimum = 0; });
            UpdateRenderedObject<Chart>(errorScatterGraph, (Chart obj) => { obj.ChartAreas[0].AxisX.Maximum = scale; });
            UpdateRenderedObject<Chart>(errorScatterGraph, (Chart obj) => { obj.ChartAreas[0].AxisX.LabelStyle.Format = "0"; });
            UpdateRenderedObject<Chart>(errorScatterGraph, (Chart obj) => { obj.Series[0].Color = controller.selectColor(controller.colorParameter); });
            controller.colorParameter++;
            SetPoint.Text = Convert.ToString(controller.lasers[name].setFrequency);
            labelOutOfRange.Visible = false;
        }

        public void updateParameters()
        {
            SetPoint.Text = Convert.ToString(controller.lasers[name].setFrequency);
            IGain.Text = Convert.ToString(controller.lasers[name].IGain);
            PGain.Text = Convert.ToString(controller.lasers[name].PGain);
            offset.Text = Convert.ToString(controller.lasers[name].offsetVoltage);
        }

        public void updatePanel()
        {
            displayWL.Text = controller.displayWL(channelNumber);
            displayFreq.Text = controller.displayFreq(channelNumber);
            lockMsg.Text = controller.getLaserState(name);
            frequencyError.Text = Convert.ToString(Math.Round(1000000 * controller.gerFrequencyError(name),6));
            VOut.Text = Convert.ToString(Math.Round(controller.getOutputvoltage(name),6));
            if (controller.lasers[name].lState == Laser.LaserState.LOCKED)
            {
                SetPoint.Text = Convert.ToString(controller.lasers[name].setFrequency);
                RMSValue.Text = controller.lasers[name].RMSNoise.ToString("#.###");
            }

            else
                RMSValue.Text = "N/A";

            if (controller.lasers[name].isOutOfRange)
            {
                labelOutOfRange.Visible = true;
            }
            else labelOutOfRange.Visible = false;

            if (!controller.returnLaserState(name))//Not locked
            {
                lockButton.Text = "Lock";
                toggleLED(lockLED, false);
                SetPoint.Enabled = true;
                setAsReading.Enabled = true;
                offsetSet.Enabled = true;
            }
            else //Locked
            {
                lockButton.Text = "Unlock";
                toggleLED(lockLED, true);
                SetPoint.Enabled = false;
                setAsReading.Enabled = false;
                offsetSet.Enabled = false;
            }
           

        }

        public void updateLockBlockStatus(bool status)
        {
            lockBlocked = status;
            toggleLED(LEDBlockIndicator, status);
        }

        public void SetTextField(Control box, string text)
        {
            box.Invoke(new SetTextDelegate(SetTextHelper), new object[] { box, text });
        }

        private delegate void SetTextDelegate(Control box, string text);

        private void SetTextHelper(Control box, string text)
        {
            box.Text = text;
        }

        private void toggleLED(Panel led, bool state)
        {
            if (state)
            {
                led.BackColor = Color.Green;
            }
            else
            {
                led.BackColor = Color.Red;
            }
        }

        #region Events

        private void lockButton_Click(object sender, EventArgs e)
        {
            controller.lasers[name].setFrequency = Convert.ToDouble(SetPoint.Text);
            controller.setFrequency(name, controller.lasers[name].setFrequency);

            if (!controller.returnLaserState(name))
            {
                if (SetPoint != null && !string.IsNullOrWhiteSpace(SetPoint.Text))
                {
                    controller.lasers[name].setFrequency = Convert.ToDouble(SetPoint.Text);
                    controller.EngageLock(name);
                    if (controller.lasers[name].lState == Laser.LaserState.LOCKED)
                    {
                        lockMsg.Text = "Lock On";
                        toggleLED(lockLED, true);
                        controller.indicateRemoteConnection(channelNumber, true);
                    }
                    else
                    {
                        // Another program (e.g. TCL) is locking this laser
                        lockMsg.Text = "In use elsewhere";
                        MessageBox.Show(name + " is currently being controlled by " + controller.lasers[name].ClaimedBy + ". Unlock it there first.",
                            "Laser in use", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    }
                }
                else
                {
                    lockMsg.Text = "Null Input!";
                }
            }

            else
            {
                lockMsg.Text = "Lock Off";
                toggleLED(lockLED, false);
                controller.indicateRemoteConnection(channelNumber, false);
                controller.DisengageLock(name);
            }


        }

        

        private void PGainSet_Click(object sender, EventArgs e)
        {
            controller.setPGain(name, Convert.ToDouble(PGain.Text));
        }

        private void IGainSet_Click(object sender, EventArgs e)
        {
            controller.setIGain(name, Convert.ToDouble(IGain.Text));
        }
        private void offsetSet_Click(object sender, EventArgs e)
        {
            double g = Convert.ToDouble(offset.Text);
            controller.lasers[name].offsetVoltage = g;
            controller.resetOutput(name);
        }

        private void setAsReading_Click(object sender, EventArgs e)
        {
            double currentFreq = Math.Round(controller.getFrequency(channelNumber),6);
            controller.lasers[name].setFrequency = currentFreq;
            SetPoint.Text = Convert.ToString(currentFreq);
        }

        private void resetBtn_Click(object sender, EventArgs e)
        {
            controller.resetOutput(name);
        }

        private void resetGraph_Click(object sender, EventArgs e)
        {
            UpdateRenderedObject<Chart>(errorScatterGraph, (Chart obj) => { obj.Series[0].Points.Clear(); });
            //UIHelper.ClearGraph(errorScatterGraph);
            controller.timeList[name] = 0;
            controller.lasers[name].sumedNoise = 0.0;
            controller.lasers[name].loopCount = 0;
            controller.lasers[name].RMSNoise = 0.0;
        }

        private void stepUpBtn_Click(object sender, EventArgs e)
        {
            controller.lasers[name].setFrequency += Convert.ToDouble(stepSize.Text) / 1000000;
        }

        private void stepDownBtn_Click(object sender, EventArgs e)
        {
            controller.lasers[name].setFrequency -= Convert.ToDouble(stepSize.Text) / 1000000;
        }

        private void scaleUp_click(object sender, EventArgs e)
        {
            if (scale > 1) scale *= 0.25;
            // With no points (e.g. just after Reset graph) leave the axis alone; the next point sets it with the new scale.
            if (errorScatterGraph.Series[0].Points.Count == 0) return;
            UpdateRenderedObject<Chart>(errorScatterGraph, (Chart obj) => { obj.ChartAreas[0].AxisX.Minimum = Math.Max(obj.Series[0].Points.Last().XValue - scale, scale); });
            UpdateRenderedObject<Chart>(errorScatterGraph, (Chart obj) => { obj.ChartAreas[0].AxisX.Maximum = Math.Max(obj.Series[0].Points.Last().XValue, scale); });
            //errorPlot.XAxis.Range = new NationalInstruments.UI.Range(0, scale);
        }

        private void scaleDown_click(object sender, EventArgs e)
        {
            if (scale < 1000) scale *= 4;
            if (errorScatterGraph.Series[0].Points.Count == 0) return;
            UpdateRenderedObject<Chart>(errorScatterGraph, (Chart obj) => { obj.ChartAreas[0].AxisX.Minimum = Math.Max(obj.Series[0].Points.Last().XValue - scale, scale); });
            UpdateRenderedObject<Chart>(errorScatterGraph, (Chart obj) => { obj.ChartAreas[0].AxisX.Maximum = Math.Max(obj.Series[0].Points.Last().XValue, scale); });
            //errorPlot.XAxis.Range = new NationalInstruments.UI.Range(0, scale);
            
        }

        private void logData_check(object sender, EventArgs e)
        {
            controller.lasers[name].logData = checkBoxLogData.Checked;
        }

        #endregion


        #region Error signal Plot
        public void AppendToErrorGraph(double lockCount, double error)//In MHz
        {
            if (double.IsInfinity(error) || Math.Abs(error) > 1e4)
            {
                return; // Skip WLM error codes and non-finite values to prevent chart overflow
            }
            // One Invoke, so the chart cannot repaint between setting Minimum and Maximum.
            // With separate Invokes, a jump in lockCount larger than scale left Minimum > Maximum
            // for a moment, and a paint then threw "minimum value of the axis is greater than...".
            UpdateRenderedObject<Chart>(errorScatterGraph, (Chart obj) =>
            {
                obj.Series[0].Points.AddXY(lockCount, error);
                if (obj.Series[0].Points.Count > maxpoints) obj.Series[0].Points.RemoveAt(0);
                obj.ChartAreas[0].AxisX.Maximum = Math.Max(lockCount, scale);
                obj.ChartAreas[0].AxisX.Minimum = Math.Max(lockCount - scale, 0);
            });
            //UIHelper.appendPointToScatterGraph(errorScatterGraph, errorPlot, lockCount, error);
        }

        public void ClearErrorGraph()
        {
            UpdateRenderedObject<Chart>(errorScatterGraph, (Chart obj) => { obj.Series[0].Points.Clear(); }); 
            //UIHelper.ClearGraph(errorScatterGraph);
        }
            #endregion
        private void errorScatterGraph_PlotDataChanged(object sender, NationalInstruments.UI.XYPlotDataChangedEventArgs e)
        {
        }

        private void controlPanel_Enter(object sender, EventArgs e)
        {

        }

        private void groupBoxLaserInfo_Enter(object sender, EventArgs e)
        {

        }

        private void label12_Click(object sender, EventArgs e)
        {

        }

        private void label13_Click(object sender, EventArgs e)
        {

        }

        public void UpdateRenderedObject<T>(T obj, Action<T> updateFunc) where T : Control
        {
            obj.Invoke(new UpdateObjectDelegate<T>(UpdateObject), new object[] { obj, updateFunc });
        }

        private delegate void UpdateObjectDelegate<T>(T obj, Action<T> updateFunc) where T : Control;

        private void UpdateObject<T>(T obj, Action<T> updateFunc) where T : Control
        {
            updateFunc(obj);
        }

        private void checkBoxLogData_CheckedChanged(object sender, EventArgs e)
        {

        }
    }
}
