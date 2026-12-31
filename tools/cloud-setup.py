"""Fills bin/ on an empty Windows PC with what VOSA's tests need, for .github/workflows/windows.yml. Everything comes from its maker; the only language model is a tiny one.
Runs with any Python; needs the program gh and GH_TOKEN."""
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

R = Path(__file__).resolve().parent.parent
BIN, DL = R / "bin", R / "downloads"
PY = BIN / "python" / "python.exe"


def run(*a, **k):
    print(">", *a, flush=True)
    subprocess.run([str(x) for x in a], check=True, **k)


def release(repo, pattern, tag=None):
    """The file of the newest release (or of this one) that fits the pattern."""
    d = DL / repo.replace("/", "-")
    shutil.rmtree(d, ignore_errors=True)
    run("gh", "release", "download", *([tag] if tag else []), "-R", repo, "-p", pattern, "-D", d)
    return sorted(d.iterdir())[0]


def llama():
    """The newest llama.cpp whose Windows files are there: a release appears before its files do."""
    out = subprocess.run(["gh", "api", "repos/ggml-org/llama.cpp/releases?per_page=30"], check=True, capture_output=True, text=True, encoding="utf8").stdout
    for r in json.loads(out):
        if a := next((a["name"] for a in r["assets"] if a["name"].endswith("-bin-win-cpu-x64.zip")), None):
            return release("ggml-org/llama.cpp", a, r["tag_name"])
    raise SystemExit("no llama.cpp for Windows in the last 30 releases")


def unzip(f, to):
    with zipfile.ZipFile(f) as z:
        z.extractall(to)


def first():
    for d in (BIN, DL):
        d.mkdir(exist_ok=True)
    run(shutil.which("tar", path=r"C:\Windows\System32"), "-xf", release("astral-sh/python-build-standalone", "cpython-3.12.*-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"), "-C", BIN)
    run(PY, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--only-binary=:all:", "-r", R / "requirements.txt")


def main():
    wv = DL / "webview2.nupkg"
    run(PY, R / "tools/fetch_nuget.py", "Microsoft.Web.WebView2", wv)
    unzip(wv, R / "temp/wv2")
    unzip(release("BurntSushi/ripgrep", "ripgrep-*-x86_64-pc-windows-msvc.zip"), BIN / "rg")
    git = release("git-for-windows/git", "PortableGit-*-64-bit.7z.exe")
    run(git, "-y", f"-o{BIN / 'git'}")
    node = Path(shutil.which("node")).parent
    shutil.copytree(node, BIN / "node" / "node-here", dirs_exist_ok=True)
    (BIN / "chess").mkdir(exist_ok=True)
    shutil.copy(release("fairy-stockfish/Fairy-Stockfish", "fairy-stockfish-largeboard_x86-64.exe", "fairy_sf_14"), BIN / "chess/fairy-stockfish.exe")
    (BIN / "llama-cpu").mkdir(exist_ok=True)
    unzip(llama(), BIN / "llama-cpu")
    tiny = R / "cache/testmodels/Qwen3-0.6B-Q8_0.gguf"  # the test of the updates cuts its fixture from this one
    tiny.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen("https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/resolve/main/Qwen3-0.6B-Q8_0.gguf", timeout=300) as a, open(tiny, "wb") as b:
        shutil.copyfileobj(a, b, 2**20)
    sys.path.insert(0, str(R / "server"))
    import catalog
    for i in ("qwen4-small", "gemma-4-e4b"):  # the tests expect the everyday and the quick model: here both are this tiny one, which answers badly but is real
        f = R.parent / "Models/LLM" / catalog.KNOWN[i][1]
        f.parent.mkdir(parents=True, exist_ok=True)
        f.unlink(missing_ok=True)
        os.link(tiny, f)
    (R.parent / "Output").mkdir(exist_ok=True)
    run(PY, "-I", R / "tools/build-window.py")


if __name__ == "__main__":
    os.chdir(R)
    if Path(sys.executable).resolve() != PY.resolve():  # VOSA's own Python first: the rest needs its packages
        first()
        sys.exit(subprocess.run([str(PY), "-X", "utf8", str(Path(__file__).resolve())]).returncode)
    main()
