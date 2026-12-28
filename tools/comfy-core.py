"""VOSA's own copy of ComfyUI's program code (about 50 MB), newer than the one in the ComfyUI folder, which stays as it is. It runs with that one's Python and reads its models in place.
comfy-core.py v0.49.0: git checks the code by its hash; the packages that need another version than the ones there go into bin/comfy/py, checked by their published hash."""
import json, re, shutil, subprocess, sys, time, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
TO, HAVE = (ROOT / "bin").resolve() / "comfy", ROOT.parent / "ComfyUI/ComfyUI_windows_portable/python_embeded/Lib/site-packages"
OWN = ("comfy-kitchen", "comfy-aimdo")  # what the program itself computes with; the web page parts are not used


def main(tag):
    src = ROOT.parent / f"VOSA/downloads/comfy/ComfyUI-{tag[1:]}"
    if not src.exists():
        subprocess.run(["git", "-c", "advice.detachedHead=false", "clone", "-q", "--depth", "1", "--branch", tag, "https://github.com/Comfy-Org/ComfyUI", str(src)], check=True)
    head = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    shutil.rmtree(TO, ignore_errors=True)
    shutil.copytree(src, TO / "ComfyUI", ignore=lambda d, names: {n for n in names if Path(d) == src and n in (".git", ".github", "tests", "tests-unit", "models", "input", "output", "custom_nodes", "blueprints", "docs")})  # only beside main.py: deeper there is code in folders with these names
    for d in ("models", "custom_nodes"):  # the program looks for these beside itself, even when it reads from another place
        (TO / "ComfyUI" / d).mkdir(exist_ok=True)
    log = [f"https://github.com/Comfy-Org/ComfyUI {tag} -> bin/comfy/ComfyUI git {head} ok"]
    for name in OWN:
        want = re.search(rf"(?m)^{name}==(\S+)", (src / "requirements.txt").read_text("utf8"))
        there = next((p.name.split("-")[1].removesuffix(".dist") for p in HAVE.glob(name.replace("-", "_") + "-*.dist-info")), "")
        if not want or want[1] == there:
            continue
        files = json.load(urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{want[1]}/json", timeout=60))["urls"]
        ver = f"cp3{re.search(r'python3(\d+)', ' '.join(p.name for p in HAVE.parents[1].glob('python3*.zip')))[1]}"
        f = next((x for x in files if x["filename"].endswith("win_amd64.whl") and (ver in x["filename"] or "abi3" in x["filename"])), None) or next(x for x in files if x["filename"].endswith("none-any.whl"))
        need = ROOT / "temp/comfy-need.txt"
        need.write_text(f"{name}=={want[1]} --hash=sha256:{f['digests']['sha256']}\n", "utf8")
        subprocess.run([str(HAVE.parents[1] / "python.exe"), "-m", "pip", "install", "--quiet", "--no-deps", "--no-cache-dir", "--only-binary=:all:", "--require-hashes", "--target", str(TO / "py"), "-r", str(need)], check=True)
        log.append(f"{f['url']} -> bin/comfy/py sha256 {f['digests']['sha256']} ok (there: {there})")
    with open(ROOT / "logs/dl.txt", "a", encoding="utf8", newline="\n") as o:
        o.writelines(f"{time.strftime('%Y-%m-%d %H:%M')} {x}\n" for x in log)
    print("\n".join(log))


if __name__ == "__main__":
    main(sys.argv[1])
