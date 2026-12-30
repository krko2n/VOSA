// Jarvis on the screen: the orb in the corner, the bubble with his words, and the pointer that shows where he clicks.
// Everything is drawn only while something moves. At rest the orb is one still picture and costs nothing.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Linq;
using System.Runtime.InteropServices;
using System.Windows.Forms;

static class Layer
{
    [StructLayout(LayoutKind.Sequential)] struct PT { public int X, Y; }
    [StructLayout(LayoutKind.Sequential, Pack = 1)] struct BLEND { public byte Op, Flags, Alpha, Format; }
    [DllImport("user32.dll", SetLastError = true)] static extern bool UpdateLayeredWindow(IntPtr h, IntPtr dst, ref PT at, ref PT size, IntPtr src, ref PT from, int key, ref BLEND b, int flags);
    [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr h);
    [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr h, IntPtr dc);
    [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
    [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
    [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr o);
    [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr o);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int t, uint flags);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out Native.RECT r);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr h, System.Text.StringBuilder b, int n);
    [DllImport("shcore.dll")] static extern int GetDpiForMonitor(IntPtr m, int kind, out uint x, out uint y);
    [DllImport("user32.dll")] static extern IntPtr MonitorFromPoint(Point p, uint flags);
    public delegate void WinEvent(IntPtr hook, uint ev, IntPtr h, int obj, int child, uint thread, uint time);
    [DllImport("user32.dll")] public static extern IntPtr SetWinEventHook(uint a, uint b, IntPtr m, WinEvent f, uint pid, uint tid, uint flags);
    [DllImport("user32.dll")] public static extern bool UnhookWinEvent(IntPtr h);
    [DllImport("user32.dll")] public static extern bool RegisterHotKey(IntPtr h, int id, uint mod, uint vk);
    [DllImport("user32.dll")] public static extern bool UnregisterHotKey(IntPtr h, int id);

    public static float Scale(Point p)
    {
        try { uint x, y; if (GetDpiForMonitor(MonitorFromPoint(p, 2), 0, out x, out y) == 0) return x / 96f; } catch (Exception) { }
        return 1f;
    }

    public static bool Moves = true;  // his own switch: with "Animation effects" off in Windows he would answer like a picture

    public static void Show(IntPtr h, Bitmap b, Point at, byte alpha)
    {
        IntPtr screen = GetDC(IntPtr.Zero), mem = CreateCompatibleDC(screen), bmp = b.GetHbitmap(Color.FromArgb(0)), old = SelectObject(mem, bmp);
        PT p = new PT { X = at.X, Y = at.Y }, s = new PT { X = b.Width, Y = b.Height }, o = new PT();
        var f = new BLEND { Op = 0, Alpha = alpha, Format = 1 };
        UpdateLayeredWindow(h, screen, ref p, ref s, mem, ref o, 0, ref f, 2);
        SelectObject(mem, old); DeleteObject(bmp); DeleteDC(mem); ReleaseDC(IntPtr.Zero, screen);
    }

    public static GraphicsPath Round(RectangleF r, float d)
    {
        var p = new GraphicsPath(); d *= 2;
        p.AddArc(r.X, r.Y, d, d, 180, 90); p.AddArc(r.Right - d, r.Y, d, d, 270, 90); p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90); p.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
        p.CloseFigure(); return p;
    }
}

// A window that is only a picture with soft edges: always on top, never in the taskbar, never takes the keyboard away.
class Glass : Form
{
    readonly bool through;
    protected Bitmap pic; protected Point at; byte alpha = 255;
    public Glass(string name, bool through)
    {
        this.through = through;
        FormBorderStyle = FormBorderStyle.None; ShowInTaskbar = false; StartPosition = FormStartPosition.Manual; AutoScaleMode = AutoScaleMode.None;
        Text = name; AccessibleName = name;
    }
    protected override bool ShowWithoutActivation { get { return true; } }
    protected override CreateParams CreateParams
    {
        get { var c = base.CreateParams; c.ExStyle |= 0x80000 | 0x80 | 0x8 | 0x8000000 | (through ? 0x20 : 0); return c; }  // layered, tool window, topmost, no activation, click-through
    }
    public void Put(Bitmap b, Point p, byte a = 255)
    {
        if (pic != null && pic != b) pic.Dispose();
        pic = b; at = p; alpha = a;
        if (IsHandleCreated) Layer.Show(Handle, b, p, a);
    }
    public void Fade(byte a) { if (pic != null) { alpha = a; Layer.Show(Handle, pic, at, a); } }
    public Point At { get { return at; } }
    public Size Pic { get { return pic == null ? Size.Empty : pic.Size; } }
    public void Save(string f) { if (pic != null) pic.Save(f, ImageFormat.Png); }
    public void Rise() { Layer.SetWindowPos(Handle, new IntPtr(-1), 0, 0, 0, 0, 0x13); }
}

