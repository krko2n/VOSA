"""Fills bin/ on an empty Windows PC with what VOSA's tests need, for .github/workflows/windows.yml. Everything comes from its maker; the only language model is a tiny one.
Runs with any Python; needs the program gh and GH_TOKEN.
cloud-setup.py voice: also hearing and speaking, 1 GB more.
cloud-setup.py small: VOSA's own small model (Gemma 4 E4B, 6 GB) instead of the tiny one, for .github/workflows/real-model.yml. everyday: VOSA's everyday model in 3 bits, 28 GB."""
import hashlib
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


def newest(repo, end):
    """The newest file with this end of its name: some releases have none for Windows, or not yet."""
    out = subprocess.run(["gh", "api", f"repos/{repo}/releases?per_page=30"], check=True, capture_output=True, text=True, encoding="utf8").stdout
    for r in json.loads(out):
        if a := next((a["name"] for a in r["assets"] if a["name"].endswith(end)), None):
            return release(repo, a, r["tag_name"])
    raise SystemExit(f"{repo}: no {end} in the last 30 releases")


def fetch(url, to):
    print(">", url, flush=True)
    to.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=300) as a, open(to, "wb") as b:
        shutil.copyfileobj(a, b, 2**20)


def model(repo, name, to):
    """A file of a model, checked against the SHA-256 that its page names. The first part of the name is enough when only one file fits."""
    page = f"https://huggingface.co/api/models/{repo}/tree/main?recursive=1"
    print(">", page, flush=True)
    all_ = [f for f in json.load(urllib.request.urlopen(page, timeout=60)) if f["type"] == "file"]
    fits = [f for f in all_ if f["path"].split("/")[-1].lower() == name.lower()] or [f for f in all_ if name.lower() in f["path"].lower() and f["path"].endswith(".gguf")]
    if len(fits) != 1:
        raise SystemExit(f"{repo}: {len(fits)} files fit {name}: {[f['path'] for f in all_]}")
    fetch(f"https://huggingface.co/{repo}/resolve/main/{fits[0]['path']}", to)
    with open(to, "rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != fits[0]["lfs"]["oid"]:
            raise SystemExit(f"{to.name} is not the file that its page describes")


def real(everyday):
    """Models that VOSA is used with. They also stand under the everyday name when the everyday one is not here, because the tests ask for it."""
    import catalog
    llm = R.parent / "Models/LLM"
    small, eyes = (llm / x for x in catalog.KNOWN["gemma-4-e4b"][1:3])
    repo = "google/gemma-4-E4B-it-qat-q4_0-gguf"
    for f, name in ((small, small.name), (eyes, "mmproj")):
        f.unlink(missing_ok=True)
        model(repo, name, f)
    big, sees = (llm / x for x in catalog.KNOWN["qwen4-35b"][1:3])
    for f in (big, sees):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.unlink(missing_ok=True)
    if everyday:
        main_, see = (llm / x for x in catalog.KNOWN["qwen4-small"][1:3])
        model("ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF", main_.name, main_)
        whole = "unsloth/Qwen4-35B-A3B-GGUF"  # the word table is the same file for every size, under the name each one expects
        model(whole, big.name.replace("-00001-", "-00002-"), main_.with_name(main_.name.replace("-00001-", "-00002-")))
        model(whole, "mmproj-F16.gguf", see)
    else:
        os.link(small, big)
        os.link(eyes, sees)


def unzip(f, to):
    with zipfile.ZipFile(f) as z:
        z.extractall(to)


def first():
    for d in (BIN, DL):
        d.mkdir(exist_ok=True)
    run(shutil.which("tar", path=r"C:\Windows\System32"), "-xf", release("astral-sh/python-build-standalone", "cpython-3.12.*-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"), "-C", BIN)
    run(PY, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--only-binary=:all:", "-r", R / "requirements.txt")


def voice():
    """Hearing, speaking and the ear for his name: what Jarvis needs."""
    from voice import VOICES
    hub = "https://huggingface.co"
    d = DL / "whisper"
    unzip(newest("ggml-org/whisper.cpp", "whisper-bin-x64.zip"), d)
    shutil.copytree(next(d.rglob("whisper-server.exe")).parent, BIN / "whisper", dirs_exist_ok=True)
    fetch(f"{hub}/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin", BIN / "whisper/ggml-large-v3-turbo-q5_0.bin")
    k = f"{hub}/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/main"
    fetch(f"{k}/onnx/model.onnx", BIN / "kokoro/model.onnx")
    for v in VOICES:
        fetch(f"{k}/voices/{v}.bin", BIN / f"kokoro/{v}.bin")
    for end in ("", ".json"):
        fetch(f"{hub}/rhasspy/piper-voices/resolve/main/cs/cs_CZ/jirka/medium/cs_CZ-jirka-medium.onnx{end}", BIN / f"piper/cs_CZ-jirka-medium.onnx{end}")
    (BIN / "wake").mkdir(exist_ok=True)
    shutil.copy(newest("livekit/livekit-wakeword", "hey_jarvis.onnx"), BIN / "wake/hey_jarvis.onnx")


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
    unzip(newest("ggml-org/llama.cpp", "-bin-win-cpu-x64.zip"), BIN / "llama-cpu")
    tiny = R / "cache/testmodels/Qwen3-0.6B-Q8_0.gguf"  # the test of the updates cuts its fixture from this one
    fetch("https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/resolve/main/Qwen3-0.6B-Q8_0.gguf", tiny)
    sys.path.insert(0, str(R / "server"))
    import catalog
    for i in ("qwen4-35b", "gemma-4-e4b", "coder-next"):  # the tests expect the everyday, the quick and the coding model: here all are this tiny one, which answers badly but is real
        f = R.parent / "Models/LLM" / catalog.KNOWN[i][1]
        f.parent.mkdir(parents=True, exist_ok=True)
        f.unlink(missing_ok=True)
        os.link(tiny, f)
    if {"small", "everyday"} & set(sys.argv):
        real("everyday" in sys.argv)
    if "voice" in sys.argv:
        voice()
    (R.parent / "Output").mkdir(exist_ok=True)
    run(PY, "-I", R / "tools/build-window.py")


if __name__ == "__main__":
    os.chdir(R)
    if Path(sys.executable).resolve() != PY.resolve():  # VOSA's own Python first: the rest needs its packages
        first()
        sys.exit(subprocess.run([str(PY), "-X", "utf8", str(Path(__file__).resolve()), *sys.argv[1:]]).returncode)
    main()
