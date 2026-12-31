"""Two layers (Q12): a small global memory loaded into every chat, and a detailed memory per chat that every chat can search."""
import time
import uuid
import me


def cap_chars(agent):
    """1,500 tokens or 5% of the smallest usual context, whichever is smaller; about 4 characters per token."""
    return int(min(1500, 0.05 * 32768) * 4)


def save(agent, chat, turn, text, scope):
    db = agent.db
    text = " ".join(text.split())[:400]
    if not text:
        raise ValueError("Write a note first.")
    same = db.one("select id from memory where lower(text)=lower(?) and scope=?", text, scope)
    if same:
        return "Already saved."
    mid = uuid.uuid4().hex[:10]
    db.x("insert into memory values(?,?,?,?,0,?)", mid, scope, chat["id"], text, time.time())
    moved = shrink(agent)
    count(agent)
    if turn:
        turn.add(type="saved", text=text, scope=scope, memory=mid)
    return "Saved." + (f" The global memory was full, so {moved} older facts moved to their chats." if moved else "")


def count(agent):
    """The window shows how many notes there are."""
    agent.emit("notes", {"n": agent.db.one("select count(*) n from memory")["n"]})


def shrink(agent):
    """Keep the global memory under its cap: the oldest facts that are not pinned move to their own chat's memory."""
    db, n = agent.db, 0
    while sum(len(r["text"]) + 3 for r in db.q("select text from memory where scope='global'")) > cap_chars(agent):
        old = db.one("select id from memory where scope='global' and pinned=0 order by created limit 1")
        if not old:
            break
        db.x("update memory set scope='chat' where id=?", old["id"])
        n += 1
    now, was = {r["id"]: (r["scope"], r["text"]) for r in db.q("select id, scope, text from memory")}, getattr(agent, "remembered", {})
    # deleted, edited or no longer global since the last look: the read states on the SSD still know it. One that went back to its own chat is deleted with that chat, and the states of the others are of no use without it anyway
    agent.models.wipe([t for i, (scope, t) in was.items() if now.get(i) != (scope, t) and (scope == "global" or now.get(i, ("", ""))[1] != t)], [t for _, t in now.values()])
    agent.remembered = now
    return n


def search(agent, chat, turn, words):
    db = agent.db
    out = []
    like = [w for w in words.lower().split() if len(w) > 2]
    for r in db.q("select m.text, c.title, c.id from memory m left join chats c on c.id=m.chat where m.scope='chat' and m.chat is not ?", chat["id"]):
        if any(w in r["text"].lower() for w in like):
            out.append(f"From the chat \"{r['title'] or 'untitled'}\" (saved note): {r['text']}")
    for r in db.search(words, not_chat=chat["id"], limit=8):
        out.append(f"From the chat \"{r['title'] or 'untitled'}\" ({me.name if r['role'] == 'user' else 'VOSA'}, "
                   f"{time.strftime('%d %b %Y', time.localtime(r['created']))}): {r['snip']}")
    turn.add(type="step", icon="search", text=f"Searched your other chats for `{words}`", kind="search_chats")
    return "\n".join(out[:12]) + "\nSay which chat it came from." if out else "Nothing about this in the other chats."
