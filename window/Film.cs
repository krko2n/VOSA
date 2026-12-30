// The hologram: a ring of light that ripples like cloth in water, made of points, and a small sphere in its middle that looks, blinks and has a heartbeat (Soul.cs decides when).
// While he works a target sign closes around the sphere and data runs between it and the ring. About 4,000 points and short lines, added up as light in one array of numbers;
// the colour comes last, from a table for each state. No graphics card, no pictures, under 300 KB.
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;

class Film
{
    const int M = 192, W = 9;       // pieces of the cloth along the ring and across it
    const float Heart = .068f;      // the sphere; the ring itself has .37
    readonly float[] cos = new float[M + 1], sin = new float[M + 1], flick = new float[256], dustA = new float[260], dustR = new float[260], soft = new float[M];
    readonly float[] mid = new float[M + 1], wide = new float[M + 1], deep = new float[M + 1];
    readonly float[] px = new float[90], py = new float[90], pz = new float[90]; readonly int[] tie = new int[150];
    int n, q; float[] light, small, blur, dark, part; int[] cell; public int[] Pixels = new int[0];
    double clock, calm, turn, spin;

    public Film()
    {
        var r = new Random(7);
        for (int i = 0; i < 256; i++) flick[i] = (float)Math.Pow(r.NextDouble(), 1.6);
        for (int i = 0; i <= M; i++) { cos[i] = (float)Math.Cos(i * 2 * Math.PI / M); sin[i] = (float)Math.Sin(i * 2 * Math.PI / M); }
        for (int i = 0; i < dustA.Length; i++) { dustA[i] = (float)(r.NextDouble() * 6.283); dustR[i] = (float)Math.Pow(r.NextDouble(), 1.8); }
        var knot = new double[16]; for (int i = 0; i < 16; i++) knot[i] = r.NextDouble(); for (int i = 0; i < M; i++) { double v = i * 16.0 / M; int k = (int)v; v -= k; v = v * v * (3 - 2 * v); soft[i] = (float)(knot[k] * (1 - v) + knot[(k + 1) % 16] * v); }
        for (int i = 0; i < px.Length; i++) { double y = 1 - (i + .5) * 2 / px.Length, d = Math.Sqrt(1 - y * y), a = i * 2.39996; px[i] = (float)(d * Math.Cos(a)); py[i] = (float)y; pz[i] = (float)(d * Math.Sin(a)); }  // even all over the sphere
        for (int k = 0; k < tie.Length; k += 2)  // short threads between neighbours
        {
            int a = r.Next(px.Length), best = -1; double near = 9;
            for (int j = 0; j < px.Length; j++) if (j != a) { double d = Math.Pow(px[a] - px[j], 2) + Math.Pow(py[a] - py[j], 2) + Math.Pow(pz[a] - pz[j], 2) + r.NextDouble() * .12; if (d < near) { near = d; best = j; } }
            tie[k] = a; tie[k + 1] = best;
        }
    }

    static readonly float[] table = Waves(); static float[] Waves() { var t = new float[4097]; for (int i = 0; i <= 4096; i++) t[i] = (float)Math.Sin(i * Math.PI / 2048); return t; }
    static float Sin(double x) { x *= 651.8986469044033; double w = Math.Floor(x); int i = (int)((long)w & 4095); return table[i] + (table[i + 1] - table[i]) * (float)(x - w); }  // from a table: one picture needs thousands
    static float Cos(double x) { return Sin(x + Math.PI / 2); }

    /// Time goes on. speed 1 is calm; far faster while he works.
    public void Step(float dt, float speed) { clock += dt * (.6 + speed); calm += dt * (.62 + .36 * speed); turn += dt * speed * .55; spin += dt * (.25 + .5 * speed); }
    public void Reset() { clock = calm = turn = spin = 0; }

    // A slow wave around the ring, never the same twice; Crease has edges, as cloth has where it is folded.
    static double Wave(double a, double t, double s) { return .50 * Sin(2 * a + t * .43 + s) + .42 * Sin(3 * a - t * .57 + s * 2.3) + .30 * Sin(5 * a + t * .79 + s * 4.1); }
    static double Crease(double a, double t, double s) { return (1 - 2 * Math.Abs(Sin(3.5 * a + 1.3 * Sin(a + t * .31 + s) + s))) * .6 + (1 - 2 * Math.Abs(Sin(6 * a - t * .23 + 1.1 * Sin(2 * a - t * .27 + s * 3)))) * .4; }