class Orb : Glass
{
    const int R = 46;  // radius of the outer ring, in units of a 96-dpi screen; the picture is a bit bigger for the glow
    const int S = 124;
    static readonly Color Y = Color.FromArgb(255, 224, 26), Red = Color.FromArgb(255, 107, 97), Grey = Color.FromArgb(150, 150, 150);
    readonly Action<string> post;       // JSON for the server
    readonly Action<string> window;     // "open <chat>" or "quit"
    readonly bool test; readonly int off;  // the self-tests keep everything outside the screens
    readonly Timer beat = new Timer { Interval = 33 };
    readonly Bubble bubble; readonly Hand hand;
    readonly Layer.WinEvent seen; IntPtr hook;
    string state = "idle", monitor = ""; bool on, word, hidden, covered; float[] spoken; double spokenAt;
    float level, shown, turn, open, scale = 1; double last;
    float fx = 1, fy = 1; bool own;     // place on the monitor as shares of its free area; own: the user put it there
    Point down; bool pressed, dragged; Point from;
    public int Frames;

    public Orb(Action<string> post, Action<string> window, bool test) : base("Jarvis", false)
    {
        this.post = post; this.window = window; this.test = test; off = test && Environment.GetEnvironmentVariable("VOSA_ORB_SEEN") == null ? -20000 : 0;
        AccessibleDescription = "Click to speak, right-click for the menu";
        bubble = new Bubble(post, window, this); hand = new Hand();
        beat.Tick += (s, e) => Draw();
        seen = (a, b, h, c, d, t, m) => Cover(h);
        Cursor = Cursors.Hand;
    }

    public bool On { get { return on; } }

    static double Now { get { return Environment.TickCount / 1000.0; } }
    static T Get<T>(IDictionary<string, object> d, string k, T other) { object v; if (!d.TryGetValue(k, out v) || v == null) return other; try { return (T)Convert.ChangeType(v, typeof(T), System.Globalization.CultureInfo.InvariantCulture); } catch (Exception) { return other; } }

    // One line from the server.
    public void Take(IDictionary<string, object> d)
    {
        if (d.ContainsKey("on")) Switch(Get(d, "on", false));
        if (d.ContainsKey("word")) word = Get(d, "word", true);
        if (d.ContainsKey("hidden")) hidden = Get(d, "hidden", false);
        if (d.ContainsKey("moves")) { Layer.Moves = Get(d, "moves", true); if (!Layer.Moves) beat.Stop(); }
        if (d.ContainsKey("monitor"))
        {
            monitor = Get(d, "monitor", ""); var p = d.ContainsKey("place") ? d["place"] as IList : null;
            own = p != null && p.Count == 2;
            fx = own ? Convert.ToSingle(p[0]) : 1; fy = own ? Convert.ToSingle(p[1]) : 1;
        }
        if (d.ContainsKey("state"))
        {
            string s = Get(d, "state", "idle");
            if (s != state) { state = s; if (s != "speak") spoken = null; AccessibleDescription = Words(s) + ". Click to speak, right-click for the menu"; }
            if (s == "idle") hand.Vanish();
        }
        if (d.ContainsKey("level")) level = Math.Min(1, Get(d, "level", 0f) * 9);
        if (d.ContainsKey("voice")) { var v = d["voice"] as IList; spoken = v == null ? null : v.Cast<object>().Select(Convert.ToSingle).ToArray(); spokenAt = Now; }
        if (!on) return;
        if (d.ContainsKey("say")) { var s = d["say"] as IDictionary<string, object>; if (s == null) bubble.Vanish(); else bubble.Say(s); }
        if (d.ContainsKey("point")) { var p = d["point"] as IList; if (p != null) hand.Go(new Point(Convert.ToInt32(p[0]), Convert.ToInt32(p[1])), Middle, off); }
        if (test && d.ContainsKey("press")) bubble.Press(Get(d, "press", 0));
        if (d.ContainsKey("shot")) { string f = Get(d, "shot", ""); Save(f + "-orb.png"); bubble.Save(f + "-bubble.png"); hand.Save(f + "-hand.png"); System.IO.File.WriteAllText(f + ".txt", Frames.ToString()); }
        Draw(); Wake();
    }

    static string Words(string s) { return s == "hear" ? "Listening" : s == "think" ? "Thinking" : s == "work" ? "Working" : s == "speak" ? "Speaking" : s == "ask" ? "Waiting for your answer" : s == "deaf" ? "The microphone is not available" : "Ready"; }

