"""Finds the GPU, memory and driver, and picks the llama.cpp build that works on this PC."""
import ctypes
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import psutil

from paths import BIN, CACHE, ROOT

NO_WINDOW = 0x08000000
SMI = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe")
NVML = os.path.join(os.path.dirname(SMI), "nvml.dll")
BUILDS = {"cuda13": ("llama-cuda13", "cudart13"), "cuda12": ("llama-cuda12", "cudart12"),
          "vulkan": ("llama-vulkan", None), "cpu": ("llama-cpu", None)}


def _run(args, env=None, timeout=60):
    try:
        r = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout, env=env,
                           creationflags=NO_WINDOW)
        return r.stdout + r.stderr
    except (OSError, subprocess.TimeoutExpired):
        return ""


LLAMA = Path(os.environ.get("VOSA_BINS") or BIN)  # the self-test of the updates puts a stand-in there


def build_env(build):
    """PATH that lets this build find its CUDA runtime on the SSD."""
    exe_dir, rt = BUILDS[build]
    env = dict(os.environ)
    env["PATH"] = ";".join([str(LLAMA / d) for d in (exe_dir, rt) if d] + [env["PATH"]])
    return env


def exe(build):
    return LLAMA / BUILDS[build][0] / "llama-server.exe"


def build_works(build, pattern):
    return exe(build).exists() and bool(re.search(pattern, _run([str(exe(build)), "--list-devices"], build_env(build))))


class _Nvml(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint), ("total", ctypes.c_ulonglong), ("reserved", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


_card = None  # (library, card) once it answered; False: ask nvidia-smi


def _nvml():
    """(used, total) in MB straight from the driver, or None. The same numbers as nvidia-smi, which is a program of its own that has to start each time; the window asks every 3 seconds."""
    global _card
    try:
        if _card is None:
            lib, card = ctypes.CDLL(NVML), ctypes.c_void_p()
            if lib.nvmlInit_v2() or lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(card)):
                raise OSError("no card")
            _card = lib, card
        lib, card = _card
        m = _Nvml(version=ctypes.sizeof(_Nvml) | 2 << 24)
        if lib.nvmlDeviceGetMemoryInfo_v2(card, ctypes.byref(m)) or not m.total:
            raise OSError("no answer")
        return m.used // 2**20, m.total // 2**20
    except (OSError, AttributeError, TypeError):  # no NVIDIA card, an old driver, or the driver was renewed while VOSA runs
        _card = False
        return None


def _card_facts():
    """(name, driver, CUDA version) in one go: from the driver itself, or from two starts of nvidia-smi."""
    if _card:
        try:
            lib, card = _card
            name, driver, v = ctypes.create_string_buffer(96), ctypes.create_string_buffer(80), ctypes.c_int()
            if not (lib.nvmlDeviceGetName(card, name, 96) or lib.nvmlSystemGetDriverVersion(driver, 80) or lib.nvmlSystemGetCudaDriverVersion_v2(ctypes.byref(v))) and name.value and v.value > 0:
                return name.value.decode("utf8", "replace").strip(), driver.value.decode("utf8", "replace").strip(), float(f"{v.value // 1000}.{v.value % 1000 // 10}")
        except (OSError, AttributeError, TypeError):
            pass  # an old driver does not know one of them
    lines = _run([SMI, "--query-gpu=name,driver_version", "--format=csv,noheader"]).strip().splitlines()
    name, driver = [x.strip() for x in (lines or [","])[0].split(",")][:2]
    m = re.search(r"CUDA (?:UMD )?Version:\s*([0-9.]+)", _run([SMI]))
    return name, driver, float(m[1]) if m else 0.0


def gpu_memory():
    """(used, total) in MB for the first NVIDIA card, or (0, 0)."""
    if _card is not False and (got := _nvml()):
        return got
    out = _run([SMI, "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"], timeout=10)
    m = re.match(r"\s*(\d+),\s*(\d+)", out)
    return (int(m[1]), int(m[2])) if m else (0, 0)


