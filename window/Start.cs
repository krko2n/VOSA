// The small VOSA.exe beside the VOSA folder: it only starts VOSA\VOSA.exe, so it never gets old. Built by tools/build-window.py --starter.
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;

static class Start
{
    [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int pid);

    [STAThread]
    static void Main(string[] args)
    {
        string exe = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "VOSA", "VOSA.exe");
        try
        {
            if (!File.Exists(exe)) throw new FileNotFoundException("The file VOSA\\VOSA.exe is not here. This starter has to stay beside the VOSA folder.");
            for (int i = 0; i < args.Length; i++) args[i] = "\"" + args[i].Replace("\"", "") + "\"";
            using (Process.Start(new ProcessStartInfo(exe, string.Join(" ", args)) { UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(exe) })) AllowSetForegroundWindow(-1);  // the window may come to the front, also when VOSA is open already
        }
        catch (Exception x) { MessageBox.Show(x.Message, "VOSA", MessageBoxButtons.OK, MessageBoxIcon.Warning); }
    }
}
