// VOSA.exe: one window around the app server. Everything it starts and writes stays on the SSD.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

static class Program
{
    [STAThread]
    static void Main()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        if (!File.Exists(Path.Combine(root, "server", "app.py"))) root = Path.Combine(root, "VOSA");   // VOSA.exe next to the VOSA folder
        AppDomain.CurrentDomain.AssemblyResolve += (s, e) =>
        {
            string f = Path.Combine(root, "bin", "webview2", new System.Reflection.AssemblyName(e.Name).Name + ".dll");
            return File.Exists(f) ? System.Reflection.Assembly.LoadFrom(f) : null;
        };
        Run(root);
    }

    static void Run(string root)
    {
        bool first;
        bool test = Environment.GetEnvironmentVariable("VOSA_CDP") != null;
        if (Environment.GetCommandLineArgs().Contains("--progress"))
        {
            using (new Mutex(true, "VOSA-progress-" + root.Replace('\\', '/'), out first))
                if (first) { Application.EnableVisualStyles(); Application.Run(new Progress(root)); }
            return;
        }
        using (new Mutex(true, "VOSA-window", out first))
        {
            if (!first && !test) { Native.ShowOther(); return; }
            Application.EnableVisualStyles();
            Application.Run(new Shell(root, test));
        }
    }
}

static class Native
{
    [DllImport("user32.dll")] public static extern int GetSystemMetricsForDpi(int i, uint dpi);
    [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern IntPtr FindWindow(string cls, string name);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr h);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
    [DllImport("dwmapi.dll")] public static extern int DwmSetWindowAttribute(IntPtr h, int a, ref int v, int size);
    [DllImport("kernel32.dll")] static extern IntPtr CreateJobObject(IntPtr a, string n);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr j, int c, IntPtr p, uint len);
    [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr j, IntPtr p);
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    static IntPtr job;

    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern uint RegisterWindowMessage(string s);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
    [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int pid);
    public static readonly uint Come = RegisterWindowMessage("VOSA-come");

    public static void ShowOther()
    {
        IntPtr h = FindWindow(null, "VOSA");
        if (h != IntPtr.Zero) { AllowSetForegroundWindow(-1); PostMessage(h, Come, IntPtr.Zero, IntPtr.Zero); }  // it may be closed to the background, see Shell.Back
    }

    [StructLayout(LayoutKind.Sequential)] struct FLASHWINFO { public uint size; public IntPtr hwnd; public uint flags, count, timeout; }
    [DllImport("user32.dll")] static extern bool FlashWindowEx(ref FLASHWINFO f);
    public static void Flash(IntPtr h) { var f = new FLASHWINFO { size = (uint)Marshal.SizeOf(typeof(FLASHWINFO)), hwnd = h, flags = 2 | 12, count = 5 }; FlashWindowEx(ref f); }  // taskbar, until the window comes to the front

    // When this window ends for any reason, Windows ends the server and everything it started.
    public static void Adopt(Process p)
    {
        job = CreateJobObject(IntPtr.Zero, null);
        int len = IntPtr.Size == 8 ? 144 : 112;
        IntPtr mem = Marshal.AllocHGlobal(len);
        for (int i = 0; i < len; i++) Marshal.WriteByte(mem, i, 0);
        Marshal.WriteInt32(mem, 16, 0x2000);   // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        SetInformationJobObject(job, 9, mem, (uint)len);
        Marshal.FreeHGlobal(mem);
        AssignProcessToJobObject(job, p.Handle);
    }
}

class Shell : Form
{
    readonly string root, token;
    readonly bool test;
    readonly int port;
    WebView2 web;
    CoreWebView2Environment env; TaskCompletionSource<bool> ready;
    Orb orb; bool quit, away; string first;  // away: the window is closed and Jarvis goes on; first: what the page opens when it is there
    static readonly System.Net.Http.HttpClient http = new System.Net.Http.HttpClient();
    readonly Label wait = new Label();
    readonly StringBuilder errors = new StringBuilder();
    Process server;

