"""Every path VOSA uses, relative to its own folder, because the drive letter changes between PCs."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AI = ROOT.parent
BIN = ROOT / "bin"
UI = ROOT / "ui"
RUN = ROOT / "run"
DATA = Path(os.environ.get("VOSA_DATA") or ROOT / "data")
TEMP = ROOT / "temp"
CACHE = ROOT / "cache"
HOME = ROOT / "home"
LOGS = ROOT / "logs"
SCRATCH = TEMP / "low"
OUTPUT = Path(os.environ.get("VOSA_OUTPUT") or AI / "Output")
MODELS_LLM = Path(os.environ.get("VOSA_MODELS") or AI / "Models" / "LLM")
MODELS_VOICE = AI / "Models" / "Voice"
COMFY = AI / "ComfyUI" / "ComfyUI_windows_portable"
PYTHON = BIN / "python" / "python.exe"
NODE_DIR = next(iter((BIN / "node").glob("node-*")), BIN / "node")
SYSTEM_DRIVE = os.environ.get("SystemDrive", "C:").upper()

for d in (RUN, DATA, TEMP, CACHE, HOME, LOGS / "app", SCRATCH):
    d.mkdir(parents=True, exist_ok=True)
BASH = BIN / "git/usr/bin/bash.exe"
DEV = BIN / "dev"  # the portable coding tools (tools/dev-tools.py)


def dev_env(home):
    """(folders for PATH, environment) of the portable coding tools that are there. Their caches stay in the home folder of the sandbox."""
    has = lambda n: (DEV / n).is_dir()
    dirs = [DEV / d for n, d in (("bin", "bin"), ("node", "node/node_modules/.bin"), ("llvm-mingw", "llvm-mingw/bin"), ("cmake", "cmake/bin"), ("go", "go/bin"), ("rust", "rust/bin"),
                                 ("jdk", "jdk/bin"), ("maven", "maven/bin"), ("dotnet", "dotnet"), ("php", "php"), ("pwsh", "pwsh")) if has(n)]
    e = {}
    if has("go"):
        e |= {"GOROOT": str(DEV / "go"), "GOPATH": str(home / "go"), "GOCACHE": str(home / ".cache/go"), "GOTOOLCHAIN": "local", "GOFLAGS": "-modcacherw"}
    if has("rust"):
        e |= {"CARGO_HOME": str(home / ".cargo")}
    if has("dotnet"):
        e |= {"DOTNET_ROOT": str(DEV / "dotnet"), "DOTNET_CLI_HOME": str(home), "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1", "DOTNET_GENERATE_ASPNET_CERTIFICATE": "false",
              "DOTNET_ADD_GLOBAL_TOOLS_TO_PATH": "false", "NUGET_PACKAGES": str(home / ".nuget/packages")}  # ADD_GLOBAL_TOOLS: otherwise it writes to the PATH of the PC
    if has("jdk"):
        e |= {"JAVA_HOME": str(DEV / "jdk"), "MAVEN_OPTS": "-Dmaven.repo.local=" + (home / ".m2/repository").as_posix()}
    if has("pwsh"):
        e |= {"POWERSHELL_TELEMETRY_OPTOUT": "1", "POWERSHELL_UPDATECHECK": "Off"}
    return dirs, e


def tool_env():
    """Environment for everything VOSA starts: profile, temp and caches stay on the SSD."""
    e = dict(os.environ)
    home = HOME / "low"
    for sub in ("", "AppData/Roaming", "AppData/Local", ".config", ".cache"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    e.update({
        "HOME": str(home), "USERPROFILE": str(home),
        "APPDATA": str(home / "AppData/Roaming"), "LOCALAPPDATA": str(home / "AppData/Local"),
        "TEMP": str(SCRATCH), "TMP": str(SCRATCH),
        "XDG_CONFIG_HOME": str(home / ".config"), "XDG_CACHE_HOME": str(home / ".cache"),
        "npm_config_cache": str(home / ".cache/npm"), "npm_config_update_notifier": "false",
        "npm_config_fund": "false", "npm_config_audit": "false",
        "PIP_CACHE_DIR": str(home / ".cache/pip"), "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PYTHONPYCACHEPREFIX": str(home / ".cache/pycache"), "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1",
        "GIT_CONFIG_NOSYSTEM": "1", "DO_NOT_TRACK": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
    })
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    git = BIN / "git"
    dev, more = dev_env(home)
    e.update(more)
    e["PATH"] = ";".join(str(p) for p in (
        PYTHON.parent, PYTHON.parent / "Scripts", NODE_DIR, git / "cmd", git / "usr/bin",
        next(iter((BIN / "rg").glob("ripgrep-*")), BIN / "rg"), *dev,
        Path(sysroot) / "System32", Path(sysroot), Path(sysroot) / "System32/WindowsPowerShell/v1.0"))
    return e
