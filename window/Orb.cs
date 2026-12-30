// Jarvis on the screen: the orb in the corner, the bubble with his words, and the pointer that shows where he clicks.
// The orb is the hologram of Film.cs, and Soul.cs makes it live. Its colour tells what he does: gold waits for his name (or speaks, then it swings with his voice), teal hears you, orange works, grey has the microphone closed, red has none.
// While he waits he needs about 15 pictures a second, more only while he looks around; behind a game or hidden nothing is drawn.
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

    [StructLayout(LayoutKind.Sequential)] struct HEAD { public int Size, W, H; public short Planes, Bits; public int Kind, Bytes, X, Y, Used, Important; }
    [DllImport("gdi32.dll")] static extern IntPtr CreateDIBSection(IntPtr dc, ref HEAD h, uint use, out IntPtr bits, IntPtr section, uint at);

    // Pixels that stay in one place in memory: the orb writes into them and shows them, without a new picture each time.
    public class Sheet : IDisposable
    {
        IntPtr dc, bmp, old, bits; public readonly int N;
        public Sheet(int n)
        {
            N = n; var h = new HEAD { Size = 40, W = n, H = -n, Planes = 1, Bits = 32 };
            dc = CreateCompatibleDC(IntPtr.Zero); bmp = CreateDIBSection(dc, ref h, 0, out bits, IntPtr.Zero, 0); old = SelectObject(dc, bmp);
        }
        public void Show(IntPtr window, int[] pixels, Point at, byte alpha)
        {
            Marshal.Copy(pixels, 0, bits, N * N);
            PT p = new PT { X = at.X, Y = at.Y }, s = new PT { X = N, Y = N }, o = new PT(); var f = new BLEND { Op = 0, Alpha = alpha, Format = 1 };
            UpdateLayeredWindow(window, IntPtr.Zero, ref p, ref s, dc, ref o, 0, ref f, 2);
        }
        public void Dispose() { if (dc == IntPtr.Zero) return; SelectObject(dc, old); DeleteObject(bmp); DeleteDC(dc); dc = IntPtr.Zero; }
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
    public virtual void Save(string f) { if (pic != null) pic.Save(f, ImageFormat.Png); }
    public void Rise() { Layer.SetWindowPos(Handle, new IntPtr(-1), 0, 0, 0, 0, 0x13); }
}

class Orb : Glass
{
    const int R = 53;  // radius of the outer ring, in units of a 96-dpi screen; the picture is a bit bigger for the glow and the loose pieces
    const int S = 136;
    static readonly Color Y = Color.FromArgb(255, 224, 26);
    static Color C(int h) { return Color.FromArgb(h >> 16 & 255, h >> 8 & 255, h & 255); }
    static readonly int[] Gold = Film.Table(C(0x763404), C(0xE6921C), C(0xFFCE5C), C(0xFFF9DA)), Teal = Film.Table(C(0x04484C), C(0x14A8A2), C(0x66E8DC), C(0xE4FFFA)), Orange = Film.Table(C(0x7E2600), C(0xFF6A10), C(0xFFAA5C), C(0xFFF2DC)),
        Red = Film.Table(C(0x641010), C(0xE84038), C(0xFF9088), C(0xFFE8E4)), Grey = Film.Table(C(0x33363A), C(0x83888E), C(0xBFC4C8), C(0xF2F4F6));
    readonly Film film = new Film(); readonly Soul soul; Layer.Sheet sheet; readonly int[] tint = (int[])Gold.Clone();
    readonly Action<string> post;       // JSON for the server
    readonly Action<string> window;     // "open <chat>" or "quit"
    readonly bool test; readonly int off;  // the self-tests keep everything outside the screens
    readonly Timer beat = new Timer { Interval = 33 };
    readonly Bubble bubble; readonly Hand hand;
    readonly Layer.WinEvent seen; IntPtr hook;
    string state = "idle", monitor = ""; bool on, word, hidden, covered; float[] spoken; double spokenAt;
    float level, shown, bright, speed, data, grown, scale = 1, mixed = 1; int[] from_, to_ = Gold; double last; bool leaving;
    float fx = 1, fy = 1; bool own;     // place on the monitor as shares of its free area; own: the user put it there
    Point down; bool pressed, dragged; Point from;
    Point mouse; double mouseMoved = -9; float[] mouseSaid;
    public int Frames;