    public Shell(string root, bool test)
    {
        this.root = root; this.test = test;
        string p = Environment.GetEnvironmentVariable("VOSA_PORT");
        port = p == null ? 11700 : int.Parse(p);
        token = Environment.GetEnvironmentVariable("VOSA_TOKEN");
        if (token == null)
        {
            var b = new byte[32];
            using (var r = RandomNumberGenerator.Create()) r.GetBytes(b);
            token = Convert.ToBase64String(b).Replace('+', '-').Replace('/', '_').TrimEnd('=');
        }
        Text = "VOSA";
        BackColor = Color.FromArgb(13, 13, 13);
        AutoScaleMode = AutoScaleMode.Dpi;
        MinimumSize = new Size(820, 560);
        Size = new Size(1600, 1000);
        var area = Screen.PrimaryScreen.WorkingArea;
        if (Width > area.Width || Height > area.Height) Size = new Size(Math.Min(Width, area.Width), Math.Min(Height, area.Height));
        StartPosition = FormStartPosition.CenterScreen;
        if (test) { StartPosition = FormStartPosition.Manual; Location = new Point(-4000, 60); Size = new Size(1600, 1000); ShowInTaskbar = false; }
        try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        wait.Text = "Starting VOSA"; wait.ForeColor = Color.FromArgb(179, 179, 179); wait.Font = new Font("Segoe UI", 11f);
        wait.Dock = DockStyle.Fill; wait.TextAlign = ContentAlignment.MiddleCenter;
        Controls.Add(wait);
        Load += async (s, e) => { try { await Start(); } catch (Exception x) { Fail(x.Message); } };
        FormClosed += (s, e) => { try { if (server != null && !server.HasExited) server.Kill(); } catch { } };
    }

    protected override bool ShowWithoutActivation { get { return test; } }

    void Fail(string why)
    {
        if (web != null) web.Visible = false;
        wait.Visible = true;
        if (away) Back(null);
        wait.Text = "VOSA could not start.\n\n" + why + "\n\nIf an antivirus removed files from the VOSA folder, allow the folder and copy the files back.\nUntil then, OpenCode.exe on this SSD still works.";
    }

    async Task Start()
    {
        string home = Path.Combine(root, "home");
        CoreWebView2Environment.SetLoaderDllFolderPath(Path.Combine(root, "bin", "webview2"));
        bool have = Environment.GetEnvironmentVariable("VOSA_NO_WEBVIEW") == null;
        if (have) try { have = !string.IsNullOrEmpty(CoreWebView2Environment.GetAvailableBrowserVersionString()); } catch (Exception) { have = false; }
        ready = new TaskCompletionSource<bool>();
        var si = new ProcessStartInfo(Path.Combine(root, "bin", "python", "python.exe"), "-X utf8 -I -u \"" + Path.Combine(root, "server", "app.py") + "\" --ready")
        { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true, WorkingDirectory = root };
        si.EnvironmentVariables["VOSA_TOKEN"] = token;
        si.EnvironmentVariables["VOSA_PORT"] = port.ToString();
        if (!have) si.EnvironmentVariables["VOSA_LAST_WINDOW"] = "1";  // the server ends when the Edge window is closed
        si.EnvironmentVariables["TEMP"] = si.EnvironmentVariables["TMP"] = Path.Combine(root, "temp");
        Directory.CreateDirectory(Path.Combine(root, "temp"));
        server = new Process { StartInfo = si, EnableRaisingEvents = true };
        string log = Path.Combine(root, "logs", "app", "server.log");
        Directory.CreateDirectory(Path.GetDirectoryName(log));
        File.WriteAllText(log, "");
        server.OutputDataReceived += (s, e) => { if (e.Data == null) return; if (e.Data.StartsWith("READY")) ready.TrySetResult(true); else if (e.Data.StartsWith("ORB ")) Tell(e.Data.Substring(4)); };
        server.ErrorDataReceived += (s, e) => { if (e.Data == null) return; lock (errors) { errors.AppendLine(e.Data); try { File.AppendAllText(log, e.Data + "\n"); } catch { } } };
        server.Exited += (s, e) => { ready.TrySetResult(false); if (have && IsHandleCreated && !IsDisposed) try { BeginInvoke((Action)(() => Fail(Tail()))); } catch { } };
        server.Start();
        Native.Adopt(server);
        server.BeginOutputReadLine(); server.BeginErrorReadLine();

        // The window shows only pages of this PC. Everything else that the engine wants by itself (updates, telemetry) runs into a dead end.
        string args = "--disable-features=msSmartScreenProtection,CalculateNativeWinOcclusion --disable-background-networking --disable-component-update --disable-domain-reliability --no-pings --no-first-run --disable-quic "
            + "--proxy-server=http://127.0.0.1:9 --proxy-bypass-list=localhost;127.0.0.1";
        if (test) args += " --mute-audio --disable-backgrounding-occluded-windows --disable-renderer-backgrounding --remote-debugging-port=" + Environment.GetEnvironmentVariable("VOSA_CDP");
        string data = Environment.GetEnvironmentVariable("VOSA_WEBDATA") ?? Path.Combine(home, "webview");
        if (!have) { await InEdge(ready.Task, data + "-edge", args); return; }
        env = await CoreWebView2Environment.CreateAsync(null, data, new CoreWebView2EnvironmentOptions(args));
        await Page();
    }