    void Switch(bool v)
    {
        if (v == on) return;
        on = v;
        if (v)
        {
            Show(); hook = Layer.SetWinEventHook(3, 3, IntPtr.Zero, seen, 0, 0, 0);
            if (!test) Layer.RegisterHotKey(Handle, 1, 0x4003, 0x4A);  // Ctrl+Alt+J
        }
        else
        {
            beat.Stop(); if (hook != IntPtr.Zero) Layer.UnhookWinEvent(hook); hook = IntPtr.Zero;
            Layer.UnregisterHotKey(Handle, 1); bubble.Vanish(true); hand.Vanish(true); Hide();
        }
    }

    // ---------- where he is ----------
    Screen Place { get { return Screen.AllScreens.FirstOrDefault(s => s.DeviceName == monitor) ?? Screen.PrimaryScreen; } }
    public Rectangle Area { get { return Place.WorkingArea; } }
    public float K { get { return scale; } }
    public Point Middle { get { int s = (int)(S * scale) / 2; return new Point(at.X - off + s, at.Y + s); } }
    public int Off { get { return off; } }
    public float Ring { get { return R * scale; } }

    Point Corner()
    {
        var a = Area; scale = Layer.Scale(new Point(a.X + a.Width / 2, a.Y + a.Height / 2));
        int s = (int)(S * scale), rim = (int)((S / 2 - R - 10) * scale);  // the glow may reach over the edge, the ring keeps 10 px
        return new Point(a.X - rim + (int)(fx * (a.Width - s + 2 * rim)) + off, a.Y - rim + (int)(fy * (a.Height - s + 2 * rim)));
    }

    // A game or a film over the whole screen: he gets out of the picture until he has something to say.
    void Cover(IntPtr h)
    {
        Native.RECT r; var c = new System.Text.StringBuilder(64); Layer.GetClassName(h, c, 64); string n = c.ToString();
        var b = Place.Bounds;
        covered = n != "WorkerW" && n != "Progman" && n != "Shell_TrayWnd" && Layer.GetWindowRect(h, out r) && r.Left <= b.Left && r.Top <= b.Top && r.Right >= b.Right && r.Bottom >= b.Bottom;
        if (on) { Draw(); if (Visible && !covered) Rise(); }
    }

    // ---------- the picture ----------
    bool Busy { get { return state != "idle" && state != "deaf"; } }
    void Wake() { if ((Busy && Layer.Moves || Math.Abs(open - Goal) > .01f) && !beat.Enabled) { last = Now; beat.Start(); } }
    float Goal { get { return state == "idle" || state == "deaf" ? 0 : 1; } }

    public void Again() { if (on && !beat.Enabled) Draw(); }

    void Draw()
    {
        if (!on) return;
        double t = Now; float dt = (float)Math.Min(.1, Math.Max(0, t - last)); last = t; Frames++;
        float want = state == "hear" ? level : 0;
        if (state == "speak" && spoken != null && spoken.Length > 0) { int i = (int)((t - spokenAt) * 15); want = i >= 0 && i < spoken.Length ? Math.Min(1, spoken[i] * 5) : 0; }
        shown += (want - shown) * Math.Min(1, dt * (want > shown ? 22 : 9));
        open += (Goal - open) * Math.Min(1, dt * 9); if (!Layer.Moves) open = Goal;
        turn += dt * (state == "think" ? 150 : state == "work" ? 90 : state == "hear" ? 26 : 34) * open;
        bool away = (hidden || covered) && !Busy && !pressed && !bubble.Visible;
        var p = pressed && dragged ? at : Corner();
        int s = (int)(S * scale);
        var b = new Bitmap(s, s, PixelFormat.Format32bppPArgb);
        using (var g = Graphics.FromImage(b)) { g.SmoothingMode = SmoothingMode.AntiAlias; g.PixelOffsetMode = PixelOffsetMode.HighQuality; g.TranslateTransform(s / 2f, s / 2f); g.ScaleTransform(scale, scale); Picture(g); }
        Put(b, p, away ? (byte)0 : (byte)255);
        if (!Busy && Math.Abs(open - Goal) < .02f && beat.Enabled) { open = Goal; shown = 0; beat.Stop(); }
    }

    static Color A(Color c, float a) { return Color.FromArgb((int)Math.Max(0, Math.Min(255, a * 255)), c); }
    static void Arc(Graphics g, Color c, float w, float r, float start, float sweep) { using (var p = new Pen(c, w)) g.DrawArc(p, -r, -r, 2 * r, 2 * r, start, sweep); }

