"""The files of a project, looked at quickly. On Windows each file costs a moment to open (the virus scanner looks too), so several are opened at once, and what was read stays in memory until the file changes."""
import os
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import guard
import readers

ROOM = 200_000_000  # bytes kept for all projects together
FRESH = 3  # seconds: a file changed just now is read again the next time. Some SSD formats keep the time so roughly that a second change may look like the first
MANY = ThreadPoolExecutor(8, "files")  # only for short looks at files; nothing in here waits for something else in here
_kept, _size, _lock = OrderedDict(), 0, threading.Lock()  # folder -> path -> (sign, bytes, or the text of a PDF or an Office file)


def _together(f, rows, each):
    """f for every row, in the same order. The first piece shows what one costs: only where the disk is waited for do several threads help, else they get into each other's way and into the window's."""
    t = time.perf_counter()
    out = [f(x) for x in rows[:each]]
    if len(rows) > each and time.perf_counter() - t > each * 0.00002:
        parts = [rows[i:i + each] for i in range(each, len(rows), each)]
        return out + [y for part in MANY.map(lambda p: [f(x) for x in p], parts) for y in part]
    return out + [f(x) for x in rows[each:]]


def _sign(p):
    try:
        st = os.stat(p)
        return st.st_mtime_ns, st.st_size, st.st_ino
    except OSError:
        return None


def signs(paths):
    """When each file was changed last, its size and its number on the disk (another file with this name and the same time, as unpacking puts it there, has another number); None for one that is gone."""
    return _together(_sign, paths, 100)


def scan(folder, skip, most, left=None):
    """path -> (time, size) of every file in the folder. None: there are too many. left: is given every folder that is skipped. Windows gives these with the names, so no file is asked by itself: that took seconds in a folder with thousands."""
    out, todo = {}, [str(folder)]
    while todo:
        try:
            with os.scandir(todo.pop()) as here:
                for e in here:
                    if e.is_dir(follow_symlinks=False):
                        if e.name not in skip and not e.is_junction():
                            todo.append(e.path)
                        elif left:
                            left(e)
                    elif not e.is_symlink():
                        st = e.stat()
                        out[e.path] = st.st_mtime_ns, st.st_size
        except OSError:
            continue
        if len(out) > most:
            return None
    return out


def _keep(root, p, sign, data):
    global _size
    if time.time() - sign[0] / 1e9 < FRESH:
        return
    with _lock:
        files = _kept.setdefault(root, {})
        _kept.move_to_end(root)
        _size += len(data) - len(files.pop(p, (0, b""))[1])
        while _size > ROOM and next(iter(_kept)) != root:  # the project that was not used for the longest time goes first
            _size -= sum(len(x) for _, x in _kept.popitem(last=False)[1].values())
        if _size > ROOM:
            _size -= len(data)
        else:
            files[p] = sign, data


def _read(p):
    try:
        with open(p, "rb") as f:
            return f.read()
    except OSError:
        return None


def contents(root, found):
    """path -> bytes, for path -> sign. A file that cannot be read is left out."""
    have = _kept.get(root) or {}
    out = {p: x[1] for p, sign in found.items() if (x := have.get(p)) and x[0] == sign and isinstance(x[1], bytes)}
    new = [p for p in found if p not in out]
    for p, data in zip(new, _together(_read, new, 8)):
        if data is not None:
            out[p] = data
            _keep(root, p, found[p], data)
    return out


def forget(root, found):
    """Files that are gone need no memory."""
    global _size
    with _lock:
        files = _kept.get(root) or {}
        for p in [p for p in files if p not in found]:
            _size -= len(files.pop(p)[1])


def _text(root, p, sign, data):
    if os.path.splitext(p)[1].lower() not in readers.SLOW:
        return readers.of_bytes(os.path.splitext(p)[1], data)
    x = (_kept.get(root) or {}).get(p)
    if x and x[0] == sign and isinstance(x[1], str):
        return x[1]
    text = readers.as_text(p)
    _keep(root, p, sign, text)
    return text


def search(path, needle, skip, root):
    """The lines with this text (small letters), as place:number: line."""
    out, small = [], needle.encode() if needle.isascii() else None

    def look(rows):
        rows = [(p, s) for p, s in zip(rows, signs(rows)) if s and s[1] <= 2_000_000]
        while rows:  # not more than about 50 MB in memory at once
            size = n = 0
            while n < len(rows) and (not n or size + rows[n][1][1] < 50_000_000):
                size += rows[n][1][1]
                n += 1
            now, rows = dict(rows[:n]), rows[n:]
            raw = contents(root, {p: s for p, s in now.items() if os.path.splitext(p)[1].lower() not in readers.SLOW})
            for p, sign in now.items():
                try:
                    data = raw.get(p)
                    if data is None and os.path.splitext(p)[1].lower() not in readers.SLOW:
                        continue
                    if data is not None and data.isascii() and (small is None or small not in data.lower()):  # most files: one look, without making text of them
                        continue
                    text = _text(root, p, sign, data)
                    if needle not in text.lower():
                        continue
                    for i, line in enumerate(readers.lines(text), 1):
                        if (at := line.lower().find(needle)) >= 0:
                            line = line[at - 60:] if at > 140 else line  # of a very long line the piece that was looked for
                            out.append(f"{os.path.relpath(p, path)}:{i}: {line.strip()[:200]}")
                except Exception:
                    continue
                if len(out) > 100:
                    return True
    rows, batch = [], 32  # a common word is found in the first files; a rare one goes on in bigger steps
    for d, dirs, files in os.walk(path):
        dirs[:] = [x for x in dirs if x not in skip]
        rows += [os.path.join(d, f) for f in files if not guard.secret(f)]
        while len(rows) >= batch:
            if look(rows[:batch]):
                return "\n".join(out[:100]) + "\n... more matches"
            rows, batch = rows[batch:], min(batch * 2, 512)
    if look(rows):
        return "\n".join(out[:100]) + "\n... more matches"
    return "\n".join(out) or "No matches."
