// The hologram: Jarvis as in Avengers: Age of Ultron. A heart, shells and rings of short dashes that turn against each other, and data that runs between them.
// It is about 900 small lines in space, added up as light in one array of numbers; the colour comes last, from a table for each state. No graphics card, no pictures, under 200 KB.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;

class Film
{
    struct Dash { public int Group; public float X0, Y0, Z0, X1, Y1, Z1, Light; public byte Phase; }
    class Group { public float Cx, Cy, Speed, Axis, Tip; public double Turn; public float Lean; public float A, B, C, D, E, F, G, H, I; }  // Axis 0: turns like a disc, 1: turns like a globe

    readonly List<Dash> dashes = new List<Dash>();
    readonly Group[] groups =
    {
        new Group { Cx = -.030f, Cy = -.010f, Speed = -.55f, Tip = .30f },              // 0 the broken outer ring with its spokes
        new Group { Cx = .026f, Cy = .010f, Speed = .34f, Tip = .20f },                 // 1 the thick ring
        new Group { Cx = .026f, Cy = .010f, Speed = .8f, Axis = 1 },        // 2 lines of data on a globe
        new Group { Cx = .020f, Cy = .012f, Speed = -.62f, Axis = 1, Lean = .42f },  // 3 the ribbon
        new Group { Cx = .030f, Cy = .020f, Speed = -.9f, Tip = .5f },                 // 4 the arc above the heart
        new Group { Cx = .022f, Cy = .018f, Speed = 2.2f, Tip = .45f },                 // 5 the heart
        new Group { Cx = .022f, Cy = .018f, Speed = 0 },                    // 6 its light, which stands still
    };
    readonly float[] flick = new float[256];
    int n, q; float[] light, small, blur, dark; public int[] Pixels = new int[0];
    double clock;