    void Picture(Graphics g)
    {
        Color c = state == "deaf" ? Grey : state == "ask" ? Color.FromArgb(255, 149, 51) : Y;
        float o = open, live = shown;
        // glow behind the ring, only while he is awake
        float gr = 50 + 11 * live;
        using (var path = new GraphicsPath())
        {
            path.AddEllipse(-gr - 8, -gr - 8, 2 * gr + 16, 2 * gr + 16);
            using (var br = new PathGradientBrush(path) { CenterColor = A(c, .20f + .30f * o + .2f * live), SurroundColors = new[] { A(c, 0) }, FocusScales = new PointF(.45f, .45f) }) g.FillPath(br, path);
        }
        // the dark glass, readable on a white window as well as on a black one
        using (var br = new SolidBrush(Color.FromArgb(250, 9, 9, 9))) g.FillEllipse(br, -R, -R, 2 * R, 2 * R);
        using (var path = new GraphicsPath())
        {
            path.AddEllipse(-R + 5, -R + 5, 2 * R - 10, 2 * R - 10);
            using (var br = new PathGradientBrush(path) { CenterColor = Color.FromArgb(255, 34, 30, 8), SurroundColors = new[] { Color.FromArgb(0, 9, 9, 9) } }) g.FillPath(br, path);
        }
        Arc(g, A(c, .55f + .4f * o), 1.8f, R - .6f, 0, 360);
        // ticks, like on an instrument
        for (int i = 0; i < 48; i++)
        {
            double a = (i * 7.5 + turn * .18) * Math.PI / 180; bool big = i % 4 == 0; float r1 = R - 4.5f, r2 = R - (big ? 9.5f : 7f);
            using (var p = new Pen(A(c, (big ? .55f : .26f) * (.55f + .45f * o)), big ? 1.5f : 1f)) g.DrawLine(p, (float)Math.Cos(a) * r1, (float)Math.Sin(a) * r1, (float)Math.Cos(a) * r2, (float)Math.Sin(a) * r2);
        }
        // three arcs that turn against each other
        float gap = state == "think" ? 60 : 24;
        for (int i = 0; i < 3; i++) Arc(g, A(c, .35f + .6f * o), 3.4f, R - 15, turn + i * 120, 120 - gap);
        for (int i = 0; i < 2; i++) Arc(g, A(c, .22f + .45f * o), 1.8f, R - 20.5f, -turn * 1.5f + i * 180, state == "work" ? 70 : 130);
        // the core: a still dot at rest, the voice while somebody speaks
        float core = 8.5f + 2.5f * o + 9.5f * live;
        if (state == "work") core += 1.2f * (float)Math.Sin(Now * 5);
        using (var path = new GraphicsPath())
        {
            float h = core + 9; path.AddEllipse(-h, -h, 2 * h, 2 * h);
            using (var br = new PathGradientBrush(path) { CenterColor = A(c, .75f), SurroundColors = new[] { A(c, 0) } }) g.FillPath(br, path);
        }
        using (var br = new SolidBrush(A(c, .92f))) g.FillEllipse(br, -core, -core, 2 * core, 2 * core);
        using (var br = new SolidBrush(Color.FromArgb((int)(120 + 110 * o), 255, 252, 226))) g.FillEllipse(br, -core * .55f, -core * .55f, core * 1.1f, core * 1.1f);
        if (state == "deaf") using (var p = new Pen(Red, 3f) { StartCap = LineCap.Round, EndCap = LineCap.Round }) g.DrawLine(p, -13, 13, 13, -13);
        else if (!word && !Busy) using (var p = new Pen(Color.FromArgb(230, 13, 13, 13), 2.6f) { StartCap = LineCap.Round, EndCap = LineCap.Round }) g.DrawLine(p, -5, 5, 5, -5);  // he does not listen for his name
    }

