"""Fetch files from Hugging Face or any address with a known SHA-256, slowly while the user uses the PC, five times faster otherwise. Goes on where it stopped.
fetch-models.py jobs.json, where jobs = [{"url", "to", "size", "sha256"}]"""
import hashlib
import importlib.util
import json
import sys
import threading
import time
import urllib.request
from pathlib import Path

spec = importlib.util.spec_from_file_location("pc_free", Path(__file__).with_name("pc-free.py"))
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)
SLOW = 5 * 2**20  # bytes a second while the PC is in use
FAST = 25 * 2**20  # otherwise; not more, because the models that are tested at night read from the same SSD
rate = [SLOW]


def watch():
    while True:
        rate[0] = FAST if pc.look()[0] else SLOW
        time.sleep(120)


def fetch(j):
    to = Path(j["to"])
    if to.exists() and to.stat().st_size == j["size"]:
        return print("have", to.name, flush=True)
    part, h = to.with_name(to.name + ".part"), hashlib.sha256()
    part.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.exists() else 0
    if have:
        with open(part, "rb") as f:
            while c := f.read(2**22):
                h.update(c)
    said = time.time()
    while have < j["size"]:
        try:
            q = urllib.request.Request(j["url"], headers={"Range": f"bytes={have}-", "User-Agent": "model-fetch"})
            with urllib.request.urlopen(q, timeout=60) as r, open(part, "ab") as f:
                if have and r.status != 206:
                    raise OSError("the server does not continue downloads")
                while c := r.read(2**20):
                    t = time.time()
                    f.write(c)
                    h.update(c)
                    have += len(c)
                    if rate[0]:
                        time.sleep(max(0, len(c) / rate[0] - (time.time() - t)))
                    if time.time() - said > 600:
                        said = time.time()
                        print(f"{time.strftime('%H:%M')} {to.name} {have / 1e9:.1f} of {j['size'] / 1e9:.1f} GB{' (slow, PC in use)' if rate[0] == SLOW else ''}", flush=True)
        except OSError as e:
            print(f"{time.strftime('%H:%M')} {to.name}: {e}; again in 30 s", flush=True)
            time.sleep(30)
    if h.hexdigest() != j["sha256"]:
        part.unlink()
        raise SystemExit(f"WRONG SHA-256, deleted: {to.name}")
    part.rename(to)
    print(f"{time.strftime('%H:%M')} OK {to.name}, SHA-256 as published", flush=True)


if __name__ == "__main__":
    threading.Thread(target=watch, daemon=True).start()
    for j in json.loads(Path(sys.argv[1]).read_text("utf8")):
        fetch(j)
    print("ALL DONE", flush=True)