    /// One picture of size x size pixels. grown: 0 to 1 while he appears from the heart outwards. bright: 0 to 1.3; level: how loud somebody speaks, 0 to 1; data: how much he works.
    public void Draw(int size, float bright, float level, float data, int[] colours, float shade, Soul soul, float grown = 1)
    {
        if (size != n) { n = size; q = (n + 3) / 4; light = new float[n * n]; small = new float[q * q]; blur = new float[q * q]; Pixels = new int[n * n];
            dark = new float[n * n]; part = new float[n]; cell = new int[n]; for (int x = 0; x < n; x++) { float u = Math.Max(0, Math.Min(q - 1.001f, (x - 1.5f) / 4)); cell[x] = (int)u; part[x] = u - cell[x]; }
            for (int y = 0; y < n; y++) for (int x = 0; x < n; x++) { double dx = x + .5 - n * .5, dy = y + .5 - n * .5, d = Math.Sqrt(dx * dx + dy * dy) / n; dark[y * n + x] = (float)(d < .335 ? 1 : d > .435 ? 0 : .5 + .5 * Cos((d - .335) / .10 * Math.PI)); }
        }
        Array.Clear(light, 0, light.Length);
        float full = soul.Size * (1 + .022f * soul.Breath), heart = Part(grown, 0), ring = Part(grown, .55f);
        Sphere(soul, level, data, full, heart);
        if (ring > 0)
        {
            Cloth(soul, level, data, full, ring, .350f, .030f, 1.7f, .4, 1f);     // the outer cloth
            Cloth(soul, level, data, full, ring, .312f, .026f, 2.3f, 3.1, .74f);  // the inner one
            Dust(soul, level, full, ring);
        }
        Colour(bright * Math.Min(1, grown * 1.6f) * (.94f + .09f * soul.Breath), colours, shade * grown);
    }
    static float Part(float grown, float late) { float k = Math.Min(1, Math.Max(0, grown * 1.9f - late)); return k * k * (3 - 2 * k); }

    // A strip of cloth around the ring. It turns about its own middle line: seen from the side it closes to a bright thread, seen from the front it opens to a mist of points.
    // A voice runs through it as a wave, from the side where he looks to the other one, and it reaches out to the mouse.
    void Cloth(Soul soul, float level, float data, float full, float here, float radius, float width, float twist, double s, float b)
    {
        double t = calm, from = Math.Atan2(soul.Y, soul.X); float k = full * (.5f + .5f * here), amp = .0120f + .003f * soul.Breath + .007f * data + .010f * level; b *= here;
        for (int i = 0; i < M; i++)
        {
            double a = i * 2 * Math.PI / M, side = Math.Abs(Math.IEEERemainder(a - from, 2 * Math.PI)) / Math.PI, crease = Crease(a, t, s); float voice = soul.Heard((float)side * .5f), reach = soul.Near * .036f * (float)Math.Exp(3 * (Cos(a - soul.Side) - 1));
            double fold = twist * Wave(a, t * .9, s + 1.7) + a + t * .22 + .55 * crease + voice * 2.2 * Sin(6 * a - t * 5);
            mid[i] = radius + reach + amp * (float)Wave(a, t, s) + (.0062f + .003f * data) * (float)crease + voice * (.006f + .020f * Sin(10 * a + t * 6 + s));
            wide[i] = width * (1 + .25f * Sin(3 * a + s)) * Cos(fold); deep[i] = Sin(fold);
        }
        mid[M] = mid[0]; wide[M] = wide[0]; deep[M] = deep[0]; int tick = (int)(clock * 4), salt = (int)(s * 10);
        for (int i = 0; i < M; i++)
        {
            float open = Math.Abs(wide[i]) / width, thread = .010f / (.018f + open * open * .22f), patch = .55f + .9f * soft[(i + salt * 7) % M];  // closed: all points on one line. patch: brighter and darker stretches
            float in0 = (mid[i] - wide[i]) * k, out0 = (mid[i] + wide[i]) * k; Line(cos[i] * in0, sin[i] * in0, cos[i] * out0, sin[i] * out0, b * patch * .070f * (1.2f - .4f * open));  // the mist
            for (int j = 0; j < W; j++)
            {
                int dice = (i * 5 + j * 41 + salt) & 255; float u = Math.Max(-1, Math.Min(1, (j + flick[dice] * 1.3f) / W * 2 - 1)), r = (mid[i] + wide[i] * u) * k, along = deep[i] * u * 1.1f + flick[(dice + 97) & 255]; int at = i; if (along < 0) { along += 1; at = (i + M - 1) % M; } else if (along >= 1) { along = Math.Min(1, along - 1); at = (i + 1) % M; }
                float c = cos[at] + (cos[at + 1] - cos[at]) * along, d = sin[at] + (sin[at + 1] - sin[at]) * along, front = .62f + .38f * deep[i] * u, edge = .55f + .75f * u * u;
                Dot(c * r, d * r, b * patch * front * edge * (.12f + .34f * flick[(dice + tick) & 255] + .10f * thread));
            }
            for (int e = -1; e <= 1; e += 2)  // the two hems: bright where the cloth closes, nearly gone elsewhere
            {
                float r0 = (mid[i] + e * wide[i]) * k, r1 = (mid[i + 1] + e * wide[i + 1]) * k, front = .60f + .40f * deep[i] * e;
                Line(cos[i] * r0, sin[i] * r0, cos[i + 1] * r1, sin[i + 1] * r1, b * front * patch * (.17f + .46f * thread));
            }
        }
    }

