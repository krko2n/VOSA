"""Builds VOSA.exe with the C# compiler that ships with Windows. Usage: python -I tools/build-window.py
--starter: builds only the small VOSA.exe beside the VOSA folder, which starts the real one."""
import os, shutil, subprocess, sys
from pathlib import Path
from PIL import Image, ImageDraw
R = Path(__file__).resolve().parent.parent
def tile(n):
    k = 8; s = n * k; im = Image.new("RGBA", (s, s)); d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, s - 1, s - 1), radius=s * .26, fill="#FFE01A")
    f = s / 22  # the 24-unit symbol is drawn 16 px wide in a 22 px tile
    at = lambda x, y: ((3 + x * 16 / 24) * f, (3 + y * 16 / 24) * f)
    w = 3.2 * 16 / 24 * f
    for y in (5.5, 11.5):
        pts = [at(5, y), at(12, y + 6.5), at(19, y)]
        d.line(pts, fill="#0D0D0D", width=int(w), joint="curve")
        for px, py in pts:
            d.ellipse((px - w / 2, py - w / 2, px + w / 2, py + w / 2), fill="#0D0D0D")
    return im.resize((n, n), Image.LANCZOS)
ico = R / "window" / "vosa.ico"
tile(256).save(ico, sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
wv = R / "bin" / "webview2"; src = R / "temp" / "wv2"
if src.exists():
    wv.mkdir(exist_ok=True)
    for f in ("lib/net462/Microsoft.Web.WebView2.Core.dll", "lib/net462/Microsoft.Web.WebView2.WinForms.dll", "runtimes/win-x64/native/WebView2Loader.dll"):
        shutil.copy(src / f, wv)
csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
if "--starter" in sys.argv:
    out = R.parent / "VOSA.exe"
    r = subprocess.run([str(csc), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", f"/out:{out}", f"/win32icon:{ico}", f"/win32manifest:{R / 'window/app.manifest'}", "/r:System.Windows.Forms.dll", str(R / "window/Start.cs")], capture_output=True, text=True, errors="replace")
    print(r.stdout, r.stderr, f"built {out}" if r.returncode == 0 else "FAILED")
    sys.exit(r.returncode)
r = subprocess.run([str(csc), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", f"/out:{R / (sys.argv[1] if len(sys.argv) > 1 else 'VOSA.exe')}", f"/win32icon:{ico}",
    f"/win32manifest:{R / 'window/app.manifest'}", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", "/r:System.Web.Extensions.dll", "/r:System.Net.Http.dll", f"/r:{wv / 'Microsoft.Web.WebView2.Core.dll'}",
    f"/r:{wv / 'Microsoft.Web.WebView2.WinForms.dll'}", str(R / "window/Vosa.cs"), str(R / "window/Progress.cs"), str(R / "window/Balloon.cs"), str(R / "window/Orb.cs"), str(R / "window/Film.cs"), str(R / "window/Soul.cs")], capture_output=True, text=True, errors="replace")
print(r.stdout, r.stderr, "built" if r.returncode == 0 else "FAILED"); sys.exit(r.returncode)
