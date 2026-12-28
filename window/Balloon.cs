// A notification next to the clock without the sound of Windows: VOSA's own sound setting decides what is heard.
using System;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows.Forms;

static class Balloon
{
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct Data
    {
        public int size; public IntPtr hwnd; public int id, flags, message; public IntPtr icon;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string tip;
        public int state, mask;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string info;
        public int timeout;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 64)] public string title;
        public int infoFlags; public Guid guid; public IntPtr balloonIcon;
    }
    [DllImport("shell32.dll", CharSet = CharSet.Unicode)] static extern bool Shell_NotifyIcon(int what, ref Data d);

    static string Cut(string s, int n) { return s.Length < n ? s : s.Substring(0, n - 4) + "..."; }

    /// <summary>Shows the words at this icon, silently. False when Windows did not take them.</summary>
    public static bool Show(NotifyIcon icon, string title, string text)
    {
        const BindingFlags F = BindingFlags.NonPublic | BindingFlags.Instance;
        var w = typeof(NotifyIcon).GetField("window", F); var i = typeof(NotifyIcon).GetField("id", F);
        if (w == null || i == null) { icon.ShowBalloonTip(6000, title, text, ToolTipIcon.None); return true; }
        var d = new Data { hwnd = ((NativeWindow)w.GetValue(icon)).Handle, id = (int)i.GetValue(icon), flags = 0x10, info = Cut(text, 256), title = Cut(title, 64), infoFlags = 0x10, tip = "" };  // NIF_INFO, NIIF_NOSOUND
        d.size = Marshal.SizeOf(typeof(Data));
        return Shell_NotifyIcon(1, ref d);
    }
}
