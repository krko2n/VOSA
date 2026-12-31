"""One SQLite file on the SSD: chats, messages, changes, memory, settings, records."""
import contextlib
import json
import sqlite3
import threading
import time
import uuid

from paths import DATA

SCHEMA = """
create table if not exists chats(id text primary key, title text, mode text, project text, folder text, model text,
  perm text, thinking text, ctx integer, state text default 'done', parent text, branch_seq integer,
  created real, updated real, extra text default '{}');
create table if not exists messages(id text primary key, chat text, seq integer, role text, text text, blocks text,
  llm text, meta text default '{}', created real);
create index if not exists m_chat on messages(chat, seq);
create virtual table if not exists fts using fts5(text, msg unindexed, chat unindexed, tokenize='unicode61 remove_diacritics 2');
create table if not exists projects(id text primary key, name text, folder text, instructions text default '', created real);
create table if not exists project_files(project text, path text, primary key(project, path));
create table if not exists changes(id text primary key, chat text, path text, before text, after text, created real,
  status text default 'open', turn text);
create index if not exists c_path on changes(chat, path);
create table if not exists memory(id text primary key, scope text, chat text, text text, pinned integer default 0, created real);
create table if not exists settings(key text primary key, value text);
create table if not exists records(id integer primary key, t real, kind text, data text);
create table if not exists library(id text primary key, chat text, kind text, path text, prompt text, meta text, created real);
"""
# What kind of value belongs to a setting, by the beginning of its name. Anything else, for example after a change by hand, counts as not set.
KINDS = (("jarvis.timers", list), ("jarvis.", dict), ("switches", dict), ("layout", dict), ("cues", dict), ("updates.", (str, list)), ("updates", dict), ("learn.model", dict), ("ctx_for.", dict), ("speeds", dict), ("loads.", dict),
         ("compare", list), ("drafts", list), ("prompts", list), ("personas", list), ("rules.mine", list), ("skills.o", list), ("rewind.undo", list), ("perm.", str), ("user", str), ("voice", str), ("visual", str), ("searxng", str))


def fitting(key, value):
    kind = next((k for start, k in KINDS if key.startswith(start)), object)
    if not isinstance(value, kind):
        return None
    if key.startswith(("ctx_for.", "speeds", "loads.")):
        return {k: n for k, n in value.items() if type(n) in (int, float) and n >= 0}
    return value