    // The page of VOSA. It is made again when the window comes back from the background.
    async Task Page()
    {
        var w = web = new WebView2 { Dock = DockStyle.Fill, Visible = false, DefaultBackgroundColor = BackColor };
        Controls.Add(w); w.BringToFront(); wait.Visible = true; wait.BringToFront();
        await w.EnsureCoreWebView2Async(env);
        var c = w.CoreWebView2;
        c.Settings.IsNonClientRegionSupportEnabled = true;
        c.Settings.AreDefaultContextMenusEnabled = false;
        c.Settings.IsStatusBarEnabled = false;
        c.Settings.IsPasswordAutosaveEnabled = false;
        c.Settings.IsGeneralAutofillEnabled = false;
        c.Settings.AreBrowserAcceleratorKeysEnabled = test;
        c.WebMessageReceived += OnMessage;
        c.NewWindowRequested += (s, e) => { e.Handled = true; };
        string own = "http://localhost:" + port + "/";  // passkeys need a name, not a number; the server itself listens on 127.0.0.1 only
        c.NavigationStarting += (s, e) => { if (!e.Uri.StartsWith(own)) e.Cancel = true; };
        c.PermissionRequested += (s, e) =>
        {
            bool ok = e.Uri.StartsWith(own) && (e.PermissionKind == CoreWebView2PermissionKind.Microphone || e.PermissionKind == CoreWebView2PermissionKind.ClipboardRead);
            e.State = ok ? CoreWebView2PermissionState.Allow : CoreWebView2PermissionState.Deny;
        };
        if (!await ready.Task) { Fail(Tail()); return; }
        var body = new MemoryStream(Encoding.ASCII.GetBytes("token=" + token));
        int tries = 0;
        Action go = () => { body.Position = 0; c.NavigateWithWebResourceRequest(env.CreateWebResourceRequest(own + "open", "POST", new MemoryStream(body.ToArray()), "Content-Type: application/x-www-form-urlencoded")); };
        c.NavigationCompleted += async (s, e) =>
        {
            if (e.IsSuccess) { w.Visible = true; wait.Visible = false; }
            else if (!w.Visible && ++tries < 10) { await Task.Delay(500); go(); }  // never stay on an error page
            else if (!w.Visible) Fail("The page did not load (" + e.WebErrorStatus + ").");
        };
        go();
    }

    // ---------- Jarvis ----------
    readonly System.Web.Script.Serialization.JavaScriptSerializer json = new System.Web.Script.Serialization.JavaScriptSerializer();

