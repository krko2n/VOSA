"""Reading what the user attaches: sound is written down, a video becomes frames plus its transcript."""
import asyncio
import uuid

import numpy as np

from paths import DATA


def sound(path, limit=3600):
    """Any audio or video file as 16 kHz mono WAV bytes with its seconds, or None when it has no sound. What comes after the limit is left out."""
    import av

    from voice import to_wav
    with av.open(str(path)) as c:
        if not c.streams.audio:
            return None, 0
        rs, out, n = av.AudioResampler(format="flt", layout="mono", rate=16000), [], 0
        for f in c.decode(c.streams.audio[0]):
            for g in rs.resample(f):
                out.append(g.to_ndarray().reshape(-1))
                n += len(out[-1])
            if n >= limit * 16000:
                break
    x = np.concatenate(out) if out else np.zeros(0, np.float32)
    return (to_wav(x, 16000), len(x) / 16000) if len(x) > 1600 else (None, 0)


def frames(path, n=6):
    """Evenly spaced pictures of a video, saved as JPEG. Returns [(second, path)]."""
    import av
    out, folder = [], DATA / "uploads" / uuid.uuid4().hex[:8]
    with av.open(str(path)) as c:
        if not c.streams.video:
            return [], 0
        v = c.streams.video[0]
        total = float((v.duration or 0) * v.time_base) if v.duration else float((c.duration or 0) / 1e6)
    if not total:  # recorded by a browser, or a recording that broke off: the file does not say how long it is
        with av.open(str(path)) as c:
            total = max((float(p.pts * p.time_base) for p in c.demux(video=0) if p.pts is not None), default=0)
    folder.mkdir(parents=True)
    with av.open(str(path)) as c:
        v = c.streams.video[0]
        want, i = [total * (k + 0.5) / n for k in range(n)], 0
        if total > 300:  # a long film is not decoded from start to end for six pictures: that takes many minutes and cannot be stopped
            try:
                for k, t in enumerate(want):
                    c.seek(int(t / v.time_base), stream=v)
                    f = next(c.decode(v))
                    im = f.to_image()
                    im.thumbnail((768, 768))
                    im.save(folder / f"frame-{k}.jpg", quality=85)
                    out.append((round(float(f.time or 0), 1), str(folder / f"frame-{k}.jpg")))
                if len({t for t, _ in out}) == n:
                    return out, total
            except (av.FFmpegError, StopIteration):
                pass
            out = []  # a recording without an index cannot be entered in the middle
            c.seek(0)
        for f in c.decode(v):
            t = float(f.time or 0)
            if i < n and t >= want[i] - 0.02:
                im = f.to_image()
                im.thumbnail((768, 768))
                p = folder / f"frame-{i}.jpg"
                im.save(p, quality=85)
                out.append((round(t, 1), str(p)))
                i += 1
    return out, total


def install(app):
    async def read(chat, turn, msg):
        changed = False
        for b in msg["blocks"]:
            if b["type"] != "file" or b.get("kind") not in ("audio", "video") or b.get("transcript") is not None:
                continue
            try:
                wav, sec = await asyncio.to_thread(sound, b["path"])
                pics, total = await asyncio.to_thread(frames, b["path"]) if b["kind"] == "video" else ([], 0)
            except Exception:  # PyAV raises a dozen kinds for a file that is no sound and no film
                b["transcript"], b["frames"], changed = "(It cannot be opened: the file is empty, damaged or not really a sound or video file. Say so.)", [], True
                turn.add(type="step", icon="hand", text=f"`{b['name']}` cannot be opened", detail="The file is empty, damaged or not really a sound or video file.", status="failed")
                continue
            unheard = ""
            try:
                text = await app.voice.listen(wav, "auto", "") if wav else ""
            except asyncio.CancelledError:
                await app.voice.close()  # stopped: an hour of sound would keep the graphics card busy to its end
                raise
            except (RuntimeError, OSError) as e:
                if not pics:
                    raise RuntimeError(str(e) or "Hearing this recording took too long.") from e
                text, unheard = "", f"Its sound could not be heard. {e}"  # the pictures still help
            part = " Only this first hour was heard, not the rest; say so." if sec > 3599 else ""
            what = unheard or (f"Spoken words ({sec:.0f} s of sound){':' if not part else '.' + part + ' The words:'} {text}" if text else "There are no spoken words in it." if wav else "It has no sound.")
            if pics:
                b["frames"] = pics
                what = f"A video of {total:.0f} s. The attached pictures are its frames at {', '.join(f'{t} s' for t, _ in b['frames'])}. " + what
                turn.add(type="step", icon="video", kind="watch", text=f"Watched `{b['name']}`", detail=what)
            else:
                turn.add(type="step", icon="wave", kind="listen", text=f"Listened to `{b['name']}`", detail=what)
            b["transcript"], changed = what, True
        if changed:
            await app.voice.close()  # its graphics memory belongs to the chat model again
            app.db.save_message(msg["id"], msg["text"], msg["blocks"], msg["llm"] or [], msg["meta"])
    app.agent.before_answer.append(read)
