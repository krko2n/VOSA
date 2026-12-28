"""The language models on the SSD: names, jobs and sampling. Files are read in place, never copied or changed."""
import os
from pathlib import Path

from gguf_meta import facts
from paths import MODELS_LLM

QWEN = {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0}
SLOW = {"nemochonk"}  # bigger than the RAM: reads only about ten tokens a second, so Auto gives it short instructions
QUICK = {"temperature": 0.7, "top_p": 0.8}  # the maker's values for an answer without thinking
MISTRAL5 = {"temperature": 1.0, "top_p": 1.0, "min_p": 0.005, "top_k": 0}
CODER = {"temperature": 1.0, "top_p": 0.95, "top_k": 40}
# id: (shown name, main file, vision file, extra shard, job, sampling, uncensored, what it is good at)
KNOWN = {
    "qwen4-35b": ("Qwen4 35B-A3B", "Qwen4-35B-A3B-UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf",
                  "Qwen4-35B-A3B-UD-Q4_K_XL/mmproj-F16.gguf", "Qwen4-35B-A3B-engram/Qwen4-35B-A3B-engram-Q5_1.gguf_file",
                  "Everyday", QWEN, False, "Questions, writing, planning and everyday code. Reads images."),
    "qwen4-small": ("Qwen4 35B small", "Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf",
                    "Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS/mmproj-F16.gguf", "Qwen4-35B-A3B-engram/Qwen4-35B-A3B-engram-Q5_1.gguf_file",
                    "", QWEN, False, "The everyday model pressed to 3 bits: about three times as fast here."),
    "qwen4-abl-small": ("Qwen4 35B Abliterated small", "Qwen4-35B-A3B-Abliterated-GSQ-RCO-IQ3_XXS/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-abliterated-00001-of-00002.gguf",
                        "Qwen4-35B-A3B-Abliterated-GSQ-RCO-IQ3_XXS/mmproj-F16.gguf", None, "", QWEN, True, "The small everyday model without refusals, just as fast."),
    "qwen4-uncensored-small": ("Qwen4 35B Uncensored small", ".Qwen4-35B-A3B-Uncensored-AD-IQ3_S/Qwen4-35B-A3B-Uncensored-AD-IQ3_S-00001-of-00002.gguf",
                               "Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS/mmproj-F16.gguf", None, "", QWEN, True, "The same without refusals, twice as fast here."),
    "ornith-9b": ("Ornith 1.5 9B", "Ornith-1.5-9B-OBLITERATED-Q8_0/Ornith-1.5-9B-OBLITERATED-Q8_0.gguf",
                  "Ornith-1.5-9B-OBLITERATED-Q8_0/mmproj-Ornith-1.5-9B-bf16.gguf", None, "Voice and quick answers",
                  {"temperature": 0.6, "top_p": 0.95, "top_k": 20, "min_p": 0.0, "presence_penalty": 1.5}, True,
                  "Short answers and voice calls. The fastest one here."),
    "gemma-4-e4b": ("Gemma 4 E4B", "gemma-4-E4B-it-qat-q4_0/gemma-4-E4B_q4_0-it.gguf", "gemma-4-E4B-it-qat-q4_0/gemma-4-E4B-it-mmproj.gguf", None, "Voice and quick answers",
                    {"temperature": 1.0, "top_p": 0.95, "top_k": 64, "min_p": 0.0}, False, "Short answers, voice calls and PCs with little memory."),
    "coder-next": ("Qwen3-Coder-Next 80B", "Qwen3-Coder-Next-UD-Q4_K_XL/Qwen3-Coder-Next-UD-Q4_K_XL.gguf",
                   None, None, "Hard code", CODER, False, "Hard code work, when you can wait."),
    "nemochonk": ("Mistral 5 Nano 95B", "NemoChonk-Nano-95B-UD-Q4_K_XL/NemoChonk-Nano-95B-A7B-Preview-UD-Q4_K_XL-00001-of-00002.gguf",
                  "NemoChonk-Nano-95B-UD-Q4_K_XL/mmproj-F16.gguf", None, "", MISTRAL5, False, "Czech texts and hard logic, when you can wait a few minutes."),
    "inkling-2": ("Inkling-2-Mini", "Inkling-2-Mini-Uncensored-Q6_K/Inkling-2-Mini-Uncensored-AD-Q6_K.gguf",
                  "Inkling-2-Mini-Uncensored-Q6_K/mmproj-Inkling-2-Mini-Uncensored-F16.gguf", None, "Images and scans",
                  {}, True, "Reading photos, scans and screenshots."),
    "qwen4-35b-uncensored": ("Qwen4 35B Uncensored",
                             "Qwen4-35B-A3B-Uncensored-Q5_K_M/Qwen4-35B-A3B-Uncensored-AD-Q5_K_M-00001-of-00002.gguf",
                             "Qwen4-35B-A3B-Uncensored-Q5_K_M/mmproj-Qwen4-35B-A3B-F16.gguf", None, "No refusals", QWEN, True,
                             "The everyday model without refusals."),
    "coder-next-abliterated": ("Qwen3-Coder-Next 80B Abliterated",
                               "Qwen3-Coder-Next-abliterated-Q4_K_M/huihui-ai_Qwen3-Coder-Next-abliterated-Q4_K_M.gguf",
                               None, None, "", CODER, True, "The code model without refusals."),
}