    public Orb(Action<string> post, Action<string> window, bool test) : base("Jarvis", false)
    {
        this.post = post; this.window = window; this.test = test; off = test && Environment.GetEnvironmentVariable("VOSA_ORB_SEEN") == null ? -20000 : 0;
        AccessibleDescription = "Click to speak, right-click for the menu";
        soul = new Soul(test ? 5 : Environment.TickCount); bubble = new Bubble(post, window, this); hand = new Hand();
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
        if (d.ContainsKey("moves")) Layer.Moves = Get(d, "moves", true);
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
        if (d.ContainsKey("point")) { var p = d["point"] as IList; var z = d.ContainsKey("size") ? d["size"] as IList : null; if (p != null) hand.Go(new Point(Convert.ToInt32(p[0]), Convert.ToInt32(p[1])), z == null ? Size.Empty : new Size(Convert.ToInt32(z[0]), Convert.ToInt32(z[1])), Get(d, "what", ""), Middle, off); }
        if (test && d.ContainsKey("mouse")) { var p = d["mouse"] as IList; mouseSaid = p == null ? null : p.Cast<object>().Select(Convert.ToSingle).ToArray(); }
        if (test && d.ContainsKey("press")) bubble.Press(Get(d, "press", 0));
        if (d.ContainsKey("shot")) { string f = Get(d, "shot", ""); Save(f + "-orb.png"); bubble.Save(f + "-bubble.png"); hand.Save(f + "-hand.png"); System.IO.File.WriteAllText(f + "-soul.json", string.Format(System.Globalization.CultureInfo.InvariantCulture, "{{\"x\":{0:0.###},\"y\":{1:0.###},\"near\":{2:0.###},\"pupil\":{3:0.###},\"lid\":{4:0.###},\"size\":{5:0.####}}}", soul.X, soul.Y, soul.Near, soul.Pupil, soul.Lid, soul.Size)); System.IO.File.WriteAllText(f + ".txt", Frames.ToString()); }
        Draw(); Wake();
    }

    static string Words(string s) { return s == "hear" ? "Listening" : s == "think" ? "Thinking" : s == "work" ? "Working" : s == "speak" ? "Speaking" : s == "ask" ? "Waiting for your answer" : s == "deaf" ? "The microphone is not available" : "Waiting for Hey Jarvis"; }

    void Switch(bool v)
    {
        if (v == on) return;
        on = v;
        if (v)
        {
            if (leaving) Gone();
            grown = 0; bright = 0; last = Now; Show(); hook = Layer.SetWinEventHook(3, 3, IntPtr.Zero, seen, 0, 0, 0);
            if (!test) Layer.RegisterHotKey(Handle, 1, 0x4003, 0x4A);  // Ctrl+Alt+J
        }
        else
        {
            if (hook != IntPtr.Zero) Layer.UnhookWinEvent(hook); hook = IntPtr.Zero;
            Layer.UnregisterHotKey(Handle, 1); bubble.Vanish(true); hand.Vanish(true);
            leaving = Layer.Moves && !IsDisposed && grown > 0; if (leaving) { last = Now; beat.Interval = 33; beat.Start(); } else Gone();
        }
    }
    void Gone() { leaving = false; beat.Stop(); Hide(); }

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
    bool Away { get { return (hidden || covered) && !Busy && !pressed && !bubble.Visible; } }
    int[] Tint { get { return state == "deaf" ? Red : state == "hear" ? Teal : state == "think" || state == "work" ? Orange : !word && !Busy ? Grey : Gold; } }

    // Where the mouse is, seen from him, in widths of his picture; null when it has been still for a while.
    float[] Mouse(double t)
    {
        if (test) return mouseSaid;
        var c = Cursor.Position; if (c != mouse) { mouse = c; mouseMoved = t; }
        return t - mouseMoved > 4 ? null : Way(c);
    }
    float[] Way(Point p) { var m = Middle; float w = S * scale; return new[] { (p.X - m.X) / w, (p.Y - m.Y) / w }; }
    // What he looks at while he works or asks: his own pointer, or his words.
    float[] Spot { get { if (hand.Visible) return Way(hand.Goal); if (state == "ask" && bubble.Visible) return Way(new Point(bubble.At.X - off + bubble.Pic.Width / 2, bubble.At.Y + bubble.Pic.Height / 2)); return null; } }

