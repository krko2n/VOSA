// A stand-in for llama-server.exe in the self-test of the updates: no model, no graphics card.
// build.txt beside it is its number, answer.txt what it answers.
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;

static class Fake
{
    static string File1(string n, string other) { string f = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, n); return File.Exists(f) ? File.ReadAllText(f).Trim() : other; }

    static int Main(string[] a)
    {
        string all = string.Join(" ", a);
        if (all.Contains("--version")) { Console.Error.WriteLine("version: 1.2.0-dev (build " + File1("build.txt", "1") + ", commit 0)"); return 0; }
        if (all.Contains("--list-devices")) { Console.WriteLine("Available devices:\n  CUDA0: stand-in"); return 0; }
        if (File1("answer.txt", "") == "does not start") return 3;
        int port = int.Parse(a[Array.IndexOf(a, "--port") + 1]);
        var l = new TcpListener(IPAddress.Loopback, port);
        l.Start();
        while (true) { var c = l.AcceptTcpClient(); new Thread(() => { try { Serve(c); } catch { } finally { c.Close(); } }) { IsBackground = true }.Start(); }
    }

    static void Serve(TcpClient c)
    {
        var s = c.GetStream();
        var head = new StringBuilder();
        while (!head.ToString().EndsWith("\r\n\r\n")) { int b = s.ReadByte(); if (b < 0) return; head.Append((char)b); }
        string h = head.ToString();
        int n = 0;
        foreach (string x in h.Split('\n')) if (x.ToLower().StartsWith("content-length:")) n = int.Parse(x.Substring(15).Trim());
        for (int i = 0; i < n; i++) if (s.ReadByte() < 0) return;
        string body = "{\"status\":\"ok\"}", kind = "application/json";
        if (h.Contains("/chat/completions"))
        {
            kind = "text/event-stream";
            body = "data: {\"choices\":[{\"index\":0,\"delta\":{\"content\":\"" + File1("answer.txt", "Paris") + "\"}}]}\n\n"
                 + "data: {\"choices\":[{\"index\":0,\"delta\":{},\"finish_reason\":\"stop\"}],\"usage\":{\"total_tokens\":12},\"timings\":{\"predicted_per_second\":50.0}}\n\ndata: [DONE]\n\n";
        }
        byte[] d = Encoding.UTF8.GetBytes(body);
        byte[] top = Encoding.ASCII.GetBytes("HTTP/1.1 200 OK\r\nContent-Type: " + kind + "\r\nContent-Length: " + d.Length + "\r\nConnection: close\r\n\r\n");
        s.Write(top, 0, top.Length);
        s.Write(d, 0, d.Length);
    }
}
