"""VOSA moved to another PC, and the SSD has another drive letter there: the folders of chats and projects, the files for going back and the pictures in the chats are found again.
Without this every chat would point to a drive that is gone, or to a different disk that happens to have the old letter."""
import json
import os
from functools import lru_cache

from paths import ROOT

COLUMNS = (("chats", "folder"), ("projects", "folder"), ("project_files", "path"), ("changes", "path"), ("snaps", "path"), ("undos", "path"), ("byhand", "path"), ("library", "path"))
INSIDE = (("messages", "blocks"), ("messages", "meta"), ("waiting", "files"), ("waiting", "flow"), ("undos", "rows"), ("films", "data"), ("settings", "value"))  # lists and forms with paths in them
WORDS = {"text", "detail", "body", "mono", "title", "transcript", "was", "before", "after"}  # what somebody wrote stays as it was written


def deep(p):
    """How much of a path is there on the disk."""
    while p and not os.path.exists(p):
        up = os.path.dirname(p)
        p = up if up != p else ""
    return len(p)


def mover(old, new):
    @lru_cache(maxsize=None)
    def here(p):  # what is still there on another disk of the PC keeps its letter
        return deep(new + p) >= deep(old + p)

    def path(p):
        return new + p[2:] if isinstance(p, str) and p[:2].upper() == old and p[2:3] in ("\\", "/") and here(p[2:]) else p

    def walk(x, key=""):
        if isinstance(x, dict):
            return {k: walk(v, k) for k, v in x.items()}
        return [walk(v, key) for v in x] if isinstance(x, list) else x if key in WORDS else path(x)
    return path, walk


def follow(db, new=ROOT.drive.upper()):
    """Called at every start, when all tables are there. Returns what turns an old path into a new one when something had to move."""
    old = db.get("drive")
    if old == new or not new.endswith(":"):
        return False
    if old:
        path, walk = mover(old, new)
        with db.all_or_nothing():
            for t, c in COLUMNS:
                for r in db.c.execute(f"select distinct {c} from {t} where {c} like ?", (old + "%",)).fetchall():
                    if (p := path(r[0])) != r[0]:
                        db.c.execute(f"update or replace {t} set {c}=? where {c}=?", (p, r[0]))
            for t, c in INSIDE:
                for i, x in db.c.execute(f"select rowid, {c} from {t} where {c} like ?", (f"%{old}%",)).fetchall():
                    try:
                        y = json.dumps(walk(json.loads(x)))
                    except ValueError:
                        continue
                    if y != x:
                        db.c.execute(f"update {t} set {c}=? where rowid=?", (y, i))
            db.c.execute("insert or replace into settings values('drive',?)", (json.dumps(new),))
        print(f"The SSD was {old} and is {new} now.", flush=True)
        return path
    db.set("drive", new)
    return False