    // 30 pictures a second while he does something or looks around, about 15 while he waits, none when nobody can see him or he has to stand still.
    void Wake()
    {
        bool settled = grown >= 1 && mixed >= 1; int want = !settled || Busy && Layer.Moves ? 33 : Layer.Moves && !Away && state != "deaf" && word ? soul.Lively ? 33 : soul.Awake < .8f ? 110 : 66 : 0;
        if (want == 0) { beat.Stop(); return; }
        if (beat.Interval != want) beat.Interval = want;
        if (!beat.Enabled) { last = Now; beat.Start(); }
    }

    public void Again() { if (on) { Draw(); Wake(); } }

    void Draw()
    {
        if (!on && !leaving) return;
        double t = Now; float dt = (float)Math.Min(.15, Math.Max(0, t - last)); last = t; Frames++;
        bool moves = Layer.Moves; float want = state == "hear" ? level : 0;
        if (state == "speak" && spoken != null && spoken.Length > 0) { int i = (int)((t - spokenAt) * 15); want = i >= 0 && i < spoken.Length ? Math.Min(1, spoken[i] * 5) : 0; }
        shown += (want - shown) * Math.Min(1, dt * (want > shown ? 22 : 9));
        grown = leaving ? Math.Max(0, grown - dt * 3) : moves ? Math.Min(1, grown + dt * 1.5f) : 1;
        if (leaving && grown <= 0) { Gone(); return; }
        if (to_ != Tint) { from_ = (int[])tint.Clone(); to_ = Tint; mixed = 0; }
        if (mixed < 1)
        {
            mixed = moves ? Math.Min(1, mixed + dt * 4) : 1;
            for (int i = 0; i < 256; i++) { int a = from_ == null ? to_[i] : from_[i], b = to_[i], c = 0; for (int k = 0; k < 24; k += 8) c |= (int)((a >> k & 255) + ((b >> k & 255) - (a >> k & 255)) * mixed) << k; tint[i] = c; }
        }
        bool works = state == "think" || state == "work"; float near = moves ? Math.Min(1, dt * 5) : 1;
        bright += ((state == "ask" ? .95f + .25f * (float)Math.Sin(t * 4.5) : state == "speak" ? 1.05f : Busy ? 1f : state == "deaf" || !word ? .55f : .66f) - bright) * near;
        speed += ((works ? state == "think" ? 5.5f : 4.2f : state == "speak" ? 1.3f + 2.4f * shown : state == "hear" ? .9f : state == "ask" ? .5f : .28f) - speed) * near;
        data += ((works ? 1 : 0) - data) * near;
        var p = pressed && dragged ? at : Corner(); int s = (int)(S * scale); at = p;
        if (moves) { film.Step(dt, speed); soul.Step(dt, state, shown, Away ? null : Mouse(t), Spot); }
        if (sheet == null || sheet.N != s) { if (sheet != null) sheet.Dispose(); sheet = new Layer.Sheet(s); }
        film.Draw(s, bright, shown, data, tint, .8f, soul, 1 - (1 - grown) * (1 - grown));
        if (IsHandleCreated) sheet.Show(Handle, film.Pixels, p, Away && !leaving ? (byte)0 : (byte)255);
        if (beat.Enabled && !leaving) Wake();
    }
    public override void Save(string f) { if (film.Pixels.Length > 0) using (var b = film.Picture()) b.Save(f, ImageFormat.Png); }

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
        Draw();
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
        add("Switch Jarvis off", false, () => post("{\"do\":\"on\",\"on\":false}"));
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