    public Film()
    {
        var r = new Random(7);
        for (int i = 0; i < 256; i++) flick[i] = (float)Math.Pow(r.NextDouble(), 1.6);
        Func<double, double, double> any = (a, b) => a + (b - a) * r.NextDouble();
        var wave = new double[24]; for (int i = 0; i < 24; i++) wave[i] = Math.Pow(r.NextDouble(), 1.5);
        Func<double, double> lump = a => { double v = ((a % 360) + 360) % 360 / 15; int k = (int)v; v -= k; return .30 + 1.15 * (wave[k] * (1 - v) + wave[(k + 1) % 24] * v); };  // bright and dark stretches of a ring
        Action<int, double, double, double, double, double> arc = (g, radius, from, to, b, step) =>  // a line along a ring, in pieces, so that it is broken and shimmers
        {
            for (double a = from; a < to; a += step) if (r.NextDouble() > .10) Flat(g, radius + any(-.0012, .0012), a, radius + any(-.0012, .0012), Math.Min(to, a + step), b * (.35 + 1.5 * Math.Pow(r.NextDouble(), 2)), r);
        };
        Action<int, int, double, double, double, double, double, double, double> dust = (g, many, from, to, near, far, shortest, longest, b) =>  // many short pieces in a part of a ring
        {
            for (int i = 0; i < many; i++) { double a = any(from, to), d = any(near, far); Flat(g, d, a, d + any(-.004, .004), a + any(shortest, longest), b * (.25 + 1.5 * Math.Pow(r.NextDouble(), 2.2)) * lump(a + g * 77), r); }
        };
        // ---------- 0: outer ring. Angles in degrees, 0 is right, 90 is down
        arc(0, .374, 106, 208, .80, 3); arc(0, .361, 116, 186, .42, 3.5); arc(0, .377, 214, 268, .60, 3); arc(0, .349, 222, 300, .40, 3.5); arc(0, .384, 318, 338, .45, 3);
        for (int i = 0; i < 12; i++) { double a = 110 + i * 8.2 + any(-2, 2), e = any(.350, .376); for (double d = any(.296, .315); d < e; d += .017) Flat(0, d, a, Math.Min(e, d + .017), a + any(-.4, .4), any(.35, 1.05), r); if (i % 2 == 0) Flat(0, .318, a + 2.4, any(.34, .362), a + 2.2, .38, r); }
        for (int i = 0; i < 20; i++) { double a = 258 + i * 1.75, low = any(.292, .33); Flat(0, low, a, low + any(.03, .075), a + any(-.6, .6), any(.18, .62), r); }     // the bundle on top
        dust(0, 30, 256, 296, .36, .428, 1.5, 5, .50); arc(0, .420, 262, 284, .42, 2.5);
        for (int i = 0; i < 6; i++) { double a = 98 + i * 2.1; Flat(0, .33, a, any(.385, .438), a, any(.4, .8), r); }                          // the block that hangs out below
        arc(0, .434, 98, 109, .75, 2); arc(0, .398, 98, 109, .6, 2); dust(0, 14, 96, 126, .33, .42, 1, 3, .7);
        dust(0, 58, -30, 32, .338, .432, 1, 3.2, .62); dust(0, 54, 150, 232, .326, .396, 1, 4, .60); dust(0, 46, 196, 262, .30, .36, 1.5, 5, .62); dust(0, 20, 296, 330, .32, .39, 1, 4, .5);
        // ---------- 1: the thick, ragged ring
        for (int i = 0; i < 520; i++)
        {
            double a = any(0, 360), wide = .6 + .5 * lump(a + 40), d = .297 + (any(-1, 1) + any(-1, 1)) * .0165 * wide;
            Flat(1, d, a, d + any(-.0045, .0045), a + any(.9, 4.2), (.16 + 1.05 * Math.Pow(r.NextDouble(), 2.4)) * lump(a), r);
        }
        double wob = .274; for (double a = 90; a < 268; a += 2.6) { double next = .272 + any(-.0065, .0065); Flat(1, wob, a, next, a + 2.6, any(.2, .85), r); wob = next; }
        arc(1, .314, 296, 445, .55, 3); arc(1, .287, 10, 110, .46, 3); arc(1, .322, 96, 136, .55, 3); arc(1, .306, 150, 250, .45, 3);
        for (int i = 0; i < 40; i++) { double a = any(190, 345), d = any(.258, .29); Flat(1, d, a, d + any(.015, .05), a + any(-1, 1), any(.10, .48), r); }
        // ---------- 2: rows of data on a globe, mostly level
        for (int i = 0; i < 420; i++)
        {
            double y = any(-.245, .245), ring = Math.Sqrt(Math.Max(0, .258 * .258 - y * y)) * any(.8, 1), a = any(0, 360), w = any(3, 14); y = Math.Round(y / .0125) * .0125 + any(-.0012, .0012);
            Globe(2, ring, y, a, a + w, .05 + .52 * Math.Pow(r.NextDouble(), 2.2), r);
        }
        for (int i = 0; i < 26; i++) { double a = any(0, 6.283), y = any(-.2, .14), ring = .19; Add(2, ring * Math.Cos(a), y, ring * Math.Sin(a), ring * Math.Cos(a), y + any(.02, .09), ring * Math.Sin(a), any(.05, .22), r); }
        // ---------- 3: the ribbon, a wide band around the heart, seen from the side
        for (int k = 0; k < 7; k++) for (double a = -118; a < 132; a += 5) Upright(3, .174 + k * .0040, a, a + 5.2, (k == 1 || k == 6 ? .46 : .20) * any(.6, 1.3), r);
        // ---------- 4: the arc above the heart and its echo below
        for (int k = 0; k < 5; k++) arc(4, .172 + k * .0055, 200 + k * 6, 342 - k * 7, .34, 4);
        dust(4, 70, 190, 356, .135, .205, 2, 7, .60); dust(4, 40, 10, 180, .10, .20, 2, 8, .42);
        // ---------- 5 and 6: the heart
        arc(5, .038, 0, 360, 1.5, 12); arc(5, .043, 30, 250, 1.2, 12); arc(5, .021, 40, 350, 1.1, 20); arc(5, .055, 60, 290, .7, 10); arc(5, .068, 150, 262, .5, 9);
        for (int i = 0; i < 16; i++) { double y = any(-.009, .012) + .004, x = any(.03, .10); Add(6, x, y, 0, x + any(.03, .10), y + any(-.002, .002), 0, any(.12, .62), r); }
        for (int i = 0; i < 12; i++) { double y = any(-.012, .010), x = -any(.05, .13); Add(6, x, y, 0, x - any(.02, .07), y, 0, any(.08, .34), r); }
        for (int k = 0; k < 6; k++) { double d = .050 + k * .0045; for (double a = 168; a < 292; a += 8) { double out0 = (a - 168) / 124 * .030, out1 = (a - 160) / 124 * .030; Flat(6, d + .030 - out0, a, d + .030 - out1, a + 8, any(.25, .75) * (k < 3 ? 1.1 : .6), r); } }  // the flame that curls around it
        for (int i = 0; i < 40; i++) { double a = any(0, 360), d = any(.06, .13); Flat(6, d, a, d + any(-.006, .006), a + any(4, 14), any(.05, .36), r); }
    }

