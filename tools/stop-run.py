"""Ends a self-test run that is still going (by VOSA's own path and its command line); its window and models end with it."""
import psutil
from pathlib import Path
ROOT = str(Path(__file__).resolve().parent.parent).lower()
for p in psutil.process_iter(["exe", "cmdline", "cwd"]):  # by the folder it runs in too: a test copy shares the programs of the original
    if ROOT in ((p.info["cwd"] or "").lower().rstrip("\\"), (p.info["exe"] or "").lower().split("\\bin\\")[0]) and any("tests/run.py" in a.replace("\\", "/") for a in p.info["cmdline"] or []):
        print("stopping", p.pid, " ".join(p.info["cmdline"][-3:]))
        p.kill()
