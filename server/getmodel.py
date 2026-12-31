"""Get a new model: from Hugging Face into AI\\Models\\LLM, checked against the published SHA-256 before it appears in the list."""
import asyncio
import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path

import aiohttp
from aiohttp import web

import catalog
from paths import MODELS_LLM

HUB = os.environ.get("VOSA_HUB") or "https://huggingface.co"
TARGET = Path(os.environ.get("VOSA_MODELS_NEW") or MODELS_LLM)


NO_NET = "Hugging Face cannot be reached. Is there a connection to the internet?"


def install(app):
    jobs = app.downloads = {}

    async def tree(repo):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as s, s.get(f"{HUB}/api/models/{repo}/tree/main?recursive=true") as r:
                if r.status != 200:
                    raise ValueError(f"There is no public model {repo} (answer {r.status}).")
                return await r.json(content_type=None)
        except (aiohttp.ClientError, OSError):
            raise ValueError(NO_NET) from None

    def free():
        TARGET.mkdir(parents=True, exist_ok=True)  # a fresh VOSA has no Models folder yet
        return shutil.disk_usage(TARGET).free

    async def look(req):
        t = req.query["repo"].strip()
        m = re.search(r"(?:https?://[^/]+/|(?:www\.)?(?:huggingface\.co|hf\.co)/)?([\w.\-]+/[\w.\-]+)", t)
        if not m:
            raise ValueError("Write it as owner/name, or paste the page address from Hugging Face.")
        repo, files = m[1], {}
        for f in await tree(repo):
            sha = (f.get("lfs") or {}).get("oid")
            if f["path"].lower().endswith(".gguf") and sha:
                k = re.sub(r"-\d{5}-of-\d{5}", "", f["path"])
                files.setdefault(k, []).append({"path": f["path"], "size": f["size"], "sha256": sha})
        vis = sorted((k for k in files if "mmproj" in k.lower()), key=lambda k: ("f16" not in k.lower(), k))
        out = [{"name": k, "size": sum(p["size"] for p in v), "parts": v} for k, v in files.items() if "mmproj" not in k.lower()]
        if not out:
            raise ValueError("This page has no GGUF file with a published SHA-256. VOSA only takes files it can check.")
        return web.json_response({"repo": repo, "files": sorted(out, key=lambda f: f["size"]), "vision": files[vis[0]][0] if vis else None, "free": free(),
                                  "ram": app.hw["ram_mb"] * 2**20, "vram": app.hw["vram_mb"] * 2**20})

    async def fetch(job):
        folder = TARGET / job["id"]
        part_dir = TARGET / f".{job['id']}.part"
        part_dir.mkdir(parents=True, exist_ok=True)
        note = part_dir / "job.json"  # what is needed to go on after VOSA was closed
        note.write_text(json.dumps({k: job[k] for k in ("repo", "parts", "size")}), "utf8")
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_read=90)) as s:
                for p in job["parts"]:
                    to, h = part_dir / Path(p["path"]).name, hashlib.sha256()
                    have = to.stat().st_size if to.exists() else 0
                    if have > p["size"]:
                        have = 0
                    if have:
                        await asyncio.to_thread(lambda: [h.update(c) for c in iter(lambda f=open(to, "rb"): f.read(2**22), b"")])
                        job["done"] += have
                    if have < p["size"]:
                        async with s.get(f"{HUB}/{job['repo']}/resolve/main/{p['path']}", headers={"Range": f"bytes={have}-"} if have else {}) as r:
                            if r.status not in (200, 206):
                                raise ValueError(f"The download answered {r.status}.")
                            if have and r.status == 200:
                                h, job["done"], have = hashlib.sha256(), job["done"] - have, 0
                            with open(to, "ab" if have else "wb") as f:
                                async for c in r.content.iter_chunked(2**20):
                                    await asyncio.to_thread(f.write, c)
                                    h.update(c)
                                    job["done"] += len(c)
                                    if time.time() - job["told"] > 0.5:
                                        job["told"] = time.time()
                                        app.emit("download", shown(job))
                    if h.hexdigest() != p["sha256"]:
                        to.unlink()
                        raise ValueError(f"{Path(p['path']).name} does not match its published SHA-256, so it was deleted.")
            note.unlink()
            part_dir.rename(folder)
            app.models.models = catalog.load()
            job["state"] = "done"
            app.emit("models", list(app.models.models.values()))
            if any(Path(m["file"]).parent.name == job["id"] for m in app.models.models.values()):
                app.emit("model_ready", {"id": job["id"]})
            else:
                job.update(state="bad", error="It came over whole, but it is no language model that VOSA can read.")
        except asyncio.CancelledError:
            job.update(state="stopped", error="Stopped. Go on continues from here.")
        except (aiohttp.ClientError, asyncio.TimeoutError):
            job.update(state="failed", error="The connection broke off. Go on continues from here.")
        except Exception as e:
            job.update(state="failed", error=str(e) or type(e).__name__)
            if part_dir.exists() and not any(x != note for x in part_dir.iterdir()):
                shutil.rmtree(part_dir, ignore_errors=True)
        app.emit("download", shown(job))

    def shown(j):
        return {k: j[k] for k in ("id", "repo", "size", "done", "state", "error")}

    for p in TARGET.glob(".*.part/job.json"):  # begun and not finished when VOSA was closed
        try:
            j, name = json.loads(p.read_text("utf8")), p.parent.name[1:-5]
            jobs[name] = {"id": name, "repo": j["repo"], "parts": j["parts"], "size": j["size"], "done": sum(x.stat().st_size for x in p.parent.iterdir() if x != p), "state": "stopped", "error": "Not finished yet.", "told": 0}
        except (OSError, ValueError, KeyError):
            continue

    async def post(req):
        d = await req.json()
        if d["do"] in ("stop", "again", "drop"):
            j = jobs.get(d["id"])
            if not j:
                raise ValueError("This download is not there any more.")
            if d["do"] != "again":
                if t := j.get("task"):
                    t.cancel()
                    await asyncio.wait([t])
                if d["do"] == "drop" and j["state"] != "done":
                    await asyncio.to_thread(shutil.rmtree, TARGET / (j["id"] if j["state"] == "bad" else f".{j['id']}.part"), True)
                    if j["state"] == "bad":
                        app.models.models = catalog.load()
                        app.emit("models", list(app.models.models.values()))
                    jobs.pop(j["id"], None)
                    app.emit("download", {**shown(j), "state": "gone"})
                return web.json_response({})
            d = {"repo": j["repo"], "name": j["id"] + ".gguf", "parts": j["parts"]}
        name = re.sub(r"[^\w.\-]", "-", Path(d["name"]).stem)
        have = {Path(p["path"]).name for p in d["parts"]}
        name = next((Path(k[1]).parent.name for k in catalog.KNOWN.values() if Path(k[1]).name in have), name)  # one that VOSA knows gets its place, and with it its name and its job in Auto
        size = sum(p["size"] for p in d["parts"])
        if (TARGET / name).exists():
            raise ValueError(f"{name} is already on this SSD.")
        if name in jobs and jobs[name]["state"] == "running":
            raise ValueError("This model is already on its way.")
        if size + 2 * 2**30 > free():
            raise ValueError("There is not enough free space on the SSD.")
        if any(not re.fullmatch(r"[0-9a-f]{64}", p.get("sha256") or "") or ".." in p["path"] for p in d["parts"]):
            raise ValueError("Every file needs its published SHA-256.")
        jobs[name] = {"id": name, "repo": d["repo"], "parts": d["parts"], "size": size, "done": 0, "state": "running", "error": "", "told": 0}
        jobs[name]["task"] = asyncio.create_task(fetch(jobs[name]))
        return web.json_response(shown(jobs[name]))
    app.web.router.add_get("/api/hub", look)
    app.web.router.add_get("/api/downloads", lambda r: _a([shown(j) for j in jobs.values()]))
    app.web.router.add_post("/api/hub", post)


async def _a(d):
    return web.json_response(d)
