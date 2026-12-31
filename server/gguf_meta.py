"""Reads the metadata of a GGUF file (never the weights), so limits come from the model itself."""
import json
import os
import re
import struct
from pathlib import Path

from paths import CACHE

_FMT = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}


HEADS = CACHE / "heads.json"  # what was read before: a head holds half a million short texts, and there is one for every model and each of its parts
_heads = None


def read_meta(path):
    """The head of a file. It is read once; after that it comes from the cache folder until the size or the time of the file is another one."""
    global _heads
    s = os.stat(path)
    if _heads is None:
        try:
            _heads = json.loads(HEADS.read_text("utf8"))
            assert all(len(v) == 3 and isinstance(v[2], dict) for v in _heads.values())
        except (OSError, ValueError, AttributeError, TypeError, AssertionError):
            _heads = {}
    k = Path(path).as_posix().split(":")[-1]  # the letter of the drive is another one on every PC
    if (got := _heads.get(k)) and got[:2] == [s.st_size, s.st_mtime_ns]:
        return got[2]
    out = _read(path)
    _heads[k] = [s.st_size, s.st_mtime_ns, out]
    try:
        tmp = HEADS.with_suffix(".tmp")
        tmp.write_text(json.dumps(_heads), "utf8")
        os.replace(tmp, HEADS)
    except (OSError, ValueError):
        pass  # it is read again at the next start
    return out


def _read(path):
    out = {}
    with open(path, "rb") as f:
        def num(fmt):
            return struct.unpack(fmt, f.read(struct.calcsize(fmt)))[0]

        def text():
            return f.read(num("<Q"))

        def value(t):
            if t == 8:
                return text().decode("utf8", "replace")
            if t == 9:
                et, n = num("<I"), num("<Q")
                if et == 8:
                    for _ in range(n):
                        f.seek(num("<Q"), 1)
                    return f"[{n} strings]"
                size = struct.calcsize(_FMT[et])
                if n > 4096:
                    f.seek(size * n, 1)
                    return f"[{n} values]"
                return [num(_FMT[et]) for _ in range(n)]
            return num(_FMT[t])

        if f.read(4) != b"GGUF":
            raise ValueError(f"not a GGUF file: {path}")
        num("<I")
        tensors = num("<Q")
        for _ in range(num("<Q")):
            k = text().decode("utf8", "replace")
            out[k] = value(num("<I"))
        rows = []
        for _ in range(tensors):
            name = text().decode("utf8", "replace")
            f.seek(8 * num("<I") + 4, 1)
            rows.append((num("<Q"), name))
        ends = [o for o, _ in sorted(rows)[1:]] + [os.path.getsize(path) - f.tell()]
        out["mtp.there"] = any(".nextn." in n for _, n in rows)  # some makers leave the layer out but keep the number
        out["experts.bytes"] = sum(e - o for (o, n), e in zip(sorted(rows), ends) if "_exps." in n)
    return out


def pieces(path):
    """The bytes of every piece of a word that the model knows, by number; None for control signs."""
    with open(path, "rb") as f:
        num = lambda fmt: struct.unpack(fmt, f.read(struct.calcsize(fmt)))[0]
        text = lambda: f.read(num("<Q"))
        if f.read(4) != b"GGUF":
            raise ValueError(f"not a GGUF file: {path}")
        num("<I"), num("<Q")
        got = {}
        for _ in range(num("<Q")):
            k, t = text().decode("utf8", "replace"), num("<I")
            if t == 8:
                got[k] = text().decode("utf8", "replace")
            elif t == 9:
                et, n = num("<I"), num("<Q")
                if et == 8:
                    v = [text() for _ in range(n)]
                    if k == "tokenizer.ggml.tokens":
                        got[k] = v
                else:
                    v = f.read(struct.calcsize(_FMT[et]) * n)
                    if k == "tokenizer.ggml.token_type":
                        got[k] = struct.unpack(f"<{n}i", v)
            else:
                num(_FMT[t])
    tokens, types = got["tokenizer.ggml.tokens"], got.get("tokenizer.ggml.token_type") or ()
    out = []
    keep = [*range(33, 127), *range(161, 173), *range(174, 256)]  # GPT-2 writes every byte as a visible letter
    byte = {chr(b): b for b in keep} | {chr(256 + i): b for i, b in enumerate(b for b in range(256) if b not in keep)}
    for i, t in enumerate(tokens):
        kind = types[i] if i < len(types) else 1
        if kind == 6:
            out.append(bytes([int(t[3:5], 16)]))
        elif kind != 1:
            out.append(None)
        elif got.get("tokenizer.ggml.model") == "gpt2":
            out.append(bytes(byte.get(c, 32) for c in t.decode("utf8", "replace")))
        else:
            out.append(t)
    return out


def expert_mb(path):
    """Size of all experts of a model, also when it lies in several files. They are what the expert cache needs in the RAM."""
    p = Path(path)
    parts = sorted(p.parent.glob(re.sub(r"-00001-of-(\d+)", r"-*-of-\1", p.name))) if "-00001-of-" in p.name else [p]
    return sum(read_meta(str(x))["experts.bytes"] for x in parts) // 2**20


def facts(path):
    """The few numbers VOSA needs: trained context, layers and KV-cache bytes per token."""
    m = read_meta(str(path))
    a = m.get("general.architecture", "")
    g = lambda k, d=None: m.get(f"{a}.{k}", d)
    layers = g("block_count", 0) or 0
    heads = g("attention.head_count", 1)
    kv = g("attention.head_count_kv", heads)
    embd = g("embedding_length", 0)
    first_heads = max(heads) if isinstance(heads, list) else heads
    klen = g("attention.key_length") or (embd // max(first_heads, 1))
    vlen = g("attention.value_length") or klen
    kvs = kv if isinstance(kv, list) else [kv] * layers
    interval = g("full_attention_interval")  # hybrid models keep a growing cache only on every n-th layer
    if interval and not isinstance(kv, list):
        kvs = [kv if (i + 1) % interval == 0 else 0 for i in range(layers)]
    per_token = sum(2 * k * (klen + vlen) for k in kvs)  # 16-bit cache
    return {"arch": a, "name": m.get("general.name", ""), "ctx_train": g("context_length", 0),
            "layers": layers, "kv_bytes_per_token": per_token, "experts": g("expert_count", 0) or 0, "mtp": bool(g("nextn_predict_layers", 0) and m["mtp.there"]), "expert_mb": expert_mb(path) if g("expert_count") else 0,
            "has_template": "tokenizer.chat_template" in m}
