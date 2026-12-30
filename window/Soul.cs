// What makes the orb seem alive: he breathes, has a heartbeat, blinks, looks around, notices the mouse, and gets sleepy when nothing happens.
// Only numbers come out of here; Film.cs draws them. Every movement is a spring, so it starts and settles like something with weight.
using System;

class Soul
{
    readonly Random any; readonly float[] heard = new float[64]; double since, breath, beat, blinkIn = 2.5, lookIn = 1.5, lid = -1, quiet, still = 9, curious; float tx, ty, vx, vy, vs, vp, vn; string state = "idle"; bool twice;
    public float X, Y;             // where he looks, -1 to 1; 0, 0 is straight at you
    public float Lid = 1;          // 1 open, 0 closed
    public float Size = 1, Pupil = 1, Breath, Beat, Awake = 1;
    public float Near, Side;       // how near the mouse is, and on which side
    public Soul(int seed) { any = new Random(seed); }
    double Any(double a, double b) { return a + (b - a) * any.NextDouble(); }

    /// How loud it was so many seconds ago: the voice runs through the veil as a wave.
    public float Heard(float ago) { float at = ago * 30; int i = (int)at; if (i >= 62) return 0; at -= i; return heard[i] + (heard[i + 1] - heard[i]) * at; }
    /// He moves fast enough to need every picture.
    public bool Lively { get { return lid >= 0 || Math.Abs(vx) + Math.Abs(vy) > .25f || Near > .05f || Math.Abs(vs) > .02f; } }

    public void Look(double x, double y) { double d = Math.Sqrt(x * x + y * y); if (d > 1) { x /= d; y /= d; } tx = (float)x; ty = (float)y; }

    /// mouse: from him to the mouse in widths of the orb, null when it has not moved for a while. spot: the same for the place where he works or for his words.
    public void Step(float dt, string now, float level, float[] mouse, float[] spot)
    {
        if (now != state) Feel(now);
        for (since += dt; since >= 1 / 30.0; since -= 1 / 30.0) { Array.Copy(heard, 0, heard, 1, heard.Length - 1); heard[0] = level; }
        bool idle = now == "idle", busy = now == "think" || now == "work";
        float d = mouse == null ? 99 : (float)Math.Sqrt(mouse[0] * mouse[0] + mouse[1] * mouse[1]);
        if (d > 90) still += dt; else { if (still > 1.5) curious = Any(1.6, 3.5); still = 0; } curious -= dt;  // a mouse that starts to move catches his eye; far away he soon loses interest, near him he follows it
        quiet = idle && d > 3 ? quiet + dt : 0;
        Awake += ((quiet > 90 ? .5f : 1) - Awake) * Math.Min(1, dt * (quiet > 90 ? .12f : 3));
        // breath: in is quicker than out. He holds it a little while he listens
        breath = (breath + dt * (now == "hear" ? .13 : busy ? .42 : now == "speak" ? .30 : .10 + .10 * Awake)) % 1; double b = breath < .4 ? breath / .4 : 1 - (breath - .4) / .6; Breath = (float)(b * b * (3 - 2 * b));
        beat = (beat + dt * (busy ? 1.45 : now == "hear" ? 1.1 : .55 + .32 * Awake)) % 1; Beat = (float)(Math.Exp(-Math.Pow((beat - .08) / .05, 2)) + .55 * Math.Exp(-Math.Pow((beat - .30) / .06, 2)));
        // where he looks
        if (spot != null && (now == "work" || now == "think" || now == "ask")) Look(spot[0] * .6, spot[1] * .6);
        else if (idle && (d < 4 || d < 14 && curious > 0)) Look(mouse[0] / Math.Max(1.6, d) * .85, mouse[1] / Math.Max(1.6, d) * .85);
        else if ((lookIn -= dt) <= 0)
        {
            double a = Any(0, 6.283), r = Any(.35, .95);
            if (now == "hear") { Look(Any(-.07, .07), Any(-.07, .07)); lookIn = Any(.5, 1.4); }                                    // he looks at you, with the tiny jumps every eye makes
            else if (busy) { Look((any.Next(2) == 0 ? -1 : 1) * Any(.45, .9), Any(-.75, .15)); lookIn = Any(.28, .8); }        // up and to the side, as people do while they think
            else if (now == "speak") { if (any.Next(4) == 0) Look(Math.Cos(a) * .4, Math.Sin(a) * .3); else Look(0, 0); lookIn = Any(.6, 1.6); }
            else { if (any.Next(3) == 0) Look(0, 0); else Look(Math.Cos(a) * r, Math.Sin(a) * r * .8); lookIn = Any(1.6, 5.5) / Awake; }
        }
        // the lid
        if (lid < 0 && (blinkIn -= dt) <= 0) { lid = 0; twice = any.Next(6) == 0; }
        if (lid >= 0) { lid += dt; if (lid > .24) { lid = -1; blinkIn = twice ? .12 : Any(2.4, 7.5); twice = false; } }
        float open = lid < 0 ? 1 : lid < .08 ? 1 - (float)lid / .08f : (float)(lid - .08) / .16f; Lid = Math.Min(open, now == "deaf" ? .22f : .45f + .55f * Awake);
        float size = now == "hear" ? 1.045f : now == "speak" ? 1.015f : busy ? .985f : 1, pupil = now == "hear" ? 1.45f : busy ? .8f : now == "speak" ? 1.1f + .5f * level : .75f + .3f * Awake;
        if (d < 2.2f) pupil += .25f;
        float near = d < 3 ? 1 - Math.Max(0, d - .6f) / 2.4f : 0; if (d < 90 && d > .01f) Side = (float)Math.Atan2(mouse[1], mouse[0]);
        for (float left = Math.Min(dt, .15f); left > 0; left -= .012f)
        {
            float t = Math.Min(left, .012f);
            Spring(ref X, ref vx, tx, 260, 23, t); Spring(ref Y, ref vy, ty, 260, 23, t); Spring(ref Size, ref vs, size, 190, 13, t); Spring(ref Pupil, ref vp, pupil, 160, 17, t); Spring(ref Near, ref vn, near, 60, 13, t);
        }
    }
    static void Spring(ref float x, ref float v, float to, float k, float c, float t) { v += ((to - x) * k - v * c) * t; x += v * t; }

    // A change of what he does shows at once: a small start when he is called, a nod when he is done.
    void Feel(string now)
    {
        if (now == "hear") { vs += 1.5f; vp += 5; Look(0, 0); blinkIn = Any(1.6, 3); }
        else if (now == "speak" && (state == "work" || state == "think")) { vy += 9; vs += .5f; Look(0, 0); }
        else if (now == "think" || now == "work") { vs -= .7f; if (lid < 0) lid = 0; }
        else if (now == "ask") vs += .9f;
        else if (now == "idle") { if (lid < 0) lid = 0; }
        lookIn = now == "hear" ? .5 : .25; quiet = 0; state = now;
    }
}