MORE = [MODELS_LLM] + ([Path(os.environ["VOSA_MODELS_NEW"])] if os.environ.get("VOSA_MODELS_NEW") else [])  # the second one only in self-tests


# One model in several versions: the first one that is there does the work. The small ones answered 102 questions as well as the big ones, did the ten hard coding jobs, and are two to three times as fast (24 Dec 2026).
SAME = {"qwen4-35b": ("qwen4-small", "qwen4-35b"), "qwen4-35b-uncensored": ("qwen4-abl-small", "qwen4-uncensored-small", "qwen4-35b-uncensored"),
        "ornith-9b": ("gemma-4-e4b", "ornith-9b")}  # the small one for calls, checks and weak PCs: Gemma starts to speak after 2 s instead of 3.6, with better Czech and half the memory (28 Dec 2026)
if os.environ.get("VOSA_PREFER"):  # only in self-tests: this version first
    SAME = {k: tuple(sorted(v, key=lambda i: i != os.environ["VOSA_PREFER"])) for k, v in SAME.items()}


def here(models, mid):
    """The size of this model that is on the SSD."""
    return next((i for i in SAME.get(mid, (mid,)) if i in models), mid)


def family(mid):
    """The common name of both sizes."""
    return next((k for k, v in SAME.items() if mid in v), mid)


def _size(main):
    p = MODELS_LLM / main
    if "-00001-of-" in p.name:
        return sum(q.stat().st_size for q in p.parent.glob(p.name.split("-00001-of-")[0] + "-*-of-*.gguf"))
    return p.stat().st_size


def load():
    out, seen = {}, set()
    for mid, (name, main, vision, extra, job, sampling, unc, good) in KNOWN.items():
        p = MODELS_LLM / main
        if not p.exists():
            continue
        seen.add(p.parent.name)
        f = facts(str(p))
        if f["arch"] == "qwen3next" and f["kv_bytes_per_token"] > 24576:
            f["kv_bytes_per_token"] = 24576  # this file lacks the hybrid-attention field; same architecture as coder-next
        out[mid] = {"id": mid, "name": name, "file": main, "vision": vision if vision and (MODELS_LLM / vision).exists() else None,
                    "extra": extra if extra and (MODELS_LLM / extra).exists() else None, "job": job, "sampling": sampling,
                    "uncensored": unc, "good": good, "size": _size(main), **{k: f[k] for k in
                    ("arch", "ctx_train", "layers", "kv_bytes_per_token", "experts", "expert_mb", "mtp")}}
    # models added later with "Get a new model"
    for d in sorted(d for root in MORE if root.exists() for d in root.iterdir()):
        if not d.is_dir() or d.name.startswith(".") or d.name in seen or d.name.endswith("engram"):
            continue
        mains = [p for p in sorted(d.glob("*.gguf")) if "mmproj" not in p.name.lower() and not p.name.lower().startswith("mtp-")
                 and ("-of-" not in p.name or "-00001-of-" in p.name)]
        if not mains:
            continue
        try:
            f = facts(str(mains[0]))
        except (OSError, ValueError, KeyError):
            continue
        rel = os.path.relpath(mains[0], MODELS_LLM).replace("\\", "/")
        vis = next((os.path.relpath(p, MODELS_LLM).replace("\\", "/") for p in d.glob("*mmproj*.gguf")), None)
        low = d.name.lower()
        out[low] = {"id": low, "name": d.name, "file": rel, "vision": vis, "extra": None, "job": "", "sampling": {},
                    "uncensored": any(w in low for w in ("abliterated", "uncensored", "obliterated", "heretic")),
                    "good": "Added by you.", "size": _size(rel), **{k: f[k] for k in
                    ("arch", "ctx_train", "layers", "kv_bytes_per_token", "experts", "expert_mb", "mtp")}}
    return out


def context_limits(m, hw, vram_free_mb, ram_free_mb):
    """Fast (cache in graphics memory), slower (cache reaches into RAM) and the most that fits. No fixed cap."""
    per = max(m["kv_bytes_per_token"], 1)
    train = m["ctx_train"] or 32768
    # beside it the card needs room for the model, or for its core and the most used experts: without those it writes 4 times slower (measured on 25 Dec 2026 with Qwen4 and 12 GB)
    room = max(vram_free_mb - 7400, 900) / 1.375 if m["experts"] else max(vram_free_mb - m["size"] / 2**20 - 900, 0)
    fast = int(room * 2**20 // per) if hw["vram_mb"] else 0
    weights = m["size"] if not m["experts"] else m["size"] // 2  # experts can page from the SSD; dense weights cannot
    spare = (vram_free_mb + ram_free_mb - 2500) * 2**20 - min(weights, (vram_free_mb + ram_free_mb) * 2**20 // 2)
    most = int(max(spare, 0) // per)
    most = max(8192, min(most, train))
    return {"train": train, "fast": max(4096, min(fast, most)), "max": most // 1024 * 1024}
