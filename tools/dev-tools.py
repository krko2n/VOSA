"""Puts the portable coding tools into bin/dev, so that VOSA's coding does not depend on what a PC has. Usage: dev-tools.py unpack | npm | python | go | list
Single programs go to bin/dev/bin, bigger kits into their own folder. bin/dev/tools.json says what is there; server/paths.py reads it."""
import json, os, shutil, subprocess, sys, tarfile, time, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
DEV = (ROOT / "bin/dev").resolve()
SRC = Path(os.environ.get("VOSA_DEV_SRC") or ROOT.parent / "VOSA/downloads/dev")
NONE = 0x08000000
# archive starts with -> (folder in bin/dev, program inside or None for all, new name)
ONE = {"shellcheck-": "shellcheck.exe", "golangci-lint-": "golangci-lint.exe", "ninja-win": "ninja.exe", "actionlint": "actionlint.exe", "app-x86_64": "ast-grep.exe", "fd-": "fd.exe",
       "duckdb": "duckdb.exe", "pandoc-": "pandoc.exe", "typst-": "typst.exe", "rust-analyzer-": "rust-analyzer.exe", "sqlite-tools": "sqlite3.exe"}
KIT = {"llvm-mingw-": "llvm-mingw", "cmake-": "cmake", "PowerShell-": "pwsh", "Godot_": "godot", "go1.": "go", "OpenJDK": "jdk", "dotnet-sdk": "dotnet", "apache-maven": "maven", "php-": "php"}
RAW = {"jq-windows": "jq.exe", "shfmt_": "shfmt.exe"}
RUST = ("rustc-", "rust-std-", "cargo-", "clippy-", "rustfmt-")
NPM = ["typescript", "eslint", "prettier", "vitest", "esbuild", "basedpyright", "typescript-language-server", "vscode-langservers-extracted", "yaml-language-server"]
PIP = ["ruff", "pytest", "hypothesis", "coverage", "mypy", "debugpy"]


def safe(name):
    p = Path(name.replace("\\", "/"))
    return not p.is_absolute() and ".." not in p.parts and ":" not in name


def kit(f, name):
    """A whole archive into bin/dev/<name>; a single folder around everything is left out."""
    to = DEV / name
    if (to / ".done").exists():
        return "is there"
    shutil.rmtree(to, ignore_errors=True)
    with zipfile.ZipFile(f) as z:
        names = [i for i in z.infolist() if not i.is_dir()]
        if not all(safe(i.filename) for i in names):
            raise RuntimeError(f"{f.name}: a path leads out of the folder")
        top = {i.filename.split("/")[0] for i in names}
        cut = len(next(iter(top))) + 1 if len(top) == 1 and all("/" in i.filename for i in names) else 0
        for i in names:
            p = to / i.filename[cut:]
            p.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as a, open(p, "wb") as b:
                shutil.copyfileobj(a, b, 2**20)
    (to / ".done").write_text(f.name, "utf8")
    return f"{len(names)} files"


def one(f, exe):
    with zipfile.ZipFile(f) as z:
        i = next(i for i in z.infolist() if i.filename.replace("\\", "/").split("/")[-1].lower() == exe)
        with z.open(i) as a, open(DEV / "bin" / exe, "wb") as b:
            shutil.copyfileobj(a, b, 2**20)
    return exe


def rust(files):
    """The parts of Rust, put together the way its own installer does it."""
    to = DEV / "rust"
    if (to / ".done").exists():
        return "is there"
    shutil.rmtree(to, ignore_errors=True)
    n = 0
    for f in files:
        with tarfile.open(f, "r:xz") as t:
            for m in t:
                part = m.name.split("/")
                if not m.isfile() or not safe(m.name) or len(part) < 3 or part[1] == "rust-docs" or part[2] == "manifest.in":
                    continue
                p = to / "/".join(part[2:])
                p.parent.mkdir(parents=True, exist_ok=True)
                with t.extractfile(m) as a, open(p, "wb") as b:
                    shutil.copyfileobj(a, b, 2**20)
                n += 1
    (to / ".done").write_text(" ".join(f.name for f in files), "utf8")
    return f"{n} files"


def unpack():
    (DEV / "bin").mkdir(parents=True, exist_ok=True)
    files = sorted(SRC.iterdir())
    for f in files:
        for table, do in ((ONE, one), (KIT, kit)):
            k = next((k for k in table if f.name.startswith(k)), None)
            if k and f.suffix == ".zip":
                print(f"{f.name}: {do(f, table[k])}", flush=True)
        k = next((k for k in RAW if f.name.startswith(k)), None)
        if k:
            shutil.copyfile(f, DEV / "bin" / RAW[k])
            print(f"{f.name}: {RAW[k]}", flush=True)
    parts = [f for f in files if f.name.startswith(RUST)]
    if len(parts) == len(RUST):
        print("rust:", rust(parts), flush=True)
    g = next((DEV / "godot").glob("Godot*console.exe"), None)
    if g and not (DEV / "godot/godot.exe").exists():  # the short name; the console version starts the program next to it
        (DEV / "bin/godot.cmd").write_text(f'@"%~dp0..\\godot\\{g.name}" %*\n', "utf8")
        (DEV / "bin/godot").write_bytes(f'#!/bin/sh\nexec "$(dirname "$0")/../godot/{g.name}" "$@"\n'.encode())
    ini = DEV / "php/php.ini"
    if (DEV / "php/php.exe").exists() and not ini.exists():
        ini.write_text('extension_dir = "ext"\n' + "".join(f"extension={x}\n" for x in ("curl", "fileinfo", "gd", "intl", "mbstring", "openssl", "pdo_sqlite", "sqlite3", "zip")), "utf8")