class DB:
    def __init__(self, path=None):
        self.lock = threading.RLock()
        self.c = sqlite3.connect(path or DATA / "vosa.db", check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.c.execute("pragma journal_mode=wal")
        self.c.execute("pragma synchronous=normal")  # with WAL a crash of VOSA loses nothing and nothing can break; only a power cut may take the last moments. Waiting for the SSD at every small write is gone
        self.rows = {}  # message id -> its row in the search index, which cannot look up an id without reading all of itself
        self.c.executescript(SCHEMA)

    def q(self, sql, *a):
        with self.lock:
            return [dict(r) for r in self.c.execute(sql, a).fetchall()]

    def one(self, sql, *a):
        r = self.q(sql, *a)
        return r[0] if r else None

    @contextlib.contextmanager
    def all_or_nothing(self):
        """A full SSD in the middle of a write must not leave half of it for the next one to save."""
        with self.lock:
            try:
                yield
                self.c.commit()
            except Exception:
                self.c.rollback()
                raise

    def x(self, sql, *a):
        with self.all_or_nothing():
            self.c.execute(sql, a)

    # settings
    def get(self, key, default=None):
        r = self.one("select value from settings where key=?", key)
        try:
            value = fitting(key, json.loads(r["value"])) if r else None
            return default if value is None else value
        except (TypeError, ValueError):  # one damaged value must not keep VOSA closed
            return default

    def settings(self):
        return {r["key"]: self.get(r["key"]) for r in self.q("select key from settings")}

    def set(self, key, value):
        self.x("insert or replace into settings values(?,?)", key, json.dumps(value))

    # chats
    def new_chat(self, **f):
        now = time.time()
        row = {"id": uuid.uuid4().hex[:12], "title": "", "mode": "chat", "project": None, "folder": None, "model": "auto",
               "perm": None, "thinking": "low", "ctx": 0, "state": "done", "parent": None, "branch_seq": None,
               "created": now, "updated": now, "extra": "{}"}
        row.update(f)
        self.x(f"insert into chats({','.join(row)}) values({','.join('?' * len(row))})", *row.values())
        return self.chat(row["id"])

    def chat(self, cid):
        r = self.one("select * from chats where id=?", cid)
        if r:
            r["extra"] = json.loads(r["extra"] or "{}")
        return r

    def set_chat(self, cid, **f):
        if "extra" in f:
            f["extra"] = json.dumps(f["extra"])
        self.x(f"update chats set {','.join(k + '=?' for k in f)} where id=?", *f.values(), cid)

    def delete_chat(self, cid):
        for t in ("messages", "changes", "fts", "snaps", "undos", "waiting"):
            self.x(f"delete from {t} where chat=?", cid)
        self.x("delete from memory where chat=? and scope='chat'", cid)
        self.x("delete from chats where id=?", cid)

    # messages
    def add_message(self, chat, role, text="", blocks=None, llm=None, meta=None, mid=None):
        mid = mid or uuid.uuid4().hex[:12]
        with self.all_or_nothing():
            seq = self.c.execute("select coalesce(max(seq),0)+1 from messages where chat=?", (chat,)).fetchone()[0]
            now = time.time()
            self.c.execute("insert into messages values(?,?,?,?,?,?,?,?,?)", (mid, chat, seq, role, text, json.dumps(blocks or []),
                                                                         json.dumps(llm or []), json.dumps(meta or {}), now))
            self.rows[mid] = self.c.execute("insert into fts values(?,?,?)", (text, mid, chat)).lastrowid
            self.c.execute("update chats set updated=? where id=?", (now, chat))
        return mid

    def save_message(self, mid, text, blocks, llm, meta):
        with self.all_or_nothing():
            self.c.execute("update messages set text=?,blocks=?,llm=?,meta=? where id=?",
                           (text, json.dumps(blocks), json.dumps(llm), json.dumps(meta), mid))
            if mid not in self.rows:
                r = self.c.execute("select rowid from fts where msg=?", (mid,)).fetchone()
                self.rows[mid] = r[0] if r else -1
            self.c.execute("update fts set text=? where rowid=? and msg=?", (text, self.rows[mid], mid))

    def messages(self, chat, llm=False):
        out = self.q(f"select id,chat,seq,role,text,blocks,{'llm' if llm else 'null as llm'},meta,created from messages where chat=? order by seq", chat)
        for m in out:
            m["blocks"], m["meta"] = json.loads(m["blocks"]), json.loads(m["meta"] or "{}")
            m["llm"] = json.loads(m["llm"]) if llm else None
        return out

    def search(self, words, not_chat=None, limit=20):
        terms = " ".join('"%s"*' % w.replace('"', "") for w in words.replace("\0", " ").split() if w.strip('"'))
        if not terms:
            return []
        sql = ("select f.msg, f.chat, snippet(fts,0,'','',' ... ',24) as snip, m.role, m.seq, m.created, c.title "
               "from fts f join messages m on m.id=f.msg join chats c on c.id=f.chat where fts match ? {} order by rank limit ?")
        for t in (terms, terms.replace('"* "', '"* OR "')):  # every word first, then any word
            r = self.q(sql.format("and f.chat<>?" if not_chat else ""), t, *([not_chat] if not_chat else []), limit)
            if r:
                return r
        return []

    def branch(self, cid, seq):
        """A new chat with the history up to this message; the original stays as it is."""
        src = self.chat(cid)
        new = self.new_chat(**{k: src[k] for k in ("mode", "project", "folder", "model", "perm", "thinking", "ctx")},
                            title=(src["title"] or "Chat") + " (branch)", parent=cid, branch_seq=seq)
        rows, x = [m for m in self.messages(cid, llm=True) if m["seq"] <= seq], src["extra"]
        for m in rows:
            self.add_message(new["id"], m["role"], m["text"], m["blocks"], m["llm"], m["meta"])
        keep = {k: x[k] for k in ("persona", "ctx_now") if k in x}
        if 0 < x.get("compact_seq", 0) <= seq:  # what was compacted stays compacted
            keep |= {"summary": x["summary"], "compact_seq": sum(m["seq"] <= x["compact_seq"] for m in rows)}
        self.set_chat(new["id"], extra=keep)
        return self.chat(new["id"])

    def record(self, what, /, **data):
        """Local records for the later router: what was chosen and how it went. Nothing leaves the SSD."""
        with contextlib.suppress(sqlite3.OperationalError):  # a full SSD: nothing that is only counted may stop the work
            self.x("insert into records(t,kind,data) values(?,?,?)", time.time(), what, json.dumps(data))