    // ---------- mouse ----------
    Point Screen_(MouseEventArgs e) { return new Point(at.X - off + e.X, at.Y + e.Y); }
    protected override void OnMouseDown(MouseEventArgs e)
    {
        if (e.Button == MouseButtons.Left) { pressed = true; dragged = false; down = Screen_(e); from = at; Capture = true; }
        else if (e.Button == MouseButtons.Right) Choices(Screen_(e));
    }
    protected override void OnMouseMove(MouseEventArgs e)
    {
        if (!pressed) return;
        var p = Screen_(e); int dx = p.X - down.X, dy = p.Y - down.Y;
        if (!dragged && dx * dx + dy * dy < 36) return;
        if (!dragged) bubble.Vanish(true);
        dragged = true; at = new Point(from.X + dx, from.Y + dy);
        Put((Bitmap)pic.Clone(), at);
    }
    protected override void OnMouseUp(MouseEventArgs e)
    {
        if (!pressed || e.Button != MouseButtons.Left) return;
        pressed = false; Capture = false;
        if (!dragged) { post("{\"do\":\"tap\"}"); return; }
        dragged = false;
        var m = Middle; var s = Screen.FromPoint(m); var a = s.WorkingArea; float k = Layer.Scale(m); int z = (int)(S * k), rim = (int)((S / 2 - R - 10) * k);
        float x = (m.X - z / 2 - a.X + rim) / (float)(a.Width - z + 2 * rim), y = (m.Y - z / 2 - a.Y + rim) / (float)(a.Height - z + 2 * rim);
        fx = Math.Max(0, Math.Min(1, x)); fy = Math.Max(0, Math.Min(1, y)); monitor = s.DeviceName; Draw();
        post(string.Format(System.Globalization.CultureInfo.InvariantCulture, "{{\"do\":\"place\",\"monitor\":{0},\"place\":[{1:0.####},{2:0.####}]}}", Json(s.DeviceName), fx, fy));
    }
    protected override void OnMouseCaptureChanged(EventArgs e) { if (pressed && !Capture) { pressed = dragged = false; Draw(); } }

    public static string Json(string s) { return new System.Web.Script.Serialization.JavaScriptSerializer().Serialize(s); }

    ContextMenuStrip menu;
    void Choices(Point p)
    {
        if (menu != null) menu.Dispose();
        menu = new ContextMenuStrip { Renderer = new Dark(), ForeColor = Color.FromArgb(237, 237, 237), BackColor = Color.FromArgb(26, 26, 26), Font = new Font("Segoe UI", 10f), ShowImageMargin = false, ShowCheckMargin = true };
        Action<string, bool, Action> add = (t, c, f) => { var i = new ToolStripMenuItem(t) { Checked = c, ForeColor = menu.ForeColor, Padding = new Padding(4, 5, 4, 5) }; i.Click += (s, e) => f(); menu.Items.Add(i); };
        add(Busy ? "Stop" : "Speak now    Ctrl+Alt+J", false, () => post("{\"do\":\"tap\"}"));
        add("Type an order", false, () => new Ask(post, this).Show());
        menu.Items.Add(new ToolStripSeparator());
        var all = Screen.AllScreens.OrderBy(s => s.Bounds.X).ThenBy(s => s.Bounds.Y).ToArray();
        for (int i = 0; i < all.Length && all.Length > 1; i++)
        {
            string name = all[i].DeviceName;
            add("Work on the " + (all.Length == 2 ? (i == 0 ? "left" : "right") + " screen" : "screen " + (i + 1) + " from the left"), name == Place.DeviceName, () => post("{\"do\":\"monitor\",\"name\":" + Json(name) + "}"));
        }
        if (own) add("Back to the corner", false, () => post("{\"do\":\"corner\"}"));
        if (all.Length > 1 || own) menu.Items.Add(new ToolStripSeparator());
        add("Listen for \"Hey Jarvis\"", word, () => post("{\"do\":\"word\",\"on\":" + (word ? "false" : "true") + "}"));
        add("Hide the orb until I call", hidden, () => post("{\"do\":\"hidden\",\"on\":" + (hidden ? "false" : "true") + "}"));
        menu.Items.Add(new ToolStripSeparator());
        add("Open VOSA", false, () => window("open"));
        add("Jarvis settings", false, () => window("open settings:jarvis"));
        add("Quit VOSA and Jarvis", false, () => window("quit"));
        if (test) return;
        Native.SetForegroundWindow(Handle);  // else the menu stays open when the user clicks somewhere else
        menu.Show(p);
    }
    public string[] MenuNow() { Choices(Point.Empty); return menu.Items.Cast<ToolStripItem>().Select(i => i.Text).ToArray(); }

    protected override void WndProc(ref Message m)
    {
        if (m.Msg == 0x312) { post("{\"do\":\"tap\"}"); return; }
        if (m.Msg == 0x7E || m.Msg == 0x1A) { base.WndProc(ref m); if (on) { post("{\"do\":\"screens\"}"); Draw(); } return; }  // a monitor came or went, or the taskbar moved
        base.WndProc(ref m);
    }

    protected override void Dispose(bool d) { if (d) { Switch(false); beat.Dispose(); bubble.Dispose(); hand.Dispose(); } base.Dispose(d); }

