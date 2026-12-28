"""Turns ComfyUI's bundled workflows (editor format, with subgraphs) into request graphs for server/workflows. Needs /object_info of the same ComfyUI."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TPL = ROOT.parent / "ComfyUI/ComfyUI_windows_portable/python_embeded/Lib/site-packages/comfyui_workflow_templates_json/templates"
INFO = json.loads((ROOT / "temp/object_info.json").read_text("utf8"))
SKIP = {"MarkdownNote", "Note", "PreviewAny", "Reroute", "PrimitiveNode"}


def flatten(wf):
    """Inline every subgraph. Returns nodes {id: node} and links {link id: (from node, slot)}, ids like '12:7'."""
    defs = {d["id"]: d for d in wf.get("definitions", {}).get("subgraphs", [])}
    nodes = {}

    def add(graph, prefix, outer):
        """outer(slot) gives the source that is wired to input slot n of this subgraph instance."""
        links = {}
        for l in graph["links"]:
            l = l if isinstance(l, dict) else dict(zip(("id", "origin_id", "origin_slot", "target_id", "target_slot", "type"), l))
            links[l["id"]] = l
        subs = {}

        def source(lid):
            l = links.get(lid)
            if l is None:
                return None
            if l["origin_id"] == -10:
                return outer(l["origin_slot"])
            key = f"{prefix}{l['origin_id']}"
            if l["origin_id"] in subs:
                return subs[l["origin_id"]](l["origin_slot"])
            return (key, l["origin_slot"])
        for n in graph["nodes"]:
            if n["type"] in defs:
                d, key = defs[n["type"]], f"{prefix}{n['id']}:"
                widgets = dict(zip([i["name"] for i in n["inputs"] if i.get("widget")], n.get("widgets_values") or []))

                def feed(slot, n=n, d=d, widgets=widgets):
                    name = d["inputs"][slot]["name"]
                    i = next((i for i in n["inputs"] if i["name"] == name), None)
                    if i and i.get("link") is not None:
                        return source(i["link"])
                    return ("value", widgets[name]) if name in widgets and widgets[name] is not None else None
                subs[n["id"]] = add(d, key, feed)
        for n in graph["nodes"]:
            if n["type"] in defs:
                continue
            nodes[f"{prefix}{n['id']}"] = (n, source)

        def output(slot):
            l = next(l for l in links.values() if l["target_id"] == -20 and l["target_slot"] == slot)
            return source(l["id"])
        return output
    add(wf, "", lambda s: None)
    return nodes


def convert(wf):
    nodes = flatten(wf)

    def follow(src, depth=0):
        """Through reroutes and muted nodes to the real source."""
        while src and src[0] != "value" and src[0] in nodes:
            n, source = nodes[src[0]]
            if n["type"] == "Reroute" or n.get("mode") == 4:
                i = n["inputs"][0] if n["type"] == "Reroute" else next((i for i in n["inputs"] if i.get("link") is not None and i["type"] == n["outputs"][src[1]]["type"]), None)
                src = source(i["link"]) if i and i.get("link") is not None else None
            elif n["type"] == "PrimitiveNode":
                return ("value", n["widgets_values"][0])
            else:
                return src
        return src
    out = {}
    for key, (n, source) in nodes.items():
        if n["type"] in SKIP or n.get("mode") in (2, 4):
            continue
        spec = INFO.get(n["type"])
        if not spec:
            raise SystemExit(f"unknown node {n['type']}")
        inputs, vals = {}, n.get("widgets_values")
        wired = {i["name"]: i for i in n.get("inputs", [])}
        order = [k for part in ("required", "optional") for k in spec["input_order"].get(part, [])]
        if isinstance(vals, dict):
            inputs.update({k: v for k, v in vals.items() if k in order})
        elif vals:
            defs = {**spec["input"].get("required", {}), **spec["input"].get("optional", {})}
            seq, at = [], 0

            def widget(k, o):
                """Append k and what the editor stores after it; a combo with sub-options brings the options of its chosen value."""
                nonlocal at
                t, opt = o[0], o[1] if len(o) > 1 and isinstance(o[1], dict) else {}
                if opt.get("forceInput") or not (isinstance(t, list) or t in ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO") or str(t).startswith("COMFY_DYNAMICCOMBO")):
                    return
                v = vals[at] if at < len(vals) else None
                seq.append((k, v))
                at += 1
                if opt.get("control_after_generate") or k in ("seed", "noise_seed"):
                    if at < len(vals) and vals[at] in ("fixed", "randomize", "increment", "decrement"):
                        at += 1
                if opt.get("image_upload") or opt.get("video_upload") or opt.get("audio_upload"):
                    at += at < len(vals) and vals[at] in ("image", "video", "audio")
                if str(t).startswith("COMFY_DYNAMICCOMBO"):
                    chosen = next((x for x in opt["options"] if x["key"] == v), None)
                    for part in ("required", "optional"):
                        for k2, o2 in ((chosen or {}).get("inputs", {}).get(part) or {}).items():
                            widget(f"{k}.{k2}", o2)
            for k in order:
                widget(k, defs[k])
            if at != len(vals):
                print(f"  ! {key} {n['type']}: read {at} of {len(vals)} values {str(vals)[:160]}")
            inputs.update({k: v for k, v in seq if v is not None})
        for name, i in wired.items():
            if i.get("link") is not None:
                src = follow(source(i["link"]))
                if src and src[0] == "value":
                    inputs[name] = src[1]
                elif src:
                    inputs[name] = [src[0], src[1]]
                else:
                    inputs.pop(name, None)
        out[key] = {"class_type": n["type"], "inputs": inputs}
        if n.get("title"):
            out[key]["_meta"] = {"title": n["title"]}
    # only what an output node needs
    keep, todo = set(), [k for k, n in out.items() if INFO[n["class_type"]].get("output_node")]
    while todo:
        k = todo.pop()
        if k in keep or k not in out:
            continue
        keep.add(k)
        todo += [v[0] for v in out[k]["inputs"].values() if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] in out]
    return {k: v for k, v in out.items() if k in keep}


if __name__ == "__main__":
    for name in sys.argv[1:]:
        g = convert(json.loads((TPL / f"{name}.json").read_text("utf8")))
        (ROOT / "temp" / f"wf-{name}.json").write_text(json.dumps(g, indent=1), "utf8")
        print(f"== {name}: {len(g)} nodes")
        for k, n in g.items():
            print(f"  {k} {n['class_type']} " + ", ".join(f"{a}={(str(b)[:60] + '..' if len(str(b)) > 60 else b)}" for a, b in n["inputs"].items()))