    protected override void Dispose(bool d) { if (d) { Switch(false); beat.Dispose(); if (sheet != null) sheet.Dispose(); bubble.Dispose(); hand.Dispose(); } base.Dispose(d); }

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

// Jarvis's own pointer. It glides to the control that he presses, a frame snaps shut around it, and a few words say what he does; the real mouse stays where the user left it.
class Hand : Glass
{
    readonly Timer beat = new Timer { Interval = 15 }; readonly Mark mark = new Mark(); PointF here, start, goal; double t0; bool pressed; float k = 1; int off; Size size; string what = "";
    const int S = 76; public static readonly Color Ink = Color.FromArgb(255, 122, 28);
    public Hand() : base("Jarvis points", true) { beat.Tick += (s, e) => Step(); }
    static double Now { get { return Environment.TickCount / 1000.0; } }
    public Point Goal { get { return new Point((int)goal.X, (int)goal.Y); } }
    public void Go(Point p, Size size, string what, Point orb, int off)
    {
        this.off = off; this.size = size; this.what = what; k = Layer.Scale(p);
        if (!Visible) { here = orb; Show(); }
        start = here; goal = p; t0 = Now; pressed = false; if (!Layer.Moves) start = goal; beat.Start(); Step(); Rise();
    }
    public void Vanish(bool now = false) { if (!Visible) return; if (now) End(); else t0 = Math.Min(t0, Now - 1.6); }
    void End() { beat.Stop(); Hide(); mark.Hide(); }
    void Step()
    {
        double t = Now - t0; float a = (float)Math.Min(1, t / .26); a = 1 - (1 - a) * (1 - a) * (1 - a);
        // it does not go straight: a hand moves in a light curve
        float dx = goal.X - start.X, dy = goal.Y - start.Y, bow = (float)Math.Sin(a * Math.PI) * .07f; here = new PointF(start.X + dx * a - dy * bow, start.Y + dy * a + dx * bow);
        if (t > 2.4) { End(); return; }
        if (t > .8 && t < 1.9 && pressed) return;  // it rests: nothing to draw
        pressed = t > .7;
        float ring = (float)Math.Max(0, Math.Min(1, (t - .22) / .45)), fade = (float)Math.Max(0, Math.Min(1, (2.4 - t) / .4));
        mark.Put(Goal, size, what, Layer.Moves ? (float)Math.Max(0, Math.Min(1, (t - .10) / .24)) : 1, ring, fade, k, off);
        int s = (int)(S * k); var b = new Bitmap(s, s, PixelFormat.Format32bppPArgb);
        using (var g = Graphics.FromImage(b))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias; g.TranslateTransform(s / 2f, s / 2f); g.ScaleTransform(k, k);
            if (ring > 0 && ring < 1) using (var p = new Pen(Color.FromArgb((int)(230 * (1 - ring)), Ink), 2.5f)) { float r = 5 + 24 * ring; g.DrawEllipse(p, -r, -r, 2 * r, 2 * r); }
            float push = ring > 0 && ring < .5f ? 1 - .14f * (float)Math.Sin(ring * 2 * Math.PI) : 1; g.ScaleTransform(push, push);  // it presses
            var arrow = new[] { new PointF(0, 0), new PointF(7.6f, 25), new PointF(12.4f, 14.2f), new PointF(23.4f, 10.4f) };
            using (var p = new Pen(Color.FromArgb(46, Ink), 8) { LineJoin = LineJoin.Round }) g.DrawPolygon(p, arrow);
            using (var br = new SolidBrush(Ink)) g.FillPolygon(br, arrow);
            using (var p = new Pen(Color.FromArgb(13, 13, 13), 1.8f) { LineJoin = LineJoin.Round }) g.DrawPolygon(p, arrow);
        }
        Put(b, new Point((int)here.X - s / 2 + off, (int)here.Y - s / 2), (byte)(255 * fade));
    }
    public override void Save(string f) { base.Save(f); mark.Save(f.Replace("-hand", "-mark")); }
    protected override void Dispose(bool d) { if (d) { beat.Dispose(); mark.Dispose(); } base.Dispose(d); }