FOUND = CACHE / "builds.json"  # which build worked on which PC


def _key(name, driver, cuda):
    """Everything that decides which build works: another driver, card or engine file is a new question."""
    files = []
    for b in BUILDS:
        try:
            s = exe(b).stat()
            files.append([b, s.st_size, int(s.st_mtime)])
        except OSError:
            files.append([b, 0, 0])
    return json.dumps([name, driver, cuda, files])


def _found():
    try:
        d = json.loads(FOUND.read_text("utf8"))
        return {k: v for k, v in d.items() if isinstance(v, dict) and isinstance(v.get("build"), str)}
    except Exception:  # whatever stands in it: the builds are tried again
        return {}


def _try_builds(total, cuda):
    if total and cuda >= 13.0 and build_works("cuda13", "CUDA0"):
        return "cuda13"
    if total and cuda >= 12.4 and build_works("cuda12", "CUDA0"):
        return "cuda12"
    return "vulkan" if build_works("vulkan", r"Vulkan0.*" if total else r"Vulkan0.*(Radeon|AMD|Arc)") else "cpu"


def detect():
    """What this PC has. The build is the one that worked here the last time, so that the window does not wait for a trial of the engine; recheck() tries it again once the window is there."""
    limit = int(os.environ.get("VOSA_VRAM_LIMIT_MB") or 0)  # school-PC profile for the tests
    used, total = gpu_memory()
    name = driver = ""
    cuda = 0.0
    if total:
        name, driver, cuda = _card_facts()
    pc = os.environ.get("COMPUTERNAME", "")
    old = _found().get(pc) or {}
    remembered = old.get("key") == _key(name, driver, cuda) and old.get("build") in BUILDS
    hw = {"gpu": name or "no NVIDIA card", "driver": driver, "cuda": cuda, "build": "cpu", "vram_mb": 0, "vram_real_mb": total, "limited": bool(limit)}
    _use(hw, old["build"] if remembered else _try_builds(total, cuda), limit)
    hw["sure"] = not remembered
    if not remembered:
        _keep(hw, pc)
    ram = psutil.virtual_memory().total // 2**20
    return {**hw, "ram_mb": ram, "cores": psutil.cpu_count(logical=False) or 4, "computer": pc}


def _use(hw, build, limit=None):
    limit = int(os.environ.get("VOSA_VRAM_LIMIT_MB") or 0) if limit is None else limit
    vram = min(hw["vram_real_mb"], limit) if limit else hw["vram_real_mb"]
    hw["build"], hw["vram_mb"] = build, vram if build != "cpu" else 0


def _keep(hw, pc):
    name = hw["gpu"] if hw["vram_real_mb"] else ""
    try:
        tmp = FOUND.with_suffix(".tmp")
        tmp.write_text(json.dumps({**_found(), pc: {"key": _key(name, hw["driver"], hw["cuda"]), "build": hw["build"]}}), "utf8")
        os.replace(tmp, FOUND)
    except OSError:
        pass  # the next start tries the builds again


def recheck(hw):
    """The trial that detect() left out. hw is changed in place when another build works now, for example after an antivirus took a file away. True when it changed."""
    if hw["sure"]:
        return False
    was, now = hw["build"], _try_builds(hw["vram_real_mb"], hw["cuda"])
    hw["sure"] = True
    if now != was:
        _use(hw, now)
        _keep(hw, hw["computer"])
    return now != was


def memory(hw):
    used, total = gpu_memory() if hw["build"] != "cpu" else (0, 0)
    vm = psutil.virtual_memory()
    d = shutil.disk_usage(ROOT)
    return {"vram_used_mb": used, "vram_total_mb": hw["vram_mb"], "vram_real_mb": total,
            "ram_used_mb": (vm.total - vm.available) // 2**20, "ram_total_mb": vm.total // 2**20,
            "disk_free_gb": round(d.free / 1e9), "drive": ROOT.drive}