    class Dark : ToolStripProfessionalRenderer
    {
        public Dark() : base(new Colors()) { RoundedEdges = false; }
        protected override void OnRenderItemCheck(ToolStripItemImageRenderEventArgs e) { using (var b = new SolidBrush(Y)) e.Graphics.FillEllipse(b, e.ImageRectangle.X + 4, e.ImageRectangle.Y + e.ImageRectangle.Height / 2 - 4, 8, 8); }
        class Colors : ProfessionalColorTable
        {
            static Color b = Color.FromArgb(26, 26, 26), l = Color.FromArgb(51, 51, 51), h = Color.FromArgb(42, 42, 42);
            public override Color ToolStripDropDownBackground { get { return b; } } public override Color ImageMarginGradientBegin { get { return b; } } public override Color ImageMarginGradientMiddle { get { return b; } }
            public override Color ImageMarginGradientEnd { get { return b; } } public override Color MenuBorder { get { return l; } } public override Color MenuItemBorder { get { return h; } } public override Color MenuItemSelected { get { return h; } }
            public override Color MenuItemSelectedGradientBegin { get { return h; } } public override Color MenuItemSelectedGradientEnd { get { return h; } } public override Color SeparatorDark { get { return l; } } public override Color SeparatorLight { get { return l; } }
        }
    }
}

// His words beside the orb: what he heard, what he answers, and the buttons when he needs a decision.
class Bubble : Glass
{
    readonly Action<string> post, window; readonly Orb orb; readonly Timer gone = new Timer();
    string heard = "", text = "", id = "", go = ""; List<KeyValuePair<string, string>> buttons = new List<KeyValuePair<string, string>>(); readonly List<RectangleF> spots = new List<RectangleF>();
    int hot = -1; bool over; double until;
    public Bubble(Action<string> post, Action<string> window, Orb orb) : base("Jarvis says", false)
    {
        this.post = post; this.window = window; this.orb = orb; Cursor = Cursors.Hand; gone.Interval = 250;
        gone.Tick += (s, e) => { if (!over && Environment.TickCount / 1000.0 > until) Vanish(); };
    }
    static string Str(IDictionary<string, object> d, string k) { object v; return d.TryGetValue(k, out v) && v != null ? v.ToString() : ""; }

    public void Say(IDictionary<string, object> d)
    {
        heard = Str(d, "heard"); text = Str(d, "text"); id = Str(d, "id"); go = Str(d, "go"); buttons.Clear(); hot = -1;
        object b; if (d.TryGetValue("buttons", out b) && b is IList) foreach (IList x in (IList)b) buttons.Add(new KeyValuePair<string, string>(x[0].ToString(), x[1].ToString()));
        if (heard + text == "") { Vanish(); return; }
        double stay = 0; double.TryParse(Str(d, "stay").Replace(',', '.'), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out stay);
        AccessibleDescription = (heard + " " + text).Trim();
        until = stay > 0 ? Environment.TickCount / 1000.0 + stay : double.MaxValue;
        if (!Visible) Show();
        Draw(); Rise(); gone.Start();
    }
    public void Vanish(bool now = false) { gone.Stop(); if (Visible) { Hide(); over = false; orb.Again(); } }

