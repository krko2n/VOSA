// VOSA.exe --progress: a small window that shows how a self-test run is going. It only reads run\tests-*.json.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Linq;
using System.Web.Script.Serialization;
using System.Windows.Forms;

class Progress : Form
{
    class Row { public string Name, State, Note; public double Seconds, Usual; }
    readonly string run;
    readonly Timer clock = new Timer { Interval = 1000 };
    readonly Font big = new Font("Segoe UI Semibold", 15f), text = new Font("Segoe UI", 9.5f), bold = new Font("Segoe UI Semibold", 9.5f), small = new Font("Segoe UI", 8.5f);
    static readonly Color Bg = Color.FromArgb(13, 13, 13), Raise = Color.FromArgb(26, 26, 26), Line = Color.FromArgb(34, 34, 34), Hi = Color.White, Text1 = Color.FromArgb(237, 237, 237), Text3 = Color.FromArgb(140, 140, 140),
        Yellow = Color.FromArgb(255, 224, 26), Green = Color.FromArgb(95, 211, 141), Red = Color.FromArgb(255, 107, 97);
    List<Row> rows = new List<Row>();
    double started, ended; bool gone; int top; bool follow = true;

    public Progress(string root)
    {
        run = Path.Combine(root, "run");
        Text = "VOSA self-test"; BackColor = Bg; DoubleBuffered = true; AutoScaleMode = AutoScaleMode.Dpi;
        var area = Screen.PrimaryScreen.WorkingArea;
        ClientSize = new Size(480, Math.Min(660, area.Height - 80)); MinimumSize = new Size(380, 320);
        StartPosition = FormStartPosition.Manual; Location = new Point(area.Right - Width - 16, area.Bottom - Height - 16);
        if (Environment.GetEnvironmentVariable("VOSA_BOARD_TEST") != null) { Location = new Point(-4000, 60); ShowInTaskbar = false; }
        try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        clock.Tick += (s, e) => { Read(); Invalidate(); };
        MouseWheel += (s, e) => { follow = false; top = Math.Max(0, top - Math.Sign(e.Delta) * 3); Invalidate(); };
        DoubleClick += (s, e) => { follow = true; Invalidate(); };
        Resize += (s, e) => Invalidate();
        Read(); clock.Start();
    }

    protected override bool ShowWithoutActivation { get { return true; } }
    protected override void OnHandleCreated(EventArgs e) { base.OnHandleCreated(e); int on = 1; Native.DwmSetWindowAttribute(Handle, 20, ref on, 4); }

    static double Num(Dictionary<string, object> d, string k) { object v; return d.TryGetValue(k, out v) && v != null ? Convert.ToDouble(v) : 0; }
    static string Str(Dictionary<string, object> d, string k) { object v; return d.TryGetValue(k, out v) && v != null ? v.ToString() : ""; }

    void Read()
    {
        var all = new List<Row>(); double from = double.MaxValue, to = 0; bool open = false, alive = false;
        try
        {
            foreach (var f in Directory.GetFiles(run, "tests-*.json").OrderBy(x => x))
            {
                var d = new JavaScriptSerializer { MaxJsonLength = 8000000 }.Deserialize<Dictionary<string, object>>(File.ReadAllText(f));
                from = Math.Min(from, Num(d, "started")); if (Num(d, "ended") > 0) to = Math.Max(to, Num(d, "ended")); else open = true;
                if (Num(d, "ended") == 0) try { alive |= !System.Diagnostics.Process.GetProcessById((int)Num(d, "pid")).HasExited; } catch (ArgumentException) { }
                foreach (Dictionary<string, object> t in (System.Collections.IEnumerable)d["tests"])
                    all.Add(new Row { Name = Str(t, "name"), State = Str(t, "state"), Note = Str(t, "note"), Seconds = Num(t, "seconds"), Usual = Num(t, "usual") });
            }
        }
        catch (Exception) { return; }  // it is being written right now: the next second is fine
        if (all.Count == 0) return;
        rows = all; started = from; ended = open ? 0 : to; gone = open && !alive;
    }