    // The fine rows of points outside, and loose ones that drift away.
    void Dust(Soul soul, float level, float full, float here)
    {
        double t = calm; float k = full * (.5f + .5f * here); int tick = (int)(clock * 4);
        for (int i = 0; i < M; i++)
        {
            double a = i * 2 * Math.PI / M; float wave = .0045f * (float)Wave(a, t * .7, 1) + soul.Near * .030f * (float)Math.Exp(3 * (Cos(a - soul.Side) - 1)) + .012f * level * Sin(14 * a + t * 7), lit = .5f + .5f * Sin(a * 2 + t * .4);
            for (int row = 0; row < 4; row++) { float f = row * .33f % 1, r = (.377f + row * .0078f + wave * (1 - .15f * row)) * k; Dot((cos[i] + (cos[i + 1] - cos[i]) * f) * r, (sin[i] + (sin[i + 1] - sin[i]) * f) * r, here * (.06f + (.27f - .055f * row) * (row % 2 == 0 ? lit : 1 - lit * .8f) * (.5f + flick[(i * 3 + row * 50) & 255]))); }
        }
        for (int i = 0; i < dustA.Length; i++)
        {
            double a = dustA[i] + t * (.03 + .03 * (i % 5)) * ((i & 1) == 0 ? 1 : -1); float r = (.378f + dustR[i] * (.052f + .02f * level)) * k; Dot(Cos(a) * r, Sin(a) * r, (.06f + .5f * flick[(i * 3 + tick) & 255]) * (1 - dustR[i] * .7f) * here);
        }
    }