    void Tell(string line)
    {
        System.Collections.Generic.Dictionary<string, object> d;
        try { d = json.Deserialize<System.Collections.Generic.Dictionary<string, object>>(line); } catch (Exception) { return; }
        try { BeginInvoke((Action)(() => { if (IsDisposed) return; if (orb == null) { if (!d.ContainsKey("on") || !(d["on"] is bool) || !(bool)d["on"]) return; orb = new Orb(Post, Window, test); } orb.Take(d); if (away && d.ContainsKey("end")) { quit = true; Close(); return; } if (d.ContainsKey("open")) Back(d["open"] as string == "" ? null : d["open"] as string); })); } catch (InvalidOperationException) { }
    }

    async void Post(string body)
    {
        try
        {
            var q = new System.Net.Http.HttpRequestMessage(System.Net.Http.HttpMethod.Post, "http://127.0.0.1:" + port + "/api/jarvis") { Content = new System.Net.Http.StringContent(body, Encoding.UTF8, "application/json") };
            q.Headers.Add("X-Vosa", token);
            (await http.SendAsync(q)).Dispose();
        }
        catch (Exception) { }  // the server is ending
    }

    void Window(string what)
    {
        if (what == "quit") { quit = true; Close(); }
        else if (what.StartsWith("open")) Back(what.Length > 5 ? what.Substring(5) : null);
    }

    // Closing the window while Jarvis is on: the page and its memory go, the server and the orb stay.
    void Aside()
    {
        away = true; Hide();
        var w = web; web = null;
        if (w != null) { Controls.Remove(w); w.Dispose(); }
        GC.Collect();
    }

    // The window again, on the given chat or page.
    async void Back(string what)
    {
        first = what;
        if (away) { away = false; Show(); if (env != null) try { await Page(); } catch (Exception x) { Fail(x.Message); } }
        else if (what != null && web != null && web.CoreWebView2 != null) web.CoreWebView2.PostWebMessageAsString("show " + what);
        if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
        if (!test) { Activate(); Native.SetForegroundWindow(Handle); }
    }