    void Flat(int g, double r0, double a0, double r1, double a1, double b, Random r)
    {
        a0 *= Math.PI / 180; a1 *= Math.PI / 180;
        Add(g, r0 * Math.Cos(a0), r0 * Math.Sin(a0), 0, r1 * Math.Cos(a1), r1 * Math.Sin(a1), 0, b, r);
    }
    void Globe(int g, double ring, double y, double a0, double a1, double b, Random r)
    {
        a0 *= Math.PI / 180; a1 *= Math.PI / 180;
        Add(g, ring * Math.Cos(a0), y, ring * Math.Sin(a0), ring * Math.Cos(a1), y, ring * Math.Sin(a1), b, r);
    }
    void Upright(int g, double ring, double a0, double a1, double b, Random r)  // a circle that stands upright
    {
        a0 = (a0 + 180) * Math.PI / 180; a1 = (a1 + 180) * Math.PI / 180;
        Add(g, ring * Math.Cos(a0), ring * Math.Sin(a0) * 1.08, 0, ring * Math.Cos(a1), ring * Math.Sin(a1) * 1.08, 0, b, r);
    }
    void Add(int g, double x0, double y0, double z0, double x1, double y1, double z1, double b, Random r)
    {
        dashes.Add(new Dash { Group = g, X0 = (float)x0, Y0 = (float)y0, Z0 = (float)z0, X1 = (float)x1, Y1 = (float)y1, Z1 = (float)z1, Light = (float)b, Phase = (byte)r.Next(256) });
    }

    /// Time goes on. speed 1 is calm; far faster while he works.
    public void Step(float dt, float speed)
    {
        clock += dt * (.6 + speed);
        foreach (var g in groups) g.Turn += dt * speed * g.Speed;
    }
    public void Reset() { clock = 0; foreach (var g in groups) g.Turn = 0; }

