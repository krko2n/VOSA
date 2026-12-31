"""Finds the GPU, memory and driver, and picks the llama.cpp build that works on this PC."""
import ctypes
import os
import re
import shutil
import subprocess
from pathlib import Path

import psutil

from paths import BIN, ROOT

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


def gpu_memory():
    """(used, total) in MB for the first NVIDIA card, or (0, 0)."""
    if _card is not False and (got := _nvml()):
        return got
    out = _run([SMI, "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"], timeout=10)
    m = re.match(r"\s*(\d+),\s*(\d+)", out)
    return (int(m[1]), int(m[2])) if m else (0, 0)


def detect():
    limit = int(os.environ.get("VOSA_VRAM_LIMIT_MB") or 0)  # school-PC profile for the tests
    used, total = gpu_memory()
    name = driver = ""
    cuda = 0.0
    if total:
        name, driver = [x.strip() for x in _run(
            [SMI, "--query-gpu=name,driver_version", "--format=csv,noheader"]).strip().splitlines()[0].split(",")][:2]
        m = re.search(r"CUDA (?:UMD )?Version:\s*([0-9.]+)", _run([SMI]))
        cuda = float(m[1]) if m else 0.0
    build = "cpu"
    if total and cuda >= 13.0 and build_works("cuda13", "CUDA0"):
        build = "cuda13"
    elif total and cuda >= 12.4 and build_works("cuda12", "CUDA0"):
        build = "cuda12"
    elif build_works("vulkan", r"Vulkan0.*" if total else r"Vulkan0.*(Radeon|AMD|Arc)"):
        build = "vulkan"
    vram = min(total, limit) if limit else total
    ram = psutil.virtual_memory().total // 2**20
    return {"gpu": name or "no NVIDIA card", "driver": driver, "cuda": cuda, "build": build,
            "vram_mb": vram if build != "cpu" else 0, "vram_real_mb": total, "limited": bool(limit),
            "ram_mb": ram, "cores": psutil.cpu_count(logical=False) or 4, "computer": os.environ.get("COMPUTERNAME", "")}


def memory(hw):
    used, total = gpu_memory() if hw["build"] != "cpu" else (0, 0)
    vm = psutil.virtual_memory()
    d = shutil.disk_usage(ROOT)
    return {"vram_used_mb": used, "vram_total_mb": hw["vram_mb"], "vram_real_mb": total,
            "ram_used_mb": (vm.total - vm.available) // 2**20, "ram_total_mb": vm.total // 2**20,
            "disk_free_gb": round(d.free / 1e9), "drive": ROOT.drive}
