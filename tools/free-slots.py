"""Stops left-over self-test windows of slots 1 to 9 (never slot 0 or the real app): by port and by VOSA's own path."""
import sys
from pathlib import Path

import psutil

ROOT = str(Path(__file__).resolve().parent.parent).lower()
slots = [int(a) for a in sys.argv[1:]] or range(1, 10)
ports = {11750 + 2 * s + k for s in slots for k in (0, 1)}
for c in psutil.net_connections("tcp"):
    if c.status == "LISTEN" and c.laddr.port in ports and c.pid:
        try:
            p = psutil.Process(c.pid)
            chain = [p, *p.parents()]
            for q in reversed(chain):
                if q.exe().lower().startswith(ROOT) and q.name().lower() in ("vosa.exe", "python.exe"):
                    print("stopping", q.pid, q.name(), c.laddr.port)
                    q.kill()
                    break
        except psutil.Error:
            pass