    // Windows Forms adds the height of a title bar, which this window does not have, each time it comes back from full screen or from the taskbar.
    Size plain; bool grown, fixing;
    protected override void OnSizeChanged(EventArgs e)
    {
        base.OnSizeChanged(e);
        if (WindowState != FormWindowState.Normal || !IsHandleCreated) { grown = IsHandleCreated; return; }
        if (!grown) { plain = Size; return; }
        if (fixing) return;
        fixing = true;
        BeginInvoke((Action)(() =>
        {
            fixing = false;
            if (WindowState != FormWindowState.Normal) return;
            if (Width == plain.Width && Height != plain.Height && Math.Abs(Height - plain.Height) < 80) Size = plain;
            grown = false; plain = Size;
        }));
    }
    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        base.OnFormClosing(e);
        if (!quit && orb != null && orb.On && env != null && e.CloseReason == CloseReason.UserClosing) { e.Cancel = true; Aside(); }
        else if (orb != null) { orb.Dispose(); orb = null; }
    }

    // A PC without WebView2: the same page in an Edge app window. This small window stays minimized; when Edge closes, VOSA ends.
    async Task InEdge(Task<bool> ready, string data, string args)
    {
        if (!await ready) { Fail(Tail()); return; }
        string edge = null;
        foreach (var v in new[] { "ProgramFiles(x86)", "ProgramFiles", "LocalAppData" })
        {
            string p = Path.Combine(Environment.GetEnvironmentVariable(v) ?? "", "Microsoft\\Edge\\Application\\msedge.exe");
            if (File.Exists(p)) { edge = p; break; }
        }
        if (edge == null) { Fail("This PC has neither WebView2 nor Microsoft Edge."); return; }
        // the token stands behind the #, so it is never sent to anyone; the page hands it over once
        var si = new ProcessStartInfo(edge, "--app=\"http://localhost:" + port + "/ui/enter.html#" + token + "\" --user-data-dir=\"" + data + "\" --window-size=1600,1000 " + (test ? "--window-position=-4000,60 " : "") + args) { UseShellExecute = false };
        var e = Process.Start(si);
        Native.Adopt(e);
        wait.Text = "VOSA is open in an Edge window, because this PC has no WebView2.\nClose that window to end VOSA.";
        WindowState = FormWindowState.Minimized;
        await Task.Run(() => server.WaitForExit());
        Close();
    }

    string Tail() { lock (errors) { string t = errors.ToString(); return t.Length > 900 ? t.Substring(t.Length - 900) : t; } }

    void OnMessage(object s, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (!e.Source.StartsWith("http://localhost:" + port + "/")) return;
        string m = e.TryGetWebMessageAsString();
        if (m == "min") WindowState = FormWindowState.Minimized;
        else if (m == "max") WindowState = WindowState == FormWindowState.Maximized ? FormWindowState.Normal : FormWindowState.Maximized;
        else if (m == "close") BeginInvoke((Action)Close);  // not inside the message of the page that ends with it
        else if (m == "first") { if (first != null) { web.CoreWebView2.PostWebMessageAsString("show " + first); first = null; } }
        else if (m == "quit") { quit = true; BeginInvoke((Action)Close); }
        else if (test) { }  // self-tests open nothing outside the window
        else if (m.StartsWith("open http://") || m.StartsWith("open https://")) Process.Start(new ProcessStartInfo(m.Substring(5)) { UseShellExecute = true });
        else if (m.StartsWith("attention ")) Attention(m.Substring(10).Split('\t'));
        else if (m == "folder")
            using (var d = new FolderBrowserDialog { Description = "Pick a folder on the SSD" })
                if (d.ShowDialog(this) == DialogResult.OK) web.CoreWebView2.PostWebMessageAsString("folder " + d.SelectedPath);
    }

    NotifyIcon note; string about;
    // A chat finished or needs the user while the window is not in front. The icon next to the clock is there only as long as the message.
    void Attention(string[] a)
    {
        if (a.Length < 3 || Form.ActiveForm == this) return;
        if (test) return;  // self-tests disturb nobody; the page records the request
        Native.Flash(Handle);
        about = a[0];
        if (note == null)
        {
            note = new NotifyIcon { Icon = Icon, Text = "VOSA" };
            Action hide = () => note.Visible = false;
            note.BalloonTipClosed += (s, e) => hide();
            note.BalloonTipClicked += (s, e) => { hide(); if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal; Activate(); web.CoreWebView2.PostWebMessageAsString("show " + about); };
            FormClosed += (s, e) => note.Dispose();
        }
        note.Visible = true;
        Balloon.Show(note, a[1], a[2].Length > 0 ? a[2] : "Open VOSA to see it.");
    }

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        int on = 1; Native.DwmSetWindowAttribute(Handle, 20, ref on, 4);   // dark frame
    }

    // The page draws its own title bar: give the whole top to it, keep the resize borders on the other sides.
    protected override void WndProc(ref Message m)
    {
        if (m.Msg == Native.Come) { Back(null); return; }
        if (m.Msg == 0x83 && m.WParam != IntPtr.Zero)
        {
            var before = (Native.RECT)Marshal.PtrToStructure(m.LParam, typeof(Native.RECT));
            base.WndProc(ref m);
            var r = (Native.RECT)Marshal.PtrToStructure(m.LParam, typeof(Native.RECT));
            uint dpi = Native.GetDpiForWindow(Handle);
            int frame = Native.GetSystemMetricsForDpi(33, dpi) + Native.GetSystemMetricsForDpi(92, dpi);
            r.Top = before.Top + (Native.IsZoomed(Handle) ? frame : 1);  // not WindowState: that one changes only after this message, and then the top was cut off by the frame
            Marshal.StructureToPtr(r, m.LParam, false);
            return;
        }
        base.WndProc(ref m);
    }
}
