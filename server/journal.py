"""How the files of a project were before the command that runs now, on the SSD: when VOSA ends in the middle of it (killed, a crash, no power), the next start still puts what the command
changed into the review, and it can be undone. A file of its own beside vosa.db: it is only a copy, it may be lost, and the next start empties it."""
import json
import sqlite3
import time
from pathlib import Path

ONE, ALL = 2_000_000, 50_000_000  # bytes of one file and of all; the rest is only named, and going back says that it cannot bring it back
SLACK = 10  # seconds: what was written later than this after the last sign of life was not written by the command


class Journal:
    def __init__(self, path):
        self.path, self.have, self.c = Path(path), {}, None  # have: path -> (time, size) of what the file holds now

    def _open(self):
        c = sqlite3.connect(self.path, timeout=1, check_same_thread=False, isolation_level=None)
        try:
            c.execute("pragma journal_mode=wal")
            c.execute("pragma synchronous=off")
            c.execute("create table if not exists files(path text primary key, sign text, raw blob)")
            c.execute("create table if not exists job(chat text, turn text, folder text, alive real)")
        except sqlite3.Error:
            c.close()  # a damaged one: while it is open, Windows does not let clear() remove it, and there would never be a new one
            raise
        return c

    def begin(self, chat, turn, folder, now, raw):
        """Before a command. Only what changed since the last one is written, so it takes milliseconds from the second time on."""
        try:
            if not self.c:
                self.c = self._open()
                self.c.execute("delete from files")  # an old one that could not be removed, because another program held it
            size, want = 0, {}
            for p, sign in sorted(now.items(), key=lambda x: x[1][1]):
                n = len(raw.get(p, b""))
                keep = p in raw and n <= ONE and size + n <= ALL
                size += n if keep else 0
                want[p] = (*sign, keep)
            self.c.execute("begin")
            self.c.execute("delete from job")
            self.c.executemany("delete from files where path=?", [(p,) for p in self.have if p not in want])
            self.c.executemany("insert or replace into files values(?,?,?)", ((p, json.dumps(s[:2]), raw[p] if s[2] else None) for p, s in want.items() if self.have.get(p) != s))
            self.c.execute("insert into job values(?,?,?,?)", (chat, turn, str(folder), time.time()))
            self.c.execute("commit")
            self.have = want
        except sqlite3.Error as e:  # a full SSD: the command runs without this net
            print("journal:", e, flush=True)
            self.clear()

    def alive(self):
        self._do("update job set alive=?", time.time())

    def end(self):
        self._do("delete from job")

    def _do(self, sql, *a):
        try:
            self.c and self.c.execute(sql, a)
        except sqlite3.Error as e:
            print("journal:", e, flush=True)

    def left(self):
        """The command that was running when VOSA ended: (chat, turn, folder, last sign of life, files, their bytes), or nothing."""
        if not self.path.exists():
            return None
        try:
            self.c = self._open()
            job = self.c.execute("select * from job").fetchone()
            if not job:
                return None
            rows = self.c.execute("select * from files").fetchall()
            return *job, {p: tuple(json.loads(s)) for p, s, _ in rows}, {p: r for p, _, r in rows if r is not None}
        except (sqlite3.Error, ValueError) as e:
            print("journal:", e, flush=True)
            return None

    def clear(self):
        if self.c:
            self.c.close()
        self.c, self.have = None, {}
        for end in ("", "-wal", "-shm"):
            try:
                Path(str(self.path) + end).unlink(missing_ok=True)
            except OSError:
                pass
