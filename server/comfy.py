"""Runs the ComfyUI that is already on the SSD as VOSA's generator process. Its models and program are read in place; everything it writes goes to VOSA."""
import asyncio
import json
import os
import subprocess
import time
import uuid
from pathlib import Path

import aiohttp

import hw as hwmod
from models import adopt
from paths import BIN, CACHE, COMFY, HOME, LOGS, TEMP

PORT = int(os.environ.get("VOSA_COMFY_PORT") or 11720)
URL = f"http://127.0.0.1:{PORT}"
WORK = TEMP / "comfy"
OWN = BIN / "comfy"  # a newer copy of the program (tools/comfy-core.py); models and Python stay where they are


def program():
    """How to start it: VOSA's own newer copy when it is there, else the installed one."""
    if (OWN / "ComfyUI/main.py").exists():
        return [str(Path(__file__).with_name("comfy_run.py")), str(OWN / "ComfyUI"), str(OWN / "py"), "--base-directory", str(COMFY / "ComfyUI")]
    return [str(COMFY / "ComfyUI/main.py")]


def knows(node):
    """Does the program have this kind of node? Read from its source, because it is not running yet."""
    root = OWN / "ComfyUI" if (OWN / "ComfyUI/main.py").exists() else COMFY / "ComfyUI"
    return any(f'"{node}"' in f.read_text("utf8", "replace") for f in (root / "comfy_extras").glob("nodes_ace*.py"))


def env():
    home = HOME / "comfy"
    c = CACHE / "comfy"
    for d in (home / "AppData/Roaming", home / "AppData/Local", c, WORK / "out", WORK / "in", WORK / "tmp", WORK / "user"):
        d.mkdir(parents=True, exist_ok=True)
    root = os.environ.get("SystemRoot", r"C:\Windows")
    py = COMFY / "python_embeded"
    return {**{k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
                                                                      "PROCESSOR_IDENTIFIER", "PATHEXT", "PROGRAMFILES", "PROGRAMDATA")},
            "PATH": ";".join([str(py), str(py / "Scripts"), root + r"\System32", root]), "HOME": str(home), "USERPROFILE": str(home),
            "APPDATA": str(home / "AppData/Roaming"), "LOCALAPPDATA": str(home / "AppData/Local"), "TEMP": str(WORK / "tmp"), "TMP": str(WORK / "tmp"),
            "HF_HOME": str(c / "hf"), "TORCH_HOME": str(c / "torch"), "XDG_CACHE_HOME": str(c), "TRITON_CACHE_DIR": str(c / "triton"),
            "CUDA_CACHE_PATH": str(c / "cuda"), "PYTHONPYCACHEPREFIX": str(c / "pycache"), "DO_NOT_TRACK": "1", "HF_HUB_OFFLINE": "1", "PYTHONUTF8": "1"}


class Comfy:
    proc = None

    async def start(self, *extra):
        if self.proc and self.proc.poll() is None:
            return
        for f in (COMFY / "python_embeded/python.exe", Path(next(x for x in program() if x.endswith((".py", "ComfyUI"))))):
            if not f.exists():
                raise RuntimeError(f"ComfyUI cannot start, because {f} is missing. An antivirus program may have taken it away, or ComfyUI was not unpacked completely.")
        e = env()
        log = open(LOGS / "app" / "comfy.log", "w", encoding="utf8", errors="replace")
        self.proc = subprocess.Popen(
            [str(COMFY / "python_embeded/python.exe"), "-s", *program(), "--listen", "127.0.0.1", "--port", str(PORT), "--disable-auto-launch",
             "--windows-standalone-build", "--disable-all-custom-nodes", "--disable-metadata", "--output-directory", str(WORK / "out"), "--input-directory", str(WORK / "in"),
             "--temp-directory", str(WORK), "--user-directory", str(WORK / "user"), "--database-url", "sqlite:///:memory:", *extra],
            stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=e, cwd=str(COMFY), creationflags=hwmod.NO_WINDOW)
        adopt(self.proc)
        log.close()
        t0 = time.time()
        async with aiohttp.ClientSession() as s:
            while True:
                if self.proc.poll() is not None or time.time() - t0 > 240:
                    tail = (LOGS / "app" / "comfy.log").read_text("utf8", "replace")[-1500:]
                    await self.stop()
                    raise RuntimeError("The generator did not start.\n" + tail)
                try:
                    async with s.get(URL + "/system_stats", timeout=aiohttp.ClientTimeout(total=3)) as r:
                        if r.status == 200:
                            return
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    pass
                await asyncio.sleep(0.4)

    async def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            await asyncio.to_thread(self.proc.wait)
        self.proc = None

    async def info(self):
        async with aiohttp.ClientSession() as s, s.get(URL + "/object_info") as r:
            return await r.json()

    async def run(self, graph, progress=lambda done, total, node: None):
        """Queue one graph, follow it, return its files."""
        cid = uuid.uuid4().hex
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None)) as s, s.ws_connect(f"{URL}/ws?clientId={cid}", max_msg_size=0, heartbeat=None) as ws:
            async with s.post(URL + "/prompt", json={"prompt": graph, "client_id": cid}) as r:
                d = await r.json()
                if r.status != 200:
                    raise RuntimeError("The generator refused the job: " + json.dumps(d.get("node_errors") or d.get("error") or d)[:1500])
            pid = d["prompt_id"]
            async for m in ws:
                if m.type != aiohttp.WSMsgType.TEXT:
                    if m.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        break
                    continue
                e = json.loads(m.data)
                x = e.get("data") or {}
                if x.get("prompt_id") not in (None, pid):
                    continue
                if e["type"] == "progress":
                    progress(x["value"], x["max"], graph.get(str(x.get("node")), {}).get("class_type", ""))
                elif e["type"] == "executing" and x.get("node"):
                    progress(0, 0, graph.get(str(x["node"]).split(":")[0], {}).get("class_type", ""))
                elif e["type"] == "execution_error":
                    raise RuntimeError(f"{x.get('node_type')}: {str(x.get('exception_message', '')).strip()[:800]}")
                elif e["type"] == "execution_interrupted":
                    raise asyncio.CancelledError
                elif e["type"] == "execution_success" or e["type"] == "executing" and x.get("node") is None:
                    break
            if self.proc is None or self.proc.poll() is not None:
                raise RuntimeError("The generator stopped. " + (LOGS / "app" / "comfy.log").read_text("utf8", "replace")[-700:])
            async with s.get(f"{URL}/history/{pid}") as r:
                h = (await r.json())[pid]
        out = []
        for node in h["outputs"].values():
            for v in node.values():
                for f in v if isinstance(v, list) else []:
                    if isinstance(f, dict) and f.get("filename") and f.get("type") == "output":
                        out.append(WORK / "out" / f.get("subfolder", "") / f["filename"])
        return out