    void Draw()
    {
        float k = orb.K; int most = (int)(330 * k), pad = (int)(16 * k);
        using (var small = new Font("Segoe UI", 12.5f * k, FontStyle.Regular, GraphicsUnit.Pixel)) using (var big = new Font("Segoe UI", 15f * k, FontStyle.Regular, GraphicsUnit.Pixel)) using (var bold = new Font("Segoe UI Semibold", 13.5f * k, FontStyle.Regular, GraphicsUnit.Pixel))
        using (var probe = new Bitmap(1, 1)) using (var m = Graphics.FromImage(probe)) using (var f = new StringFormat(StringFormat.GenericTypographic) { Trimming = StringTrimming.EllipsisWord })
        {
            m.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
            string h = heard == "" ? "" : "\u201C" + heard + "\u201D";
            var hs = h == "" ? SizeF.Empty : m.MeasureString(h, small, new SizeF(most - 2 * pad, 52 * k), f);
            var ts = text == "" ? SizeF.Empty : m.MeasureString(text, big, new SizeF(most - 2 * pad, 260 * k), f);
            float bh = 34 * k, x = 0, bw = 0; var ws = buttons.Select(b => m.MeasureString(b.Value, bold, 999, f).Width + 28 * k).ToList(); bw = ws.Sum() + Math.Max(0, ws.Count - 1) * 8 * k;
            float w = Math.Min(most, Math.Max(Math.Max(hs.Width, ts.Width), bw) + 2 * pad + 2), gap = h != "" && text != "" ? 7 * k : 0, t = pad * .8f + hs.Height + gap + ts.Height + (buttons.Count > 0 ? 12 * k + bh : 0) + pad * .9f;
            var pic = new Bitmap((int)Math.Ceiling(w) + 2, (int)Math.Ceiling(t) + 2, PixelFormat.Format32bppPArgb);
            spots.Clear();
            using (var g = Graphics.FromImage(pic))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias; g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
                using (var path = Layer.Round(new RectangleF(1, 1, w - 1, t - 1), 14 * k)) { using (var br = new SolidBrush(Color.FromArgb(248, 20, 20, 20))) g.FillPath(br, path); using (var p = new Pen(buttons.Count > 0 ? Color.FromArgb(150, 255, 224, 26) : Color.FromArgb(255, 56, 56, 56), 1.2f)) g.DrawPath(p, path); }
                float y = pad * .8f;
                if (h != "") { using (var br = new SolidBrush(Color.FromArgb(160, 160, 160))) g.DrawString(h, small, br, new RectangleF(pad, y, w - 2 * pad + 2, hs.Height + 2), f); y += hs.Height + gap; }
                if (text != "") { using (var br = new SolidBrush(Color.FromArgb(244, 244, 244))) g.DrawString(text, big, br, new RectangleF(pad, y, w - 2 * pad + 2, ts.Height + 2), f); y += ts.Height; }
                y += 12 * k; x = pad;
                for (int i = 0; i < buttons.Count; i++)
                {
                    var r = new RectangleF(x, y, ws[i], bh); spots.Add(r); bool main = i == buttons.Count - 1 && buttons.Count > 1 || buttons.Count == 1;
                    using (var path = Layer.Round(r, 9 * k)) using (var br = new SolidBrush(main ? (hot == i ? Color.FromArgb(255, 234, 97) : Color.FromArgb(255, 224, 26)) : hot == i ? Color.FromArgb(62, 62, 62) : Color.FromArgb(44, 44, 44))) g.FillPath(br, path);
                    var s = m.MeasureString(buttons[i].Value, bold, 999, f);
                    using (var br = new SolidBrush(main ? Color.FromArgb(13, 13, 13) : Color.FromArgb(237, 237, 237))) g.DrawString(buttons[i].Value, bold, br, x + (ws[i] - s.Width) / 2, y + (bh - s.Height) / 2, f);
                    x += ws[i] + 8 * k;
                }
            }
            var c = orb.Middle; var a = orb.Area; float ring = orb.Ring; int px = c.X > a.X + a.Width / 2 ? (int)(c.X - ring - 14 * k - pic.Width) : (int)(c.X + ring + 14 * k), py = (int)(c.Y + ring - pic.Height);
            if (c.Y < a.Y + a.Height / 3) py = (int)(c.Y - ring);
            px = Math.Max(a.X + 6, Math.Min(a.Right - pic.Width - 6, px)); py = Math.Max(a.Y + 6, Math.Min(a.Bottom - pic.Height - 6, py));
            Put(pic, new Point(px + orb.Off, py));
        }
    }

    public void Press(int i) { if (i < spots.Count) { var r = spots[i]; OnMouseUp(new MouseEventArgs(MouseButtons.Left, 1, (int)(r.X + r.Width / 2), (int)(r.Y + r.Height / 2), 0)); } }
    int Hit(Point p) { for (int i = 0; i < spots.Count; i++) if (spots[i].Contains(p)) return i; return -1; }
    protected override void OnMouseEnter(EventArgs e) { over = true; }
    protected override void OnMouseLeave(EventArgs e) { over = false; if (until != double.MaxValue) until = Math.Max(until, Environment.TickCount / 1000.0 + 1.5); if (hot >= 0) { hot = -1; Draw(); } }
    protected override void OnMouseMove(MouseEventArgs e) { over = true; int h = Hit(e.Location); if (h != hot) { hot = h; Draw(); } }
    protected override void OnMouseUp(MouseEventArgs e)
    {
        int h = Hit(e.Location);
        if (h >= 0)
        {
            string v = buttons[h].Key;
            if (v.StartsWith("open")) { Vanish(); window(v); return; }
            string i = id; Vanish(); post("{\"do\":\"answer\",\"id\":" + Orb.Json(i) + ",\"value\":" + Orb.Json(v) + "}");
        }
        else if (buttons.Count == 0) { Vanish(); if (go != "") window("open " + go); else post("{\"do\":\"hush\"}"); }  // a click on his words: enough
    }
    protected override void Dispose(bool d) { if (d) gone.Dispose(); base.Dispose(d); }
}