def env():
    import paths
    return paths.tool_env()


def npm():
    """The JavaScript tools with their exact versions; npm checks every file against the hash in the register. No install scripts run."""
    d = DEV / "node"
    d.mkdir(parents=True, exist_ok=True)
    if not (d / "package.json").exists():
        (d / "package.json").write_text('{"name": "vosa-dev", "private": true}', "utf8")
    subprocess.run(["npm.cmd", "install", "--ignore-scripts", "--save-exact", *NPM], cwd=d, env=env(), check=True, shell=False, creationflags=NONE)


def python():
    """The Python tools in a folder of their own (this Python is not to be changed by pip), every file checked against its published hash. The start files get no fixed path, because the drive letter changes."""
    py, e, plan = str(ROOT / "bin/python/python.exe"), env(), ROOT / "temp/dev-python.json"
    subprocess.run([py, "-m", "pip", "install", "--dry-run", "--quiet", "--ignore-installed", "--only-binary=:all:", "--target", str(DEV / "py"), "--report", str(plan), *PIP], env=e, check=True)
    got = [(x["metadata"]["name"], x["metadata"]["version"], x["download_info"]) for x in json.loads(plan.read_text("utf8"))["install"]]
    need = plan.with_suffix(".txt")
    need.write_text("".join(f"{n}=={v} --hash=sha256:{d['archive_info']['hashes']['sha256']}\n" for n, v, d in got), "utf8")
    shutil.rmtree(DEV / "py", ignore_errors=True)
    subprocess.run([py, "-m", "pip", "install", "--quiet", "--only-binary=:all:", "--require-hashes", "--no-deps", "--target", str(DEV / "py"), "-r", str(need)], env=e, check=True)
    (ROOT / "bin/python/Lib/site-packages/vosa-dev.pth").write_text("../../../dev/py\n", "utf8")  # at the end of the search path: VOSA's own packages win
    with open(ROOT / "logs/dl.txt", "a", encoding="utf8", newline="\n") as f:
        f.writelines(f"{time.strftime('%Y-%m-%d %H:%M')} {d['url']} -> bin/dev/py sha256 {d['archive_info']['hashes']['sha256']} ok\n" for _, _, d in got)
    shutil.copyfile(next((DEV / "py").rglob("ruff.exe")), DEV / "bin/ruff.exe")
    for name in PIP[1:]:
        (DEV / f"bin/{name}.cmd").write_text(f'@"%~dp0..\\..\\python\\python.exe" -m {name} %*\n', "utf8")
        (DEV / f"bin/{name}").write_bytes(f'#!/bin/sh\nexec "$(dirname "$0")/../../python/python.exe" -m {name} "$@"\n'.encode())
    print("python:", ", ".join(f"{n} {v}" for n, v, _ in got), flush=True)


def go():
    """gopls comes only as source: built with our own Go."""
    e = {**env(), "GOBIN": str(DEV / "bin"), "GOPATH": str(ROOT / "temp/go-build"), "GOTOOLCHAIN": "local"}
    subprocess.run([str(DEV / "go/bin/go.exe"), "install", "golang.org/x/tools/gopls@latest"], env=e, check=True, creationflags=NONE)
    subprocess.run([str(DEV / "go/bin/go.exe"), "clean", "-modcache"], env=e, creationflags=NONE)
    shutil.rmtree(ROOT / "temp/go-build", ignore_errors=True)


def size():
    """What is there, for the list and for the words the model reads."""
    have = {}
    for d in sorted(x for x in DEV.iterdir() if x.is_dir()):
        n = [f.stat().st_size for f in d.rglob("*") if f.is_file()]
        have[d.name] = {"mb": round(sum(n) / 1e6), "files": len(n)}
        print(f"{d.name:12} {sum(n) / 1e6:8.0f} MB {len(n):6} files")
    (DEV / "tools.json").write_text(json.dumps({"programs": sorted(f.name for f in (DEV / "bin").iterdir() if f.suffix in (".exe", ".cmd")), "folders": have, "from": sorted(f.name for f in SRC.iterdir()) if SRC.is_dir() else []}, indent=1), "utf8")


if __name__ == "__main__":
    {"unpack": unpack, "npm": npm, "python": python, "go": go, "list": size}[sys.argv[1]]()