    /// One picture of size x size pixels. grown: 0 to 1 while he appears from the heart outwards. bright: 0 to 1.3; level: how loud somebody speaks, 0 to 1; data: how much runs between heart and rings.
    public void Draw(int size, float bright, float level, float data, int[] colours, float shade, float grown = 1)
    {
        if (size != n) { n = size; q = (n + 3) / 4; light = new float[n * n]; small = new float[q * q]; blur = new float[q * q]; Pixels = new int[n * n];
            dark = new float[n * n];
            for (int y = 0; y < n; y++) for (int x = 0; x < n; x++) { double dx = x + .5 - n * .488, dy = y + .5 - n * .497, d = Math.Sqrt(dx * dx + dy * dy) / n; dark[y * n + x] = (float)(d < .335 ? 1 : d > .435 ? 0 : .5 + .5 * Math.Cos((d - .335) / .10 * Math.PI)); }
        }
        Array.Clear(light, 0, light.Length);
        int no = 0;
        foreach (var g in groups)
        {
            no++; float s = (float)Math.Sin(g.Turn), c = (float)Math.Cos(g.Turn);
            if (g.Axis == 0)  // a disc that also leans a little, first to one side, then to the other, like a gyroscope
            {
                double way = clock * .21 * ((no & 1) == 0 ? 1 : -1) + no; float x = (float)Math.Cos(way), y = (float)Math.Sin(way), k = 1 - (float)Math.Cos(g.Tip), a = 1 - k * y * y, b = k * x * y, e = 1 - k * x * x;
                g.A = a * c + b * s; g.B = b * c - a * s; g.C = 0; g.D = b * c + e * s; g.E = e * c - b * s; g.F = 0; g.I = 1;
            }
            else  // around the upright axis, then leaned to the side
            {
                float l = (float)Math.Sin(g.Lean), k = (float)Math.Cos(g.Lean); float wide = g.Lean != 0 ? .72f + .28f * c : c, deep = g.Lean != 0 ? (float)Math.Sqrt(Math.Max(0, 1 - wide * wide)) : s;
                g.A = wide * k; g.B = -l; g.C = -deep * k; g.D = wide * l; g.E = k; g.F = -deep * l; g.G = deep; g.H = 0; g.I = wide;
            }
        }
        int tick = (int)(clock * 7); float part = (float)(clock * 7 - tick), pull = 1 + .05f * level;
        for (int i = 0; i < dashes.Count; i++)
        {
            var d = dashes[i]; var g = groups[d.Group];
            float f = flick[(d.Phase + tick) & 255], f2 = flick[(d.Phase + tick + 1) & 255]; f += (f2 - f) * part;
            float b = d.Light * (d.Group >= 5 ? 1 : .5f + .95f * f);
            float x0 = d.X0 * g.A + d.Y0 * g.B + d.Z0 * g.C, y0 = d.X0 * g.D + d.Y0 * g.E + d.Z0 * g.F, x1 = d.X1 * g.A + d.Y1 * g.B + d.Z1 * g.C, y1 = d.X1 * g.D + d.Y1 * g.E + d.Z1 * g.F;
            if (g.Axis == 1) { float z = d.X0 * g.G + d.Z0 * g.I; b *= .62f + 1.9f * z; if (b <= .01f) continue; }  // the far side is darker
            if (level > .02f && d.Group != 6) { float k = d.Group <= 1 ? pull + level * .17f * (f - .25f) : 1 + level * (d.Group == 5 ? .55f : .10f * f); x0 *= k; y0 *= k; x1 *= k; y1 *= k; }  // the rings swing with the voice
            if (grown < 1) { float k = Math.Min(1, grown * 1.6f - (d.Group <= 1 ? .6f : 0)); if (k <= 0) continue; k = .35f + .65f * k; x0 *= k; y0 *= k; x1 *= k; y1 *= k; }
            Line(x0 + g.Cx, y0 + g.Cy, x1 + g.Cx, y1 + g.Cy, b);
        }
        // data between the heart and the rings
        for (int i = 0; i < 18 && data > .02f; i++)
        {
            double t = clock * .55 + i * .0625 * 7, a = flick[(i * 37 + (int)t * 11) & 255] * 6.283 + i; float p = (float)(t - Math.Floor(t)); if ((i & 1) == 1) p = 1 - p;
            float r0 = .05f + p * .245f, r1 = r0 + .028f, s = (float)Math.Sin(a), c = (float)Math.Cos(a);
            Line(c * r0 + .024f, s * r0 + .014f, c * r1 + .024f, s * r1 + .014f, data * 1.1f * (float)Math.Sin(p * 3.1416));
        }
        Spot(.022f, .018f, .016f + .030f * level, .55f + 1.2f * level); Spot(-.010f, -.016f, .030f + .02f * level, .42f + .3f * level); Spot(.012f, .006f, .085f, .070f + .16f * level); Spot(.02f, .01f, .19f, .026f);
        Colour(bright * grown, colours, shade * grown);
    }

    // A soft line: light is spread over the four nearest pixels, so slow movement stays smooth.
    void Line(float x0, float y0, float x1, float y1, float b)
    {
        x0 = (x0 + .5f) * n - .5f; y0 = (y0 + .5f) * n - .5f; x1 = (x1 + .5f) * n - .5f; y1 = (y1 + .5f) * n - .5f;
        float dx = x1 - x0, dy = y1 - y0, len = (float)Math.Sqrt(dx * dx + dy * dy); int steps = Math.Max(1, (int)(len / .9f + .5f)); dx /= steps; dy /= steps; b *= Math.Min(1, (len + .35f) / steps);
        x0 += dx / 2; y0 += dy / 2;
        for (int i = 0; i < steps; i++, x0 += dx, y0 += dy)
        {
            int x = (int)x0, y = (int)y0; if (x0 < 0 || y0 < 0 || x >= n - 1 || y >= n - 1) continue;
            float u = x0 - x, v = y0 - y; int at = y * n + x;
            light[at] += b * (1 - u) * (1 - v); light[at + 1] += b * u * (1 - v); light[at + n] += b * (1 - u) * v; light[at + n + 1] += b * u * v;
        }
    }