    static string Span(double s) { return s < 90 ? Math.Round(s) + " s" : s < 5400 ? Math.Round(s / 60) + " min" : Math.Floor(s / 3600) + " h " + Math.Round(s % 3600 / 60) + " min"; }

    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias; float k = g.DpiX / 96f; int w = ClientSize.Width, pad = (int)(20 * k), y = (int)(18 * k);
        int good = rows.Count(r => r.State == "pass"), bad = rows.Count(r => r.State == "fail"), done = good + bad, n = Math.Max(1, rows.Count);
        double now = (DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalSeconds;
        string head = rows.Count == 0 ? "No self-test is running" : ended > 0 ? (bad == 0 ? "All " + good + " tests passed" : bad + " of " + n + " tests failed") : gone ? "The run was stopped" : "Testing VOSA, " + done + " of " + n;
        TextRenderer.DrawText(g, head, big, new Point(pad - 3, y), Hi); y += (int)(32 * k);
        double left = rows.Where(r => r.State == "wait").Sum(r => r.Usual) + rows.Where(r => r.State == "now").Sum(r => Math.Max(5, r.Usual - r.Seconds));
        string sub = rows.Count == 0 ? "Start one with: vosa.cmd test quick" : ended > 0 ? "It took " + Span(ended - started) + "." : gone ? done + " of " + n + " were done." : Span(now - started) + " so far" + (left > 0 ? ", about " + Span(left) + " left" : "") + (bad > 0 ? ", " + bad + " failed" : ", none failed");
        TextRenderer.DrawText(g, sub, text, new Point(pad - 2, y), bad > 0 ? Red : Text3); y += (int)(28 * k);
        using (var b = new SolidBrush(Line)) g.FillRectangle(b, pad, y, w - 2 * pad, 4 * k);
        using (var b = new SolidBrush(bad > 0 ? Red : ended > 0 ? Green : Yellow)) g.FillRectangle(b, pad, y, (w - 2 * pad) * (float)done / n, 4 * k);
        y += (int)(18 * k);
        int h = (int)(26 * k), fit = Math.Max(1, (ClientSize.Height - y - (int)(10 * k)) / h), at = rows.FindIndex(r => r.State == "now");
        if (follow) top = at < 0 ? (ended > 0 && bad > 0 ? Math.Max(0, rows.FindIndex(r => r.State == "fail") - 2) : Math.Max(0, done - fit + 1)) : Math.Max(0, at - fit * 2 / 3);
        top = Math.Max(0, Math.Min(top, rows.Count - fit));
        for (int i = top; i < Math.Min(rows.Count, top + fit); i++, y += h)
        {
            var r = rows[i]; int cx = pad + (int)(7 * k), cy = y + h / 2;
            if (r.State == "now") using (var b = new SolidBrush(Raise)) g.FillRectangle(b, pad - 8 * k, y, w - 2 * pad + 16 * k, h);
            if (r.State == "pass") using (var p = new Pen(Green, 1.8f * k)) g.DrawLines(p, new[] { new PointF(cx - 5 * k, cy), new PointF(cx - 1.5f * k, cy + 3.5f * k), new PointF(cx + 5 * k, cy - 4 * k) });
            else if (r.State == "fail") using (var p = new Pen(Red, 1.8f * k)) { g.DrawLine(p, cx - 4 * k, cy - 4 * k, cx + 4 * k, cy + 4 * k); g.DrawLine(p, cx + 4 * k, cy - 4 * k, cx - 4 * k, cy + 4 * k); }
            else if (r.State == "now") using (var b = new SolidBrush(Yellow)) g.FillEllipse(b, cx - 4 * k, cy - 4 * k, 8 * k, 8 * k);
            else using (var p = new Pen(Color.FromArgb(70, 70, 70), 1.4f * k)) g.DrawEllipse(p, cx - 4 * k, cy - 4 * k, 8 * k, 8 * k);
            string t = r.State == "wait" ? (r.Usual > 0 ? "about " + Span(r.Usual) : "") : Span(r.Seconds); int tw = TextRenderer.MeasureText(t, small).Width, x = pad + (int)(24 * k), nw = TextRenderer.MeasureText(r.Name, bold).Width;
            TextRenderer.DrawText(g, r.Name, r.State == "wait" ? text : bold, new Point(x, y + (int)(4 * k)), r.State == "wait" ? Text3 : r.State == "fail" ? Red : Text1);
            TextRenderer.DrawText(g, t, small, new Point(w - pad - tw, y + (int)(5 * k)), Text3);
            if (r.Note != "") TextRenderer.DrawText(g, r.Note, small, new Rectangle(x + nw + (int)(6 * k), y + (int)(5 * k), Math.Max(0, w - pad - tw - x - nw - (int)(14 * k)), h), Text3, TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
        }
    }
}