    // The frame around what he presses, and his few words below it.
    class Mark : Glass
    {
        float drawn = -1; string said; Point spot;
        public Mark() : base("Jarvis marks", true) { }
        public void Put(Point middle, Size size, string what, float shut, float ring, float fade, float k, int off)
        {
            if (shut <= 0) { if (Visible) Hide(); drawn = -1; return; }
            float flash = ring > 0 && ring < 1 ? 1 - ring : 0, now = shut + flash; bool same = Visible && now == drawn && said == what && spot == middle;
            if (same) { Fade((byte)(255 * fade)); return; }
            drawn = now; said = what; spot = middle;
            bool known = size.Width > 3 && size.Height > 3 && size.Width < 620 * k && size.Height < 260 * k; float w = known ? size.Width : 40 * k, h = known ? size.Height : 30 * k;
            float x = shut - 1, snap = 1 + 2.7f * x * x * x + 1.7f * x * x, far = (4 + 20 * (1 - snap)) * k, rim = 30 * k;  // it closes a little too far and springs back
            using (var font = new Font("Segoe UI Semibold", 12.5f * k, FontStyle.Regular, GraphicsUnit.Pixel)) using (var f = new StringFormat(StringFormat.GenericTypographic) { Trimming = StringTrimming.EllipsisCharacter, FormatFlags = StringFormatFlags.NoWrap })
            {
                SizeF ts = SizeF.Empty; if (what != "") using (var probe = new Bitmap(1, 1)) using (var m = Graphics.FromImage(probe)) { m.TextRenderingHint = TextRenderingHint.AntiAliasGridFit; ts = m.MeasureString(what, font, new SizeF(280 * k, 40 * k), f); }
                float tag = what == "" ? 0 : ts.Width + 23 * k, high = what == "" ? 0 : 26 * k; var area = System.Windows.Forms.Screen.FromPoint(middle).WorkingArea; bool above = middle.Y + h / 2 + 12 * k + high > area.Bottom;
                int W = (int)Math.Ceiling(Math.Max(w + 2 * rim, rim + tag + 4 * k)), H = (int)Math.Ceiling(h + 2 * rim + high + 8 * k); float top = above ? high + 8 * k + rim : rim; var b = new Bitmap(W, H, PixelFormat.Format32bppPArgb);
                using (var g = Graphics.FromImage(b))
                {
                    g.SmoothingMode = SmoothingMode.AntiAlias; g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit; int alpha = (int)(255 * Math.Min(1, shut * 1.5f));
                    float l = rim - far, t = top - far, r = rim + w + far, u = top + h + far, e = Math.Min(13 * k, Math.Min(r - l, u - t) * .34f);
                    if (flash > 0) using (var br = new SolidBrush(Color.FromArgb((int)(46 * flash), Ink))) g.FillRectangle(br, l, t, r - l, u - t);
                    foreach (int pass in new[] { 0, 1 }) using (var p = new Pen(pass == 0 ? Color.FromArgb(alpha / 5, Ink) : Color.FromArgb(alpha, Ink), (pass == 0 ? 6 : 2.2f) * k) { LineJoin = LineJoin.Round, StartCap = LineCap.Round, EndCap = LineCap.Round })
                    {
                        g.DrawLines(p, new[] { new PointF(l, t + e), new PointF(l, t), new PointF(l + e, t) }); g.DrawLines(p, new[] { new PointF(r - e, t), new PointF(r, t), new PointF(r, t + e) });
                        g.DrawLines(p, new[] { new PointF(r, u - e), new PointF(r, u), new PointF(r - e, u) }); g.DrawLines(p, new[] { new PointF(l + e, u), new PointF(l, u), new PointF(l, u - e) });
                    }
                    if (what != "")
                    {
                        float ty = above ? 2 * k : top + h + 12 * k; var box = new RectangleF(rim - 4 * k, ty, tag, high);
                        using (var path = Layer.Round(box, 7 * k)) using (var br = new SolidBrush(Color.FromArgb(alpha * 240 / 255, 20, 20, 20))) g.FillPath(br, path);
                        using (var br = new SolidBrush(Color.FromArgb(alpha, Ink))) g.FillRectangle(br, box.X + 7 * k, ty + 6.5f * k, 2.6f * k, high - 13 * k);
                        using (var br = new SolidBrush(Color.FromArgb(alpha, 240, 240, 240))) g.DrawString(what, font, br, new RectangleF(box.X + 15 * k, ty + (high - ts.Height) / 2, ts.Width + 3 * k, ts.Height + 2), f);
                    }
                }
                if (!Visible) { Show(); Rise(); }
                Put(b, new Point((int)(middle.X - w / 2 - rim) + off, (int)(middle.Y - h / 2 - top)), (byte)(255 * fade));
            }
        }
    }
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