    // The sphere in the middle: his eye. Its light lies on the side where he looks; when he blinks it closes to a line.
    void Sphere(Soul soul, float level, float data, float full, float here)
    {
        float lid = Math.Max(.06f, soul.Lid), beat = soul.Beat, r = Heart * full * here * (1 + .05f * beat + .16f * level + .06f * (soul.Pupil - 1)), ex = soul.X * .056f, ey = soul.Y * .056f, glow = (.35f + .65f * lid) * here * (.72f + .10f * soul.Pupil + .25f * data); int tick = (int)(clock * 5);
        // the sphere turns to where he looks
        double yaw = spin * .5 + soul.X * .9, tip = soul.Y * .9; float cy = (float)Math.Cos(yaw), sy = (float)Math.Sin(yaw), ct = (float)Math.Cos(tip), st = (float)Math.Sin(tip);
        Func<int, float[]> at = i => { float x = px[i] * cy + pz[i] * sy, z = pz[i] * cy - px[i] * sy, y = py[i] * ct + z * st; z = z * ct - py[i] * st; return new[] { ex + x * r, ey + y * r * lid, z }; };
        for (int i = 0; i < px.Length; i++) { var p = at(i); Dot(p[0], p[1], glow * (.30f + .34f * p[2]) * (.5f + flick[(i * 11 + tick) & 255])); }
        for (int i = 0; i < tie.Length; i += 2) { var a = at(tie[i]); var b = at(tie[i + 1]); float z = .5f + .5f * a[2]; Line(a[0], a[1], b[0], b[1], glow * .20f * z * z * (.5f + flick[(i * 7 + tick) & 255])); }
        Circle(ex, ey, r, lid, 0, 360, glow * (.46f + .25f * beat + .5f * level)); Circle(ex, ey, r * .965f, lid, 0, 360, glow * .20f);
        if (lid < .9f) Line(ex - r, ey, ex + r, ey, 1.7f * (1 - lid) * here);
        // the look itself, a soft light on the sphere, and its heartbeat
        float lx = ex + soul.X * r * .42f, ly = ey + soul.Y * r * .42f * lid; Spot(lx, ly, r * (.20f + .08f * soul.Pupil + .22f * level), glow * (.62f + .50f * beat + 1.0f * level)); Spot(ex, ey, r * .75f, glow * (.13f + .12f * beat + .22f * level));
        Spot(ex * .6f, ey * .6f, .17f, here * (.026f + .012f * beat + .05f * level));
        // two hairlines around it
        Circle(ex * .7f, ey * .7f, .102f * full * here, 1, 0, 360, .10f + .05f * soul.Breath); Circle(ex * .45f, ey * .45f, .142f * full * here, 1, (float)(-turn * 20), (float)(-turn * 20) + 300, .055f + .04f * soul.Breath);
        // the target sign of a pilot: closes around the sphere while he works, and turns on in clicks
        if (data > .15f)
        {
            float w = Math.Min(1, (data - .15f) / .6f), size = (.125f + .07f * (1 - w)) * full; double step = turn / .45, f = step - Math.Floor(step); f = Math.Min(1, f * 2.4); f = 1 - Math.Pow(1 - f, 3) * Math.Cos(f * 7); float a = (float)((Math.Floor(step) + f) * 45);
            for (int i = 0; i < 4; i++) { Circle(ex * .8f, ey * .8f, size, 1, a + i * 90 + 18, a + i * 90 + 72, w * .85f); Circle(ex * .8f, ey * .8f, size + .005f, 1, a + i * 90 + 18, a + i * 90 + 72, w * .5f); double b = (a + i * 90 + 45) * Math.PI / 180; float c = (float)Math.Cos(b), s = (float)Math.Sin(b); Line(ex * .8f + c * (size + .012f), ey * .8f + s * (size + .012f), ex * .8f + c * (size + .030f), ey * .8f + s * (size + .030f), w * .7f); }
            for (int i = 0; i < 26; i++)  // data between the sphere and the ring
            {
                double t = clock * .5 + i * .4375, v = flick[(i * 37 + (int)t * 11) & 255] * 6.283 + i; float p = (float)(t - Math.Floor(t)); if ((i & 1) == 1) p = 1 - p;
                float r0 = .165f + p * .115f, r1 = r0 + .020f, s = (float)Math.Sin(v), c = (float)Math.Cos(v), o = 1 - p; Line(c * r0 + ex * o, s * r0 + ey * o, c * r1 + ex * o, s * r1 + ey * o, w * .8f * (float)Math.Sin(p * 3.1416));
            }
        }
    }

    void Circle(float cx, float cy, float r, float flat, float from, float to, float b)
    {
        int m = Math.Max(4, (int)((to - from) / 9)); float x0 = 0, y0 = 0;
        for (int i = 0; i <= m; i++) { double a = (from + (to - from) * i / m) * Math.PI / 180; float x = cx + (float)Math.Cos(a) * r, y = cy + (float)Math.Sin(a) * r * flat; if (i > 0) Line(x0, y0, x, y, b); x0 = x; y0 = y; }
    }

    void Dot(float x0, float y0, float b)
    {
        x0 = (x0 + .5f) * n - .5f; y0 = (y0 + .5f) * n - .5f; int x = (int)x0, y = (int)y0; if (x0 < 0 || y0 < 0 || x >= n - 1 || y >= n - 1) return;
        float u = x0 - x, v = y0 - y; int at = y * n + x; if (n > 200) b *= 1 + (n - 200) / 260f;
        light[at] += b * (1 - u) * (1 - v); light[at + 1] += b * u * (1 - v); light[at + n] += b * (1 - u) * v; light[at + n + 1] += b * u * v;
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
            float v = part[y]; int yi = cell[y] * q, row = y * n;
            for (int x = 0; x < n; x++)
            {
                float u = part[x], dim = dark[row + x]; int a = yi + cell[x];
                float glow = (small[a] * (1 - u) + small[a + 1] * u) * (1 - v) + (small[a + q] * (1 - u) + small[a + q + 1] * u) * v, own = light[row + x];
                if (dim == 0 && own + glow < .004f) { Pixels[row + x] = 0; continue; }
                float l = (own * 1.25f + glow * .052f) * bright; int c = colours[Math.Min(255, (int)(300.9f * (l / (l + .62f))))];
                int top = Math.Max((c >> 16) & 255, Math.Max((c >> 8) & 255, c & 255)), alpha = (int)(255 * shade * dim); alpha += (255 - alpha) * top / 255;
                Pixels[row + x] = alpha << 24 | c;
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
