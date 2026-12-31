"""Compare: the same question to 2 models, answers side by side. One after the other; at once only if the second fits beside the loaded first."""
import asyncio

import catalog
import hw as hwmod

PAIR = ["qwen4-35b", "ornith-9b"]


def install(app):
    m, agent = app.models, app.agent

    async def flow(chat, turn, msg, f):
        pair = [x for x in (f.get("models") or app.db.get("compare") or [catalog.here(m.models, p) for p in PAIR]) if x in m.models][:2]
        if len(pair) < 2 or pair[0] == pair[1]:
            raise ValueError("Pick 2 different models to compare.")
        b = turn.add(type="compare", cols=[{"model": x, "name": m.models[x]["name"], "text": "", "state": "waiting", "speed": None} for x in pair])
        msgs = agent.history(chat, told=False)
        for i in range(len(msgs) - 1, -1, -1):  # only real turns; the other flows leave their notes out
            if msgs[i]["role"] == "tool" or msgs[i].get("tool_calls"):
                del msgs[i]
        talk = [{"role": "system", "content": "Answer clearly and to the point. No emoji."}] + msgs

        async def answer(i, slot):
            c = b["cols"][i]
            c["state"] = "writing"
            turn.push(b)
            last = 0

            async def on_delta(kind, piece):
                nonlocal last
                if kind == "text":
                    c["text"] += piece
                    if len(c["text"]) - last > 24:
                        last = len(c["text"])
                        turn.push(b)
            r = await m.chat(slot, talk, None, on_delta, max_tokens=1500, chat_template_kwargs={"enable_thinking": False})
            c.update(text=r["text"], state="done", speed=round(r["timings"].get("predicted_per_second", 0), 1))
            turn.push(b)

        def fits(x):
            used, total = hwmod.gpu_memory()
            cap = min(app.hw["vram_mb"], total)
            mx = m.models[x]
            need = mx["size"] / 2**20 * 1.08 + 8192 * mx["kv_bytes_per_token"] / 2**20 + 900
            return cap and cap - used > need
        ctx = [min(8192, m.models[x]["ctx_train"]) for x in pair]
        await m.unload("second")
        b["cols"][0]["state"] = "loading"
        turn.push(b)
        await m.ensure(pair[0], ctx[0])
        if await asyncio.to_thread(fits, pair[1]):
            b["cols"][1]["state"] = "loading"
            turn.push(b)
            await m.ensure(pair[1], ctx[1], "second")
            await asyncio.gather(answer(0, "main"), answer(1, "second"))
            await m.unload("second")
        else:
            await answer(0, "main")
            await m.unload("main")
            b["cols"][1]["state"] = "loading"
            turn.push(b)
            await m.ensure(pair[1], ctx[1])
            await answer(1, "main")
        turn.llm.append({"role": "assistant", "content": "\n\n".join(f"Answer of {c['name']}:\n{c['text']}" for c in b["cols"])})
    agent.flows["compare"] = flow