    void Spot(float cx, float cy, float r, float b)
    {
        float x0 = (cx + .5f) * n, y0 = (cy + .5f) * n, w = r * n; int a = (int)Math.Ceiling(w * 2);
        for (int y = Math.Max(0, (int)y0 - a); y < Math.Min(n, (int)y0 + a); y++) for (int x = Math.Max(0, (int)x0 - a); x < Math.Min(n, (int)x0 + a); x++)
            { float dx = (x + .5f - x0) / w, dy = (y + .5f - y0) / w, d = 1 - (dx * dx + dy * dy) / 4; if (d > 0) light[y * n + x] += b * d * d * d; }
    }

    // Glow: the light at a quarter of the size, softened and laid over. Then every value becomes a colour, over a dark see-through disc (in the film the room behind him is darkened too).
    void Colour(float bright, int[] colours, float shade)
    {
        Array.Clear(small, 0, small.Length);
        for (int y = 0; y < n; y++) { int row = y / 4 * q; for (int x = 0; x < n; x++) small[row + x / 4] += light[y * n + x]; }
        for (int k = 0; k < 2; k++) { Soften(small, blur, 1, q); Soften(blur, small, q, 1); }
        for (int y = 0; y < n; y++)
        {
            float v = Math.Max(0, Math.Min(q - 1.001f, (y - 1.5f) / 4)); int yi = (int)v; v -= yi;
            for (int x = 0; x < n; x++)
            {
                float u = Math.Max(0, Math.Min(q - 1.001f, (x - 1.5f) / 4)); int xi = (int)u; u -= xi; int a = yi * q + xi;
                float glow = (small[a] * (1 - u) + small[a + 1] * u) * (1 - v) + (small[a + q] * (1 - u) + small[a + q + 1] * u) * v;
                float l = (light[y * n + x] * 1.25f + glow * .052f) * bright;
                int c = colours[Math.Min(255, (int)(255 * (l / (l + .62f)) * 1.18f))];
                int top = Math.Max((c >> 16) & 255, Math.Max((c >> 8) & 255, c & 255)), alpha = (int)(255 * shade * dark[y * n + x]); alpha += (255 - alpha) * top / 255;
                Pixels[y * n + x] = alpha << 24 | c;
            }
        }
    }

    static void Soften(float[] from, float[] to, int step, int other)
    {
        int m = (int)Math.Sqrt(from.Length);
        for (int j = 0; j < m; j++) for (int i = 0; i < m; i++)
            { int at = j * other + i * step; float a = i > 0 ? from[at - step] : 0, c = i < m - 1 ? from[at + step] : 0; to[at] = (a + from[at] * 1.6f + c) / 3.6f; }
    }

    /// 256 colours from black over the given ones to nearly white, as hot metal has them.
    public static int[] Table(Color deep, Color main, Color light, Color hot)
    {
        var t = new int[256]; var stops = new[] { Color.Black, deep, main, light, hot }; var at = new[] { 0f, .30f, .58f, .82f, 1f };
        for (int i = 0; i < 256; i++)
        {
            float v = i / 255f; int k = 0; while (k < 3 && v > at[k + 1]) k++; float f = (v - at[k]) / (at[k + 1] - at[k]); Color a = stops[k], b = stops[k + 1];
            t[i] = (int)(a.R + (b.R - a.R) * f) << 16 | (int)(a.G + (b.G - a.G) * f) << 8 | (int)(a.B + (b.B - a.B) * f);
        }
        return t;
    }

    public Bitmap Picture()
    {
        var b = new Bitmap(n, n, PixelFormat.Format32bppPArgb); var d = b.LockBits(new Rectangle(0, 0, n, n), ImageLockMode.WriteOnly, b.PixelFormat);
        Marshal.Copy(Pixels, 0, d.Scan0, Pixels.Length); b.UnlockBits(d); return b;
    }
}