// Jarvis's own pointer. It glides to the control that he presses; the real mouse stays where the user left it.
class Hand : Glass
{
    readonly Timer beat = new Timer { Interval = 15 }; PointF here, start, goal; double t0; bool pressed; float k = 1; int off;
    const int S = 76;
    public Hand() : base("Jarvis points", true) { beat.Tick += (s, e) => Step(); }
    static double Now { get { return Environment.TickCount / 1000.0; } }
    public void Go(Point p, Point orb, int off)
    {
        this.off = off; k = Layer.Scale(p);
        if (!Visible) { here = orb; Show(); }
        start = here; goal = p; t0 = Now; pressed = false; if (!Layer.Moves) start = goal; beat.Start(); Step(); Rise();
    }
    public void Vanish(bool now = false) { if (!Visible) return; if (now) { beat.Stop(); Hide(); } else t0 = Math.Min(t0, Now - 1.6); }
    void Step()
    {
        double t = Now - t0; float a = (float)Math.Min(1, t / .26); a = 1 - (1 - a) * (1 - a) * (1 - a);
        here = new PointF(start.X + (goal.X - start.X) * a, start.Y + (goal.Y - start.Y) * a);
        if (t > 2.4) { beat.Stop(); Hide(); return; }
        if (t > .8 && t < 1.9 && pressed) return;  // it rests: nothing to draw
        pressed = t > .7;
        float ring = (float)Math.Max(0, Math.Min(1, (t - .22) / .45)), fade = (float)Math.Max(0, Math.Min(1, (2.4 - t) / .4));
        int s = (int)(S * k); var b = new Bitmap(s, s, PixelFormat.Format32bppPArgb);
        using (var g = Graphics.FromImage(b))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias; g.TranslateTransform(s / 2f, s / 2f); g.ScaleTransform(k, k);
            if (ring > 0 && ring < 1) using (var p = new Pen(Color.FromArgb((int)(230 * (1 - ring)), 255, 224, 26), 3f)) { float r = 6 + 26 * ring; g.DrawEllipse(p, -r, -r, 2 * r, 2 * r); }
            var arrow = new[] { new PointF(0, 0), new PointF(0, 23), new PointF(5.6f, 17.8f), new PointF(9.6f, 26.4f), new PointF(13.6f, 24.6f), new PointF(9.7f, 16.2f), new PointF(17, 16.2f) };
            using (var br = new SolidBrush(Color.FromArgb(255, 224, 26))) g.FillPolygon(br, arrow);
            using (var p = new Pen(Color.FromArgb(13, 13, 13), 1.8f) { LineJoin = LineJoin.Round }) g.DrawPolygon(p, arrow);
        }
        Put(b, new Point((int)here.X - s / 2 + off, (int)here.Y - s / 2), (byte)(255 * fade));
    }
    protected override void Dispose(bool d) { if (d) beat.Dispose(); base.Dispose(d); }
}

// A line to type an order, for rooms where nobody should speak.
class Ask : Form
{
    public Ask(Action<string> post, Orb orb)
    {
        float k = orb.K; Text = "Order for Jarvis"; FormBorderStyle = FormBorderStyle.None; ShowInTaskbar = false; TopMost = true; StartPosition = FormStartPosition.Manual; BackColor = Color.FromArgb(255, 224, 26); AutoScaleMode = AutoScaleMode.None;
        Size = new Size((int)(360 * k), (int)(46 * k)); var c = orb.Middle; var a = orb.Area;
        Location = new Point(Math.Max(a.X + 6, Math.Min(a.Right - Width - 6, c.X > a.X + a.Width / 2 ? (int)(c.X - orb.Ring - 14 * k - Width) : (int)(c.X + orb.Ring + 14 * k))), Math.Max(a.Y + 6, Math.Min(a.Bottom - Height - 6, c.Y - Height / 2)));
        var back = new Panel { BackColor = Color.FromArgb(20, 20, 20), Bounds = new Rectangle(1, 1, Width - 2, Height - 2) };
        var t = new TextBox { BorderStyle = BorderStyle.None, BackColor = back.BackColor, ForeColor = Color.White, Font = new Font("Segoe UI", 16f * k, FontStyle.Regular, GraphicsUnit.Pixel), Width = Width - (int)(32 * k), AccessibleName = "Order for Jarvis", MaxLength = 600 };
        t.Location = new Point((int)(15 * k), (Height - t.Height) / 2 - 1); back.Controls.Add(t); Controls.Add(back);
        t.KeyDown += (s, e) => { if (e.KeyCode == Keys.Escape) Close(); if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; if (t.Text.Trim() != "") post("{\"do\":\"order\",\"text\":" + Orb.Json(t.Text.Trim()) + "}"); Close(); } };
        Deactivate += (s, e) => { if (!IsDisposed) BeginInvoke((Action)Close); };
        Shown += (s, e) => { Activate(); Native.SetForegroundWindow(Handle); t.Focus(); };
    }
}
